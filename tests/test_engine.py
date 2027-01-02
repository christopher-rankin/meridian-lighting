"""Offline unit and mocked-SDK acceptance tests; no RGB hardware is accessed."""
import copy
import io
import json
import socket
import shutil
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src import engine


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tests/fixtures/baseline"


class EngineTests(unittest.TestCase):
    def setUp(self):
        # Never discover operator-installed profiles or sequences in a baseline test.
        root_patch = patch.object(engine, "ROOT", BASELINE)
        root_patch.start()
        self.addCleanup(root_patch.stop)
        engine.configure(ROOT / "config/engine.example.json")

    def test_baseline_config(self):
        with redirect_stdout(io.StringIO()):
            engine.validate()
        for name in ("blue-horizon", "dark-horizon"):
            self.assertEqual(engine.load_sequence(name)["duration"], 16.0)

    def test_play_listing_shortcuts(self):
        outputs = []
        for args in (["list"], ["play", "ls"], ["play", "--list"]):
            with self.subTest(args=args), patch.object(engine, "configure"), \
                    patch.object(engine.sys, "argv", ["meridian-lighting", *args]), \
                    patch.object(engine, "remote_command") as remote, \
                    redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(engine.main(), 0)
                remote.assert_not_called()
                outputs.append(stdout.getvalue())
        self.assertEqual(outputs, [outputs[0]] * 3)
        self.assertIn("blue-horizon", outputs[0])
        self.assertIn("16.0s", outputs[0])
        self.assertIn("Blue Horizon", outputs[0])
        self.assertLess(outputs[0].index("blue-horizon"), outputs[0].index("dark-horizon"))

        with patch.object(engine, "configure"), \
                patch.object(engine.sys, "argv", ["meridian-lighting", "play", "blue-horizon"]), \
                patch.object(engine, "remote_command", return_value=0) as remote:
            self.assertEqual(engine.main(), 0)
            remote.assert_called_once_with("play", "blue-horizon")

    def test_custom_scenes_do_not_contaminate_baseline_validation(self):
        # A user may install example scenes that reference aliases absent from
        # the sanitized baseline map. Runtime validation must still reject them.
        with tempfile.TemporaryDirectory() as directory:
            custom = Path(directory)
            shutil.copytree(BASELINE / "profiles", custom / "profiles")
            shutil.copytree(BASELINE / "sequences", custom / "sequences")
            for kind in ("profiles", "sequences"):
                shutil.copyfile(ROOT / "examples" / "keystone" / kind / "assimilated.json",
                                custom / kind / "assimilated.json")
            with patch.object(engine, "ROOT", custom), redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(ValueError, "Unknown lighting address: cpu.ring"):
                    engine.validate()
            # Baseline fixtures remain isolated, and cleanup restores ROOT.
            self.assertEqual(engine.ROOT, BASELINE)
            with redirect_stdout(io.StringIO()):
                engine.validate()

    def test_invalid_engine_config(self):
        for mutate in (
            lambda c: c.update(fps=0),
            lambda c: c.update(fps=float("nan")),
            lambda c: c["sdk"].update(port=65536),
            lambda c: c["zones"]["wraith"].update(members=[]),
            lambda c: c["controllers"]["aura-terminal"].update(zone_lengths=[30, -1]),
            lambda c: c["schedule"].update(day_start="25:00"),
            lambda c: c["schedule"].update(day_start="23:00"),
            lambda c: c["schedule"]["boot"].update(day={"sequence": "blue-horizon", "profile": "day"}),
        ):
            config = copy.deepcopy(engine.CONFIG)
            mutate(config)
            with self.subTest(config=config):
                with self.assertRaises(ValueError):
                    engine.validate_engine_config(config)

    def test_json5_and_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            path.write_text('{ // comment\n "value": [1, 2,], /* block */ }')
            self.assertEqual(engine.read_json(path), {"value": [1, 2]})
            path.write_text('{"value": 1, "value": 2}')
            with self.assertRaises(ValueError):
                engine.read_json(path)

    def test_invalid_sequence_parameters(self):
        original = engine.load_sequence("blue-horizon")
        for mutate in (
            lambda s: s.update(duration=float("inf")),
            lambda s: s["tracks"]["wraith"].insert(1, [0, [0, 0, 0]]),
            lambda s: s["tracks"]["wraith"][-1].__setitem__(1, [1, 2, 3]),
            lambda s: s["effects"][0].update(max_per_zone=1.5),
            lambda s: s["effects"][0].update(interval_max=float("inf")),
            lambda s: s["effects"][0].update(duration=30),
        ):
            sequence = copy.deepcopy(original)
            mutate(sequence)
            reader = engine.read_json
            def read(path):
                return sequence if path.parent.name == "sequences" else reader(path)
            with self.subTest(sequence=sequence), patch.object(engine, "read_json", side_effect=read):
                with self.assertRaises(ValueError):
                    engine.load_sequence("blue-horizon")

    def test_cosine_keyframes(self):
        frames = [[0, [0, 0, 0]], [0.5, [0, 0, 0]], [2.5, [100, 200, 254]]]
        for elapsed, expected in [
            (-1, (0, 0, 0)), (0.25, (0, 0, 0)), (1.5, (50, 100, 127)),
            (2.5, (100, 200, 254)), (10, (100, 200, 254)),
        ]:
            self.assertEqual(engine.keyframe_color(frames, elapsed), expected)

    def test_schedule_boundaries(self):
        for hour, minute, expected in [(0, 0, "night-watch"), (7, 59, "night-watch"),
                                       (8, 0, "day"), (21, 59, "day"), (22, 0, "night-watch")]:
            with self.subTest(hour=hour, minute=minute), patch.object(engine, "datetime") as clock:
                clock.now.return_value = datetime(2026, 1, 1, hour, minute)
                self.assertEqual(engine.scheduled_profile(), expected)

    def test_sparkle_bounds_and_background(self):
        for name in ("blue-horizon", "dark-horizon"):
            cfg = engine.load_sequence(name)["effects"][0]
            effect = engine.SparkleEffect(cfg, [30] * 5)
            effect.rng.seed(42)
            background = (0, 0, 3) if name == "blue-horizon" else (64, 0, 0)
            altered = False
            for frame in range(301):
                elapsed = cfg["start"] + frame / 30
                pixels = effect.render(elapsed, background)
                self.assertEqual(len(pixels), 150)
                self.assertTrue(all(0 <= value <= 255 for p in pixels for value in p))
                for zone in effect.zones:
                    self.assertLessEqual(len(zone["sparkles"]), cfg["max_per_zone"])
                altered |= any(p != background for p in pixels)
            self.assertTrue(altered)
            self.assertEqual(effect.render(cfg["start"] + cfg["duration"], background), [background] * 150)

    def test_mocked_hardware_playback(self):
        class Device:
            def __init__(self, idx, selector, zone_lengths, zone_names=None):
                self.device_id = idx
                self.name = selector["name"]
                self.metadata = SimpleNamespace(serial=selector.get("serial", ""),
                                                location="address " + selector.get("address", ""))
                self.leds = [SimpleNamespace(id=i) for i in range(sum(zone_lengths))]
                self.zones = []
                offset = 0
                for i, n in enumerate(zone_lengths):
                    self.zones.append(SimpleNamespace(leds=self.leds[offset:offset+n], name=zone_names[i] if zone_names else str(i)))
                    offset += n
                self.color = None
                self.mode = None
                self.modes = [SimpleNamespace(name="Direct", color_mode=engine.ModeColors.PER_LED)]
                self.pixel_updates = 0
            def set_mode(self, mode):
                self.mode = mode
            def set_color(self, color, fast=False):
                self.color = (color.red, color.green, color.blue)
            def set_colors(self, colors, fast=False):
                self.pixel_updates += 1

        devices = []
        for definition in engine.CONTROLLERS.values():
            devices.append(Device(len(devices), definition["selector"], definition.get("zone_lengths", [5]), definition.get("zone_names")))

        sdk = SimpleNamespace(devices=list(reversed(devices)), disconnect=lambda: None)

        def run_clock(duration, callback):
            for step in range(round(duration * 30) + 1):
                callback(min(step / 30, duration))

        with patch.object(engine, "OpenRGBClient", return_value=sdk), patch.object(engine, "run_clock", side_effect=run_clock), redirect_stdout(io.StringIO()):
            instance = engine.LightingEngine()
            try:
                self.assertEqual(sum(map(len, instance.devices.values())), 7)
                self.assertTrue(all(d.mode == "Direct" for d in devices))
                for sequence, profile in (("blue-horizon", "day"), ("dark-horizon", "night-watch")):
                    instance.play(sequence)
                    self.assertEqual(instance.profile, profile)
                    for group, color in engine.load_profile(profile).items():
                        self.assertEqual(instance.current[group], color)
                        self.assertTrue(all(d.color == color for d in instance.devices[group]))
                self.assertGreater(instance.devices["ambient"][0].pixel_updates, 0)
            finally:
                instance.close()

    def test_selector_must_match_exactly_once(self):
        instance = engine.LightingEngine.__new__(engine.LightingEngine)
        instance.client = SimpleNamespace(devices=[])
        instance.devices = {}
        with self.assertRaisesRegex(RuntimeError, "Unexpected hardware match"):
            instance.discover()

    def test_request_parser(self):
        for payload in (b'[]\n', b'{"command": "play", "name": []}\n',
                        b'{}\n', b'{"command": "status"}', b' ' * 4097):
            with self.subTest(payload=payload[:100]):
                with self.assertRaises(ValueError):
                    engine.read_request(SimpleNamespace(makefile=lambda mode: io.BytesIO(payload)))
        result = engine.read_request(SimpleNamespace(
            makefile=lambda mode: io.BytesIO(b'{"command": "play", "name": "blue-horizon"}\n')))
        self.assertEqual(result, {"command": "play", "name": "blue-horizon"})

    def test_local_socket_and_malformed_requests(self):
        try:
            with socket.socket(socket.AF_UNIX):
                pass
        except PermissionError:
            self.skipTest("Unix sockets are unavailable in this restricted environment")
        class FakeEngine:
            profile = None
            controllers = {"ambient": object()}
            targets = {"ambient": [object()]}
            def apply_profile(self, name, duration=0):
                self.profile = name
            def play(self, name):
                self.profile = engine.load_sequence(name)["final_profile"]
        stop = threading.Event()
        errors = []
        def schedule():
            if stop.is_set():
                raise KeyboardInterrupt
            return "day"
        def runner():
            try:
                engine.serve(FakeEngine())
            except KeyboardInterrupt:
                pass
            except BaseException as exc:
                errors.append(exc)

        with tempfile.TemporaryDirectory() as directory:
            sock = Path(directory) / "control.sock"
            marker = Path(directory) / "boot-initialized"
            with patch.object(engine, "SOCKET_PATH", sock), patch.object(engine, "BOOT_MARKER", marker), patch.object(engine, "scheduled_profile", side_effect=schedule), redirect_stdout(io.StringIO()):
                thread = threading.Thread(target=runner, daemon=True)
                thread.start()
                try:
                    deadline = time.monotonic() + 3
                    while not sock.exists() and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertTrue(sock.exists(), repr(errors))
                    self.assertEqual(sock.stat().st_mode & 0o777, 0o600)
                    for payload in (b'[]\n', b'{"command": "play", "name": []}\n', b'{}\n'):
                        with socket.socket(socket.AF_UNIX) as client:
                            client.settimeout(2)
                            client.connect(str(sock))
                            client.sendall(payload)
                            with client.makefile() as incoming:
                                self.assertIn("error", json.loads(incoming.readline()))
                    self.assertEqual(engine.remote_command("status"), 0)
                    self.assertEqual(engine.remote_command("play", "dark-horizon"), 0)
                finally:
                    stop.set()
                    thread.join(3)
                self.assertFalse(thread.is_alive())
                self.assertFalse(errors)
                self.assertFalse(sock.exists())


if __name__ == "__main__":
    unittest.main()
