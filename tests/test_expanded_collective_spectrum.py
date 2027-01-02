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
        frames = list(expanded.diagnostic_frames(engine.ADDRESSES))
        self.assertEqual(len(frames),63)
        def locations(frame):
            return {(g,i) for g,patch in frame[1].items() for i in patch}
        first, second, full = map(locations, frames[:3])
        self.assertEqual(len(first),60)
        self.assertEqual(len(second),60)
        self.assertFalse(first & second)
        self.assertEqual(first | second,full)
        self.assertEqual(len(full),120)
        swept = set()
        for frame in frames[3:]:
            loc = locations(frame)
            self.assertEqual(len(loc),2)
            self.assertFalse(swept & loc)
            swept |= loc
        self.assertEqual(swept,full)
        with contextlib.redirect_stdout(io.StringIO()):
            name = expanded.retime(root,engine,helper,10.0)
        self.assertEqual(engine.load_sequence(name)["duration"],10.5)
        self.assertEqual(engine.load_sequence(expanded.NAME)["duration"],8.5)
        self.assertEqual(engine.load_sequence(name)["effects"][0]["duration"],10)
        self.assertEqual(engine.load_sequence(name)["effects"][0]["completion_flash"],
                         engine.load_sequence(expanded.NAME)["effects"][0]["completion_flash"])
        with contextlib.redirect_stdout(io.StringIO()):
            fan_name = expanded.retime(root,engine,helper,10.0,True)
        with contextlib.redirect_stdout(io.StringIO()):
            organic_name = expanded.retime(root,engine,helper,14.0,True,True)
        organic = engine.load_sequence(organic_name)
        self.assertEqual(organic["duration"],14.5)
        compiled = helper.compile_effect(organic["effects"][0],14.5)
        self.assertEqual(compiled.count,276)
        self.assertFalse(compiled.frame_spacing_limited)
        for n in expanded.EXPANDED:
            a = engine.ADDRESSES.resolve(n)
            arrivals = sorted(compiled.arrivals[compiled.locations.index(engine.ADDRESSES.locations[k])]
                              for k in a.keys)
            self.assertGreater(arrivals[-1]-arrivals[0],4)
            self.assertEqual(len(set(arrivals)),60)
        with contextlib.redirect_stdout(io.StringIO()):
            chunk_name = expanded.retime(root,engine,helper,14.0,True,True,True)
        chunk = engine.load_sequence(chunk_name)
        compiled = helper.compile_effect(chunk["effects"][0],14.5)
        self.assertEqual(compiled.count,276)
        for n in expanded.EXPANDED:
            a = engine.ADDRESSES.resolve(n)
            order = sorted(range(60),key=lambda i: compiled.arrivals[
                           compiled.locations.index(engine.ADDRESSES.locations[a.keys[i]])])
            groups = [order[i:i+6] for i in range(0,60,6)]
            self.assertEqual(len({g[0]//6 for g in groups}),10)
            self.assertTrue(all(len({i//6 for i in g})==1 for g in groups))
            self.assertNotEqual([g[0]//6 for g in groups],list(range(10)))
        with contextlib.redirect_stdout(io.StringIO()):
            short_name = expanded.retime(root,engine,helper,9.0,True,True,True)
        short = engine.load_sequence(short_name)
        self.assertEqual(short["duration"],9.5)
        self.assertEqual(short["effects"][0]["duration"],9)
        short_effect = helper.compile_effect(short["effects"][0],9.5)
        self.assertEqual(short_effect.count,276)
        self.assertFalse(short_effect.frame_spacing_limited)
        with contextlib.redirect_stdout(io.StringIO()):
            instant_name = expanded.retime(root,engine,helper,9.0,True,True,True,True)
        instant = engine.load_sequence(instant_name)
        instant_effect = helper.compile_effect(instant["effects"][0],9.5)
        self.assertAlmostEqual(max(instant_effect.arrivals),8.9,places=7)
        self.assertEqual(instant["duration"],9.5)
        self.assertEqual(instant_effect.flash,short_effect.flash)
        self.assertEqual(instant_effect.count,276)
        self.assertEqual(instant["targets"],short["targets"])
        for n in expanded.EXPANDED:
            self.assertEqual(helper.device_timings(instant_effect,n),helper.device_timings(short_effect,n))
        with contextlib.redirect_stdout(io.StringIO()):
            takeover_name = expanded.flash_takeover(root,engine,helper,instant_name)
        takeover = engine.load_sequence(takeover_name)
        takeover_effect = helper.compile_effect(takeover["effects"][0],9.5)
        self.assertEqual(takeover_effect.arrivals,instant_effect.arrivals)
        self.assertEqual(takeover_effect.flash_start,sorted(instant_effect.arrivals)[-3])
        self.assertAlmostEqual(takeover_effect.end-takeover_effect.flash_start,.5)
        self.assertEqual(takeover["duration"],9.5)
        self.assertEqual(len([a for a in takeover_effect.arrivals if a>takeover_effect.flash_start]),2)
        self.assertEqual(engine.load_sequence(instant_name),instant)
        with contextlib.redirect_stdout(io.StringIO()):
            dread_name = expanded.collective_dread(root,engine,helper,takeover_name)
        dread = engine.load_sequence(dread_name)
        dread_effect = helper.compile_effect(dread["effects"][0],9.5)
        self.assertEqual(dread_effect.arrivals,takeover_effect.arrivals)
        self.assertEqual(dread_effect.flash_start,takeover_effect.flash_start)
        self.assertEqual(dread_effect.end,takeover_effect.end)
        self.assertEqual(dread_effect.flash.color,takeover_effect.flash.color)
        self.assertEqual(dread_effect.trail_colors,takeover_effect.trail_colors)
        self.assertEqual(dread_effect.flash.final_color,(3,4,0))
        self.assertEqual({rgb for _,_,rgb,_ in dread_effect.render(9.5)},{(3,4,0)})
        self.assertEqual(engine.load_sequence(takeover_name),takeover)
        self.assertEqual(set(engine.load_profile(dread["final_profile"]).values()),{(3,4,0)})
        fan = engine.load_sequence(fan_name)
        before = engine.load_sequence(name)
        self.assertEqual(fan["effects"],before["effects"])
        self.assertEqual(fan["duration"],10.5)
        for rgb in ("motherboard01.rgb","motherboard02.rgb"):
            self.assertTrue(any(t<10 and c=="#A4C832" for t,c in fan["targets"][rgb]["track"]))
            self.assertEqual([f for f in fan["targets"][rgb]["track"] if f[0]>10],
                             [f for f in before["targets"][rgb]["track"] if f[0]>10])

    def test_dim_colors_and_brightness_limit(self):
        self.assertEqual(expanded.test_color((4,8,0)),(4,8,0))
        self.assertEqual(expanded.test_color((3,4,0)),(3,4,0))
        self.assertEqual(expanded.test_color((0,0,0)),(0,0,0))
        self.assertEqual(expanded.test_color((255,255,255)),(38,38,38))
        colors = [(4,8,0),(48,68,12),(105,140,32),(164,200,50),(210,230,92)]
        peaks = [max(expanded.test_color(c)) for c in colors]
        self.assertEqual(peaks, sorted(set(peaks)))
        self.assertLessEqual(max(peaks),38)


if __name__ == "__main__":
    unittest.main()
