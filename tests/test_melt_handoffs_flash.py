"""Explicit propagation boundaries and synchronized completion pulse."""
import copy
import unittest
from pathlib import Path
from unittest.mock import patch

from src import engine
from src.effects import ProceduralEffect, parse_flash

ROOT = Path(__file__).resolve().parents[1] / "examples/effect-library"


class MeltHandoffFlashTests(unittest.TestCase):
    def setUp(self):
        context = patch.object(engine, "ROOT", ROOT)
        context.start()
        self.addCleanup(context.stop)
        engine.configure(ROOT / "config/engine.example.json")

    def config(self, mode="parallel"):
        return {"type": "melt", "propagation": mode, "start": 0, "duration": 8,
                "settle": 1, "hold": True, "edge_color": "#58E82A",
                "color": "#000800", "randomness": 0.5, "variation": 0.12,
                "devices": [{"address": "first-strip", "start_pixels": [2, 6]},
                            {"address": "second-strip", "start_pixel": 2,
                             "edge_color": "#0000FF", "color": "#000020"}]}

    def compile(self, cfg):
        return ProceduralEffect(cfg, 8, engine.PIXEL_LAYOUTS, engine.ADDRESSES, fps=30)

    @staticmethod
    def frame(effect, t):
        return {(g,i): rgb for g,i,rgb,_ in effect.render(t)}

    def test_stop_and_independent_root(self):
        cfg = self.config("routed")
        cfg["isolate"] = True
        cfg["devices"][0]["spread"] = "stop"
        cfg["completion_flash"] = {"enabled": True, "timing": "extend_duration"}
        effect = self.compile(cfg)
        self.assertEqual(len(effect.active_locations), 8)
        self.assertTrue(all(g == "first" for g,i in self.frame(effect,8.15)))
        self.assertTrue(all(g == "first" for g,i in self.frame(effect,8.5)))
        init = {"first":(0,0,0), "second":(1,2,3)}
        bg = {"first":(10,10,10), "second":(4,5,6)}
        composed = engine.procedural_frames([effect],8.15,bg,{},initial=init)
        self.assertNotIn("second", composed)
        cfg["devices"][1]["root"] = True
        self.assertEqual(len(self.compile(cfg).active_locations),13)

    def test_next_handoff_triggers_and_delays(self):
        for when in ("covered", "settled", "pixel"):
            with self.subTest(when=when):
                cfg = self.config("routed")
                handoff = {"when":when,"delay":0.25}
                if when == "pixel":
                    handoff["pixel"] = "first-strip.06"
                cfg["devices"][0].update(spread="next",handoff=handoff)
                cfg["devices"][1]["delay"] = 0.25
                a = self.compile(cfg)
                trigger = (a.arrivals[5] if when=="pixel" else
                           max(a.arrivals[:8]) + (1 if when=="settled" else 0))
                self.assertAlmostEqual(min(a.arrivals[8:]),trigger+0.5)
                self.assertLessEqual(max(a.arrivals)+1,8+1e-9)
                self.assertEqual(a.arrivals,self.compile(cfg).arrivals)
                self.assertEqual(len(set(a.arrivals[:8])),8)
                self.assertEqual(len(set(a.arrivals[8:])),5)

    def test_invalid_routes(self):
        cases = [
            {"spread":"branch","spread_to":["second-strip"]},
            {"spread":"branch","spread_to":["second-strip","demo.strip-b.argb"]},
            {"spread":"next","spread_to":["first-strip"]},
            {"spread":"next","spread_to":["second-strip.01"]},
            {"spread":"next","spread_to":["missing"]},
            {"spread":"stop","handoff":{"when":"covered"}},
            {"spread":"next","handoff":{"when":"pixel","pixel":"second-strip.01"}},
            {"spread":"next","handoff":{"when":"pixel","pixel":9}},
            {"spread":"next","handoff":{"when":"covered","pixel":1}},
            {"spread":"next","handoff":{"when":"settled","delay":8}},
            {"spread":"next","handoff":{"when":"typo"}},
            {"root":"yes"},
        ]
        for changes in cases:
            cfg=self.config("routed")
            cfg["devices"][0].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.compile(cfg)
        cfg=self.config("routed")
        cfg["devices"][0]["spread"]="next"
        cfg["devices"][1].update(spread="next",spread_to=["first-strip"])
        with self.assertRaisesRegex(ValueError,"cycle"):
            self.compile(cfg)
        cfg=self.config()
        cfg["devices"][0]["spread"]="stop"
        with self.assertRaisesRegex(ValueError,"routed"):
            self.compile(cfg)
        cfg=self.config("routed")
        cfg["devices"][0]["root"]=False
        with self.assertRaisesRegex(ValueError,"root"):
            self.compile(cfg)

    def test_default_flash_extends_or_reserves_duration(self):
        cfg=self.config()
        original=self.compile(cfg)
        cfg["completion_flash"]={"enabled":True,"timing":"extend_duration"}
        extended=self.compile(cfg)
        self.assertEqual(extended.duration,8)
        self.assertEqual(extended.end,8.5)
        self.assertEqual(extended.arrivals,original.arrivals)
        for t in (0,0.5,3,7,8):
            self.assertEqual(self.frame(extended,t),self.frame(original,t))
        peak=self.frame(extended,8.15)
        self.assertEqual(set(rgb for (g,i),rgb in peak.items() if g=="first"),{(88,232,42)})
        self.assertEqual(set(rgb for (g,i),rgb in peak.items() if g=="second"),{(0,0,255)})
        self.assertEqual(self.frame(extended,8.5),self.frame(original,8))
        cfg["completion_flash"]["timing"]="within_duration"
        within=self.compile(cfg)
        self.assertEqual(within.duration,7.5)
        self.assertEqual(within.end,8)
        self.assertEqual(self.frame(within,7.65),peak)
        self.assertEqual(self.frame(within,8),self.frame(original,8))
        cfg["completion_flash"]["enabled"]=False
        self.assertEqual(self.compile(cfg).arrivals,original.arrivals)
        self.assertEqual(self.compile(cfg).end,8)

    def test_repeated_flash_color_and_temporary_release(self):
        cfg=self.config()
        cfg["hold"]=False
        cfg["isolate"]=True
        cfg["completion_flash"]={"enabled":True,"color":"#FFFFFF","repetitions":2,
                                 "timing":"extend_duration","transition":"linear"}
        effect=self.compile(cfg)
        self.assertEqual(effect.end,9)
        for t in (8.15,8.65):
            self.assertEqual(set(self.frame(effect,t).values()),{(255,255,255)})
        self.assertEqual(self.frame(effect,8.5)[("first",0)],(0,8,0))
        self.assertEqual(self.frame(effect,8.5)[("second",0)],(0,0,32))
        self.assertFalse(self.frame(effect,9))
        bg={"first":(1,2,3),"second":(4,5,6)}
        self.assertEqual(engine.procedural_frames([effect],9,bg,{},initial=bg),{})

    def test_invalid_flash_parameters(self):
        for options in ({"enabled":"true"},{"rise":0},{"fall":-1},{"hold":-1},
                        {"repetitions":0},{"repetitions":True},{"color":"green"},
                        {"timing":"later"},{"transition":"typo"},{"unknown":1},
                        {"repetitions":10**400},{"rise":float("inf")}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                parse_flash({"enabled":True,**options})
        cfg=self.config()
        cfg["completion_flash"]={"enabled":True,"repetitions":16}
        with self.assertRaisesRegex(ValueError,"propagation time"):
            self.compile(cfg)

    def test_legacy_flash_inherits_nominal_edge(self):
        cfg={"type":"melt","targets":["first-strip"],"start_pixel":"first-strip.03",
             "start":0,"duration":8,"settle":1,"hold":True,"edge_color":"#58E82A",
             "color":"#000800","variation":0.5,"completion_flash":{"enabled":True,
             "timing":"extend_duration"}}
        effect=self.compile(cfg)
        self.assertEqual(set(self.frame(effect,8.15).values()),{(88,232,42)})
