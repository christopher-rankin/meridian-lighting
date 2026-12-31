"""Offline validation of the standalone example configuration sets."""
import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from src import engine

ROOT = Path(__file__).resolve().parents[1]


class ExampleTests(unittest.TestCase):
    def test_example_sets_validate_offline(self):
        for name in ("keystone", "generic-strip", "effect-library"):
            with self.subTest(example=name):
                example = ROOT / "examples" / name
                with patch.object(engine, "ROOT", example), patch.object(
                    engine, "OpenRGBClient", side_effect=AssertionError("No SDK access")
                ), redirect_stdout(io.StringIO()):
                    engine.configure(example / "config" / "engine.example.json")
                    engine.validate()
                    if name == "keystone":
                        self.assertEqual(len(engine.ADDRESSES.definitions), 20)
                        self.assertEqual(len(engine.ADDRESSES.active), 14)
                        self.assertEqual(engine.load_sequence("assimilated")["final_profile"], "assimilated")
                        self.assertEqual(engine.ADDRESSES.resolve("cpu.ring.15").identity,
                                         engine.ADDRESSES.resolve("wraith-ring.argb.15").identity)
                        self.assertEqual(engine.load_sequence("melt-demo")["final_profile"], "melt-demo")
                    elif name == "generic-strip":
                        self.assertEqual(engine.ADDRESSES.resolve("case.argb.01").keys,
                                         (("demo-controller", 0, 7),))
                        self.assertEqual(engine.load_sequence("pixel-sweep")["final_profile"], "day")
                        with self.assertRaisesRegex(ValueError, "Disabled"):
                            engine.ADDRESSES.resolve("spare.argb")
                    else:
                        self.assertEqual(engine.load_sequence("melt")["final_profile"], "assimilated")
                        self.assertEqual(engine.load_sequence("melt-temporary")["final_profile"], "day")
