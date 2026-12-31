"""Deterministic multi-stage Melt trail behavior and validation."""
import unittest
from pathlib import Path
from unittest.mock import patch

from src import engine
from src.effects import ProceduralEffect, parse_trail

ROOT = Path(__file__).resolve().parents[1] / "examples/effect-library"


class MeltTrailTests(unittest.TestCase):
    def setUp(self):
        ctx = patch.object(engine, "ROOT", ROOT)
        ctx.start()
        self.addCleanup(ctx.stop)
        engine.configure(ROOT / "config/engine.example.json")

    def config(self, unit="pixels"):
        return {"type":"melt","start":0,"duration":12,"hold":True,"settle":2,
                "propagation":"parallel","randomness":0,"variation":0,
                "devices":[{"address":"first-strip","start_pixels":[4,7]},
                           {"address":"second-strip","start_pixel":3}],
                "trail":[{"color":"#FFFFFF",unit:1},
                         {"color":"#008000",unit:2,"hold":1,"transition":"linear"},
                         {"color":"#002000",unit:2,"transition":"smooth"}]}

    def compile(self, cfg):
        return ProceduralEffect(cfg,15,engine.PIXEL_LAYOUTS,engine.ADDRESSES,fps=30)

    @staticmethod
    def frame(effect,t):
        return {(g,i):rgb for g,i,rgb,_ in effect.render(t)}

    def test_stage_boundaries_and_hold(self):
        trail = parse_trail(self.config()["trail"])
        edge = (255,255,255)
        self.assertEqual(trail.sample(0,edge),edge)
        self.assertEqual(trail.sample(0.99,edge),edge)
        self.assertEqual(trail.sample(2,edge),(128,192,128))
        self.assertEqual(trail.sample(3,edge),(0,128,0))
        self.assertEqual(trail.sample(3.99,edge),(0,128,0))
        self.assertEqual(trail.sample(5,edge),(0,80,0))
        self.assertEqual(trail.sample(6,edge),(0,32,0))
        self.assertEqual(trail.sample(100,edge),(0,32,0))

    def test_all_transition_curves(self):
        expected = {"linear":128, "smooth":128, "immediate":255}
        for curve in ("linear","smooth","exponential","immediate"):
            with self.subTest(curve=curve):
                trail = parse_trail([{"color":"#000000","seconds":1},
                                     {"color":"#FF0000","seconds":1,"transition":curve}])
                mid = trail.sample(1.5,(0,0,0))[0]
                if curve == "exponential":
                    self.assertGreater(mid,128)
                    self.assertLess(mid,255)
                elif curve == "smooth":
                    self.assertLessEqual(abs(mid-expected[curve]),1)
                else:
                    self.assertEqual(mid,expected[curve])
                self.assertEqual(trail.sample(2,(0,0,0)),(255,0,0))

    def test_pixel_based_progress_follows_arrivals_and_virtual_tail(self):
        effect = self.compile(self.config())
        first = sorted(range(8),key=effect.arrivals.__getitem__)
        origin = effect.locations[first[0]]
        second = effect.arrivals[first[1]]
        self.assertEqual(self.frame(effect,second)[origin],(255,255,255))
        third = effect.arrivals[first[2]]
        self.assertEqual(self.frame(effect,third)[origin],(128,192,128))
        clock = effect.trail_clocks[first[0]]
        last = first[-1]
        self.assertEqual(self.frame(effect,clock.times[-1])[effect.locations[last]],(255,255,255))
        self.assertEqual(self.frame(effect,clock.times[-1]+2)[effect.locations[last]],(0,32,0))
        self.assertTrue(all(rgb==(0,32,0) for rgb in self.frame(effect,12).values()))

    def test_time_based_reserves_actual_stage_duration(self):
        effect = self.compile(self.config("seconds"))
        self.assertTrue(all(value==6 for value in effect.settle_times))
        self.assertLessEqual(max(effect.arrivals),6)
        loc=effect.locations[3]
        self.assertEqual(self.frame(effect,2)[loc],(128,192,128))
        self.assertEqual(self.frame(effect,3.8)[loc],(0,128,0))
        self.assertEqual(self.frame(effect,6)[loc],(0,32,0))
        self.assertEqual(len(self.frame(effect,12)),13)

    def test_per_device_replacement_and_inherited_endpoints(self):
        cfg = self.config()
        cfg["devices"][0].update(edge_color="#AAFFFF",color="#0000FF")
        cfg["devices"][1]["trail"]=[{"color":"#FF0000","seconds":0.5},
                                  {"color":"#FFFF00","seconds":1.5}]
        effect=self.compile(cfg)
        self.assertEqual(effect.energy_trails[0].first,(170,255,255))
        self.assertEqual(effect.energy_trails[0].last,(0,0,255))
        self.assertEqual(effect.energy_trails[8].unit,"seconds")
        self.assertEqual(effect.energy_trails[8].first,(255,0,0))
        self.assertEqual(self.frame(effect,12)[effect.locations[8]],(255,255,0))
        self.assertEqual(self.frame(effect,12)[effect.locations[0]],(0,0,255))

    def test_collision_no_reignition_and_render_order_independent(self):
        cfg=self.config()
        cfg["devices"][0]["closed_loop"]=True
        effect=self.compile(cfg)
        prev={}
        for t in range(361):
            frame=self.frame(effect,t/30)
            for key,rgb in frame.items():
                if key in prev:
                    self.assertTrue(all(a<=b for a,b in zip(rgb,prev[key])))
            prev=frame
        late=self.frame(effect,9)
        self.frame(effect,1)
        self.assertEqual(self.frame(effect,9),late)

    def test_legacy_targets_with_trail_and_temporary_behavior(self):
        cfg=self.config()
        del cfg["devices"]
        cfg.update(targets=["first-strip","second-strip"],start_pixel="first-strip.04",
                   propagation="sequential",hold=False)
        effect=self.compile(cfg)
        self.assertEqual(self.frame(effect,0)[("first",3)],(255,255,255))
        self.assertFalse(self.frame(effect,12))
        self.assertLess(max(effect.arrivals[:8]),min(effect.arrivals[8:]))

    def test_invalid_stages_and_conflicts(self):
        for invalid in ([],None,[{}],[{"color":"#FF0000","pixels":0}],
                        [{"color":"#FF0000","pixels":1.5}],
                        [{"color":"#FF0000","seconds":1,"pixels":1}],
                        [{"color":"#FF0000","pixels":1},{"color":"#00FF00","seconds":1}],
                        [{"color":"#FF0000","seconds":1,"hold":-1}],
                        [{"color":"#FF0000","pixels":1,"transition":"linear"}],
                        [{"color":"#FF0000","seconds":1},{"color":"#00FF00","seconds":1,"transition":"typo"}],
                        [{"color":"#FF0000","seconds":15}]):
            cfg=self.config()
            cfg["trail"]=invalid
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):
                self.compile(cfg)
        cfg=self.config()
        cfg["color"]="#FF0000"
        with self.assertRaises(ValueError):
            self.compile(cfg)
        cfg=self.config()
        cfg["devices"][0]["trail"]=[{"color":"#FF0000","pixels":1}]
        cfg["devices"][0]["edge_color"]="#00FF00"
        with self.assertRaises(ValueError):
            self.compile(cfg)

    def test_demo_validation_and_persistence(self):
        for kit in ("effect-library","keystone"):
            root=ROOT.parent/kit
            with patch.object(engine,"ROOT",root):
                engine.configure(root/"config/engine.example.json")
                for name in ("assimilation","lava","glaciation","reclamation","liquid-gold"):
                    with self.subTest(kit=kit,name=name):
                        seq=engine.load_sequence("melt-"+name)
                        effect=ProceduralEffect(seq["effects"][-1],seq["duration"],
                                                engine.PIXEL_LAYOUTS,engine.ADDRESSES)
                        self.assertTrue(all(effect.energy_trails))
                        self.assertEqual(len(self.frame(effect,effect.duration)),
                                         effect.count if effect.hold else 0)

    def test_arbitrary_number_of_stages_and_settled_endpoint(self):
        trail = parse_trail([{"color":[i,0,0],"pixels":1,"transition":"immediate"}
                             for i in range(20)])
        for i in range(20):
            self.assertEqual(trail.sample(i,(0,0,0)),(i,0,0))
        self.assertEqual(trail.sample(100,(0,0,0)),(19,0,0))

    def test_skipped_frames_and_short_pixel_trail_keep_deadline(self):
        cfg=self.config()
        cfg.update(duration=0.2,settle=0.1)
        effect=self.compile(cfg)
        self.assertTrue(effect.frame_spacing_limited)
        final=self.frame(effect,0.2)
        self.assertEqual(len(final),13)
        self.assertTrue(all(rgb==(0,32,0) for rgb in final.values()))
        cfg["hold"]=False
        self.assertFalse(self.frame(self.compile(cfg),0.2))
