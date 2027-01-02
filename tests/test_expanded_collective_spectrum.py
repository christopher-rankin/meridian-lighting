"""Offline regression for the 60+60 Keystone staging variant."""
import contextlib
import io
import unittest

import test_melt_isolation
from src import engine
from examples.keystone.staging import prepare_rapid_assimilation as helper
from examples.keystone.staging import stage_expanded_collective_spectrum as expanded


class ExpandedSpectrumTests(unittest.TestCase):
    def test_expanded_timing_and_preservation(self):
        fixture = test_melt_isolation.MeltIsolationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        root = fixture.root
        with contextlib.redirect_stdout(io.StringIO()):
            for variant, bars in (("continuous",False),("flash",False),("flash",True),
                                  ("routed",False),("routed",True),("routed-core",False),
                                  ("collective-spectrum",False)):
                helper.prepare(root,variant,bars)
        snapshots = {p:p.read_bytes() for folder in ("profiles","sequences")
                     for p in (root/folder).glob("*.json")}
        source = (root/"config/engine.json").read_bytes()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            changes = expanded.prepare(root,engine,helper)
        self.assertEqual(len(changes),2)
        self.assertTrue(all(x[2:]==(30,60) for x in changes))
        self.assertEqual((root/"config/engine.original.json").read_bytes(),source)
        for path, content in snapshots.items():
            self.assertEqual(path.read_bytes(),content)
        for name in expanded.EXPANDED:
            self.assertEqual(len(engine.ADDRESSES.resolve(name).keys),60)
        self.assertEqual(engine.ADDRESSES.resolve("case.argb").keys,
                         engine.ADDRESSES.resolve("motherboard.argb.01").keys)
        self.assertIn("Validated 276 unique pixels",output.getvalue())
        self.assertEqual(engine.load_sequence(expanded.NAME)["duration"],8.5)


if __name__ == "__main__":
    unittest.main()
