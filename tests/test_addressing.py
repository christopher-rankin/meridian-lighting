"""Address resolution, validation and mocked composited playback."""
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
from test_zone_mapping import Device

ROOT = Path(__file__).resolve().parents[1]


def endpoint(name, controller="c", zone=0, count=4, **extras):
    definition = {
        "address": name, "type": "argb", "effect": "direct",
        "mapping": {"controller": controller, "sdk_zone": zone},
        "pixels": {"count": count},
    }
    definition.update(extras)
    return definition


def direct(color):
    return {"effect": "direct", "color": color}


class AddressTests(unittest.TestCase):
    def setUp(self):
        engine.configure(ROOT / "config/engine.example.json")
        self.config = copy.deepcopy(engine.CONFIG)
        self.config["controllers"] = {"c": {"selector": {"name": "C"}, "zone_lengths": [4, 2]}}
        self.config["devices"] = {
            "strip": endpoint("case.argb", aliases=["the-q-continuum-case.light-strip"]),
            "other": endpoint("other.argb", zone=1, count=2),
        }
        self.config["zones"] = {
            "ambient": {"effect": "direct", "members": [{"controller": "c"}]},
        }

    def configure(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "engine.json"
            path.write_text(json.dumps(self.config))
            engine.configure(path)

    def test_keystone_default_catalog(self):
        expected = {"wraith-logo.argb", "wraith-fan.argb", "wraith-ring.argb",
                    "case.argb", "motherboard01.led", "motherboard02.led",
                    "motherboard03.led", "motherboard01.rgb", "motherboard02.rgb",
                    "motherboard.argb.01"}
        expected.update(f"dimm{i:02d}.argb" for i in range(1, 5))
        expected.update(f"aura{i:02d}.argb" for i in range(6))
        self.assertEqual({d["address"] for d in engine.ADDRESSES.definitions.values()}, expected)
        self.assertEqual(len(engine.ADDRESSES.active), 14)
        self.assertEqual(engine.ADDRESSES.resolve("wraith-ring.argb.15").keys, (("cpu-cooler", 2, 14),))
        self.assertEqual(engine.ADDRESSES.resolve("aura04.argb.30").keys, (("aura-terminal", 4, 29),))
        self.assertEqual(engine.ADDRESSES.resolve("motherboard.argb.01.30").keys, (("mainboard", 1, 29),))
        self.assertEqual(engine.ADDRESSES.resolve("motherboard.02.led").identity,
                         engine.ADDRESSES.resolve("motherboard02.led").identity)
        for name in ("dimm01.argb.02", "case.argb", "aura05.argb"):
            with self.assertRaisesRegex(ValueError, "Disabled"):
                engine.ADDRESSES.resolve(name)
        for name in ("motherboard01.rgb.01", "motherboard01.led.01", "wraith-ring.argb.00"):
            with self.assertRaisesRegex(ValueError, "Unknown"):
                engine.ADDRESSES.resolve(name)

    def test_renaming_aliases_padding_and_reverse(self):
        self.config["controllers"]["c"]["zone_lengths"] = [105]
        self.config["devices"] = {"strip": endpoint(
            "the-q-continuum-case.light-strip", count=105, aliases=["case.argb"],
            pixels={"count": 105, "reverse": True}
        )}
        self.configure()
        book = engine.ADDRESSES
        self.assertEqual(book.resolve("case.argb.01").keys, (("c", 0, 104),))
        self.assertEqual(book.resolve("the-q-continuum-case.light-strip.100").keys, (("c", 0, 5),))
        self.assertEqual(book.resolve("case.argb.105").keys, (("c", 0, 0),))
        self.assertEqual(book.resolve("case.argb").identity, book.resolve("the-q-continuum-case.light-strip").identity)
        with self.assertRaises(ValueError):
            book.resolve("case.argb.1")

    def test_explicit_order_and_named_zone_members(self):
        self.config["devices"]["strip"]["pixels"]["order"] = [3, 1, 4, 2]
        self.config["zones"] = {
            "one": {"effect": "direct", "members": [{"address": "case.argb.01"}]},
            "two": {"effect": "direct", "members": [
                {"address": "the-q-continuum-case.light-strip.02"},
                {"address": "case.argb.03"}, {"address": "case.argb.04"},
                {"address": "other.argb"}]},
        }
        self.configure()
        book = engine.ADDRESSES
        self.assertEqual(book.resolve("case.argb.01").keys, (("c", 0, 2),))
        self.assertEqual(engine.ZONES["one"]["members"], [{"controller": "c", "zone": 0, "leds": [2]}])
        self.assertEqual(book.patches([(book.resolve("case.argb"), (1, 2, 3))]),
                         {"one": {0: (1, 2, 3)}, "two": {0: (1, 2, 3), 1: (1, 2, 3), 2: (1, 2, 3)}})

    def test_validation_rejects_invalid_addresses_and_capabilities(self):
        for mutate in (
            lambda c: c["devices"]["strip"].update(address="invalid name"),
            lambda c: c["devices"]["other"].update(address="case.argb"),
            lambda c: c["devices"]["other"].update(address="case.argb.01"),
            lambda c: c["devices"]["other"].update(aliases=["the-q-continuum-case.light-strip"]),
            lambda c: c["devices"]["strip"].update(aliases=["case.argb"]),
            lambda c: c["devices"]["strip"].pop("effect"),
            lambda c: c["devices"]["strip"].update(effect="sparkle"),
            lambda c: c["devices"]["strip"].update(mapping=None),
            lambda c: c["devices"]["strip"]["mapping"].update(sdk_zone=9),
            lambda c: c["devices"]["strip"]["pixels"].update(count=5),
            lambda c: c["devices"]["strip"]["pixels"].update(order=[1, 2, 2, 4]),
            lambda c: c["devices"]["strip"]["pixels"].update(reverse=True, order=[1, 2, 3, 4]),
            lambda c: c["devices"]["strip"].update(type="rgb"),
            lambda c: c["devices"]["other"].update(mapping={"controller": "c", "sdk_zone": 0, "leds": [1, 2]}),
            lambda c: c["zones"]["ambient"].update(members=[{"address": "nope"}]),
            lambda c: c["zones"]["ambient"].update(members=[{"address": "case.argb.01"}]),
        ):
            config = copy.deepcopy(self.config)
            mutate(config)
            with self.subTest(config=config):
                with self.assertRaises(ValueError):
                    engine.validate_engine_config(config)

    def test_disabled_controller_and_targets(self):
        self.config["controllers"]["spare"] = {"selector": {"name": "Spare"}}
        self.config["devices"]["spare"] = endpoint("spare.argb", "spare", enabled=False)
        self.configure()
        self.assertEqual(set(engine.CONTROLLERS), {"c"})
        with self.assertRaisesRegex(ValueError, "Disabled"):
            engine.target_tracks({"spare.argb.01": direct([1, 2, 3])})
        a = Device(1, "C", [4, 2])
        with patch.object(engine, "OpenRGBClient", return_value=SimpleNamespace(devices=[a], disconnect=lambda: None)), redirect_stdout(io.StringIO()):
            instance = engine.LightingEngine()
            instance.close()
        self.assertEqual(a.mode_calls, ["Direct"])

    def test_alias_duplicate_and_specificity_independent_of_order(self):
        self.configure()
        values = {"the-q-continuum-case.light-strip.02": direct("#FF0000"),
                  "case.argb": direct([0, 0, 255])}
        expected = {"ambient": {0: (0, 0, 255), 1: (255, 0, 0), 2: (0, 0, 255), 3: (0, 0, 255)}}
        for items in (values, dict(reversed(list(values.items())))):
            self.assertEqual(engine.address_patches(engine.target_tracks(items), 0), expected)
        with self.assertRaisesRegex(ValueError, "Duplicate target"):
            engine.target_tracks({"case.argb": direct([0, 0, 1]),
                                  "the-q-continuum-case.light-strip": direct([1, 0, 0])})

    def test_hardware_capability_and_order_validation_before_modes(self):
        self.config["controllers"]["c"]["zone_names"] = ["First", "Second"]
        self.configure()
        for fault in ("mode", "order", "counts", "names"):
            a = Device(1, "C", [4, 2])
            a.zones[0].name, a.zones[1].name = "First", "Second"
            if fault == "mode":
                a.modes[0].color_mode = engine.ModeColors.MODE_SPECIFIC
            elif fault == "order":
                a.leds.reverse()
            elif fault == "counts":
                a.zones[1].leds.pop()
            else:
                a.zones[1].name = "Changed"
            with self.subTest(fault=fault), patch.object(engine, "OpenRGBClient", return_value=SimpleNamespace(devices=[a], disconnect=lambda: None)), redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError):
                    engine.LightingEngine()
                self.assertEqual(a.mode_calls, [])

    def test_profile_and_sequence_composition_and_fade(self):
        self.configure()
        a = Device(1, "C", [4, 2])
        sdk = SimpleNamespace(devices=[a], disconnect=lambda: None)
        with tempfile.TemporaryDirectory() as d, patch.object(engine, "ROOT", Path(d)), patch.object(engine, "OpenRGBClient", return_value=sdk), redirect_stdout(io.StringIO()):
            for directory in ("profiles", "sequences"):
                (Path(d) / directory).mkdir()
            def write(path, obj):
                (Path(d) / path).write_text(json.dumps(obj))
            write("profiles/day.json", {"ambient": [0, 0, 0], "targets": {
                "case.argb.02": direct("#0000FF"), "case.argb": direct("#00FF00")}})
            write("profiles/blackout.json", {"ambient": [0, 0, 0]})
            sequence = {
                "title": "Address example", "duration": 2, "final_profile": "day",
                "tracks": {"ambient": [[0, [0, 0, 0]]]},
                "targets": {"case.argb": {"effect": "direct", "track": [[0, [0, 0, 0]], [2, "#00FF00"]]},
                            "case.argb.02": direct("#0000FF")},
                "effects": [{"type": "sparkle", "group": "ambient", "start": 0, "duration": 2,
                             "color": [255, 0, 0], "intensity": 1, "duration_min": .1,
                             "duration_max": .2, "interval_min": .1, "interval_max": .2,
                             "max_per_zone": 2}],
            }
            write("sequences/example.json", sequence)
            instance = engine.LightingEngine()
            try:
                snapshots = []
                def clock(duration, callback):
                    for elapsed in (0, duration / 2, duration):
                        callback(elapsed)
                        snapshots.append([led.color for led in a.leds])
                with patch.object(engine, "run_clock", side_effect=clock), patch.object(engine.SparkleEffect, "render", return_value=[(255, 0, 0)] * 6):
                    instance.play("example")
                    # At midpoint: device wins over sparkle; pixel wins over device;
                    # non-overridden other LEDs retain sparkle.
                    self.assertEqual(snapshots[1], [(0, 127, 0), (0, 0, 255), (0, 127, 0), (0, 127, 0), (255, 0, 0), (255, 0, 0)])
                    self.assertEqual([led.color for led in a.leds], [(0, 255, 0), (0, 0, 255), (0, 255, 0), (0, 255, 0), (0, 0, 0), (0, 0, 0)])
                    snapshots.clear()
                    instance.apply_profile("blackout", duration=2)
                    self.assertEqual(snapshots[1][1], (0, 0, 128))
                    self.assertEqual([led.color for led in a.leds], [(0, 0, 0)] * 6)
                sequence["targets"].pop("case.argb.02")
                write("sequences/example.json", sequence)
                with self.assertRaisesRegex(ValueError, "Final address target/profile mismatch"):
                    engine.load_sequence("example")
            finally:
                instance.close()


if __name__ == "__main__":
    unittest.main()
