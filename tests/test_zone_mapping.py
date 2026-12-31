"""Logical zone configuration and SDK targeting tests (no hardware access)."""
import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src import engine


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tests/fixtures/baseline"


class LED:
    def __init__(self, index):
        self.id = index
        self.color = None

    def set_color(self, color, fast=False):
        self.color = (color.red, color.green, color.blue)


class Endpoint:
    def __init__(self, leds):
        self.leds = leds
        self.writes = 0

    def set_color(self, color, fast=False):
        self.set_colors([color] * len(self.leds), fast=fast)

    def set_colors(self, colors, fast=False):
        assert len(colors) == len(self.leds)
        self.writes += 1
        for led, color in zip(self.leds, colors):
            led.set_color(color, fast=fast)


class Device(Endpoint):
    def __init__(self, ident, name, lengths):
        super().__init__([LED(i) for i in range(sum(lengths))])
        self.device_id = ident
        self.name = name
        self.metadata = SimpleNamespace(serial="", location="")
        self.zones = []
        offset = 0
        for length in lengths:
            self.zones.append(Endpoint(self.leds[offset:offset + length]))
            offset += length
        self.modes = [SimpleNamespace(name="Direct", color_mode=engine.ModeColors.PER_LED)]
        self.mode_calls = []

    def set_mode(self, mode):
        self.mode_calls.append(mode)


def member(controller, **target):
    return {"controller": controller, **target}


def zone(*members):
    return {"effect": "direct", "members": list(members)}


class MappingTests(unittest.TestCase):
    def setUp(self):
        # Never discover operator-installed profiles or sequences in a baseline test.
        root_patch = patch.object(engine, "ROOT", BASELINE)
        root_patch.start()
        self.addCleanup(root_patch.stop)
        engine.configure(ROOT / "config/engine.example.json")
        self.config = copy.deepcopy(engine.CONFIG)
        self.config.pop("devices", None)
        self.config["controllers"] = {
            "a": {"selector": {"name": "A"}, "zone_lengths": [3, 2, 0]},
            "b": {"selector": {"name": "B"}, "zone_lengths": [2]},
        }
        self.config["zones"] = {
            "top": zone(member("a", zone=0, leds=[2, 0])),
            "bottom": zone(member("a", zone=1), member("b")),
            "single": zone(member("a", zone=0, leds=[1])),
        }

    def configure(self, config=None):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "engine.json"
            path.write_text(json.dumps(self.config if config is None else config))
            engine.configure(path)

    def make_devices(self):
        return Device(1, "A", [3, 2, 0]), Device(2, "B", [2])

    def create_engine(self, devices):
        sdk = SimpleNamespace(devices=devices, disconnect=lambda: None)
        with patch.object(engine, "OpenRGBClient", return_value=sdk), redirect_stdout(io.StringIO()):
            return engine.LightingEngine()

    def test_zone_layout_and_independent_led_targets(self):
        self.configure()
        self.assertEqual(engine.PIXEL_LAYOUTS, {"top": [2], "bottom": [2, 2], "single": [1]})
        a, b = self.make_devices()
        instance = self.create_engine([b, a])
        try:
            self.assertEqual(len(instance.controllers), 2)
            self.assertEqual(len(instance.targets), 3)
            self.assertEqual(a.mode_calls, ["Direct"])
            self.assertEqual(b.mode_calls, ["Direct"])
            instance.solid("top", (10, 0, 0))
            self.assertEqual([led.color for led in a.leds], [(10, 0, 0), None, (10, 0, 0), None, None])
            instance.solid("single", (0, 10, 0))
            instance.solid("bottom", (0, 0, 10))
            self.assertEqual(a.zones[1].writes, 1)
            self.assertEqual(a.writes, 0)  # no whole-controller write to a
            self.assertEqual(b.writes, 1)
            instance.pixels("bottom", [(1, 0, 0), (2, 0, 0), (3, 0, 0), (4, 0, 0)], (0, 0, 10))
            self.assertEqual([led.color for led in a.leds[3:]], [(1, 0, 0), (2, 0, 0)])
            self.assertEqual([led.color for led in b.leds], [(3, 0, 0), (4, 0, 0)])
            instance.pixels("top", [(0, 1, 0), (0, 2, 0)], (0, 0, 0))
            self.assertEqual([led.color for led in a.leds[:3]], [(0, 2, 0), (0, 10, 0), (0, 1, 0)])
            instance.solid("top", (0, 0, 0))
            self.assertEqual(a.leds[1].color, (0, 10, 0))
            with self.assertRaisesRegex(ValueError, "Pixel frame"):
                instance.pixels("bottom", [(1, 0, 0)], (0, 0, 0))
        finally:
            instance.close()

    def test_minimum_one_light_zone_and_removal(self):
        self.config["controllers"].pop("b")
        self.config["zones"] = {"single": zone(member("a", zone=0, leds=[1]))}
        self.configure()
        self.assertEqual(engine.GROUPS, {"single"})
        a, _ = self.make_devices()
        instance = self.create_engine([a])
        try:
            instance.solid("single", (5, 6, 7))
            self.assertEqual([led.color for led in a.leds], [None, (5, 6, 7), None, None, None])
        finally:
            instance.close()
        # Profiles and sequence tracks explicitly cover every configured logical zone.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "profiles").mkdir()
            (root / "sequences").mkdir()
            for name in ("day", "night-watch", "blackout"):
                (root / "profiles" / f"{name}.json").write_text('{"single":[0,0,0]}')
            for name, final in (("blue-horizon", "day"), ("dark-horizon", "night-watch")):
                (root / "sequences" / f"{name}.json").write_text(json.dumps({
                    "title": name, "duration": 1, "final_profile": final,
                    "tracks": {"single": [[0, [0, 0, 0]]]},
                }))
            with patch.object(engine, "ROOT", root), redirect_stdout(io.StringIO()):
                engine.validate()

    def test_invalid_zone_maps(self):
        for mutate in (
            lambda c: c.update(zones={}),
            lambda c: c.update(controllers={}),
            lambda c: c["zones"]["top"].pop("effect"),
            lambda c: c["zones"]["top"].update(effect="sparkle"),
            lambda c: c["zones"]["top"].update(members=[]),
            lambda c: c["zones"]["top"].update(members=[member("missing")]),
            lambda c: c["zones"]["top"].update(members=[member("a", zone=0, leds=[])]),
            lambda c: c["zones"]["top"].update(members=[member("a", zone=0, leds=[3])]),
            lambda c: c["zones"]["top"].update(members=[member("a", zone=0, leds=[2, 2])]),
            lambda c: c["zones"]["top"].update(members=[member("a", zone=0, leds=[True])]),
            lambda c: c["zones"]["top"].update(members=[member("a", zone=2)]),
            lambda c: c["zones"]["top"].update(members=[member("a", zone=None)]),
            lambda c: c["zones"]["top"].update(members=[member("a", leds=[1])]),
            lambda c: c["zones"]["top"].update(members=[member("a")]),
            lambda c: c["zones"]["top"].update(members=[member("a", zone=0)]),
            lambda c: c["zones"]["top"].update(members=[member("a", zone=0, leds=[1])]),
            lambda c: c["controllers"]["a"].pop("zone_lengths"),
            lambda c: c["controllers"].update(extra={"selector": {"name": "Unused"}}),
            lambda c: c.update(hardware={}),
        ):
            config = copy.deepcopy(self.config)
            mutate(config)
            with self.subTest(config=config):
                with self.assertRaises(ValueError):
                    engine.validate_engine_config(config)

    def test_invalid_inventory_fails_before_any_mode_write(self):
        self.configure()
        for fault in ("wrong-count", "overlap", "wrong-mode", "duplicate-device", "no-LEDs"):
            with self.subTest(fault=fault):
                a, b = self.make_devices()
                devices = [a, b]
                if fault == "wrong-count":
                    devices[0] = a = Device(1, "A", [2, 3, 0])
                elif fault == "overlap":
                    a.zones[1].leds[0] = a.zones[0].leds[0]
                elif fault == "wrong-mode":
                    a.modes[0].color_mode = engine.ModeColors.MODE_SPECIFIC
                elif fault == "duplicate-device":
                    b.device_id = a.device_id
                elif fault == "no-LEDs":
                    b.leds = []
                with self.assertRaises(RuntimeError):
                    self.create_engine(devices)
                self.assertEqual(a.mode_calls, [])
                self.assertEqual(b.mode_calls, [])

    def test_legacy_mapping_stays_compatible(self):
        config = copy.deepcopy(engine.CONFIG)
        config.pop("controllers")
        config.pop("zones")
        config.pop("devices", None)
        config["hardware"] = {
            "wraith": [{"name": "AMD Wraith Prism"}],
            "outer_memory": [{"name": "ENE DRAM", "address": "0x71"}, {"name": "ENE DRAM", "address": "0x72"}],
            "inner_memory": [{"name": "ENE DRAM", "address": "0x73"}, {"name": "ENE DRAM", "address": "0x70"}],
            "ambient": [{"name": "ASUS ROG AURA Terminal", "serial": "YOUR_TERMINAL_SERIAL"}],
            "motherboard": [{"name": "ASUS TUF GAMING X570-PLUS (WI-FI)", "serial": "YOUR_MOTHERBOARD_SERIAL"}],
        }
        config["pixel_layouts"] = {"ambient": [30] * 5}
        self.configure(config)
        self.assertEqual(len(engine.CONTROLLERS), 7)
        self.assertEqual(engine.PIXEL_LAYOUTS, {"ambient": [30] * 5})
        self.assertTrue(all(z["effect"] == "direct" for z in engine.ZONES.values()))
        with redirect_stdout(io.StringIO()):
            engine.validate()


if __name__ == "__main__":
    unittest.main()
