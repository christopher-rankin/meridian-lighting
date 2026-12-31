"""Multi-origin Melt contract: deterministic topology, timing and composition."""
import unittest
from pathlib import Path
from unittest.mock import patch

from src import engine
from src.effects import ProceduralEffect, distances
import random

ROOT = Path(__file__).resolve().parents[1] / "examples/effect-library"


class MultiMeltTests(unittest.TestCase):
    def setUp(self):
        context = patch.object(engine, "ROOT", ROOT)
        context.start()
        self.addCleanup(context.stop)
        engine.configure(ROOT / "config/engine.example.json")

    def config(self, mode="parallel", **kw):
        return dict(type="melt", start=0, duration=12, color="#005500",
                    edge_color="#55FF00", settle=2, hold=True, propagation=mode,
                    devices=[dict(address="first-strip", start_pixels=[6, 2], closed_loop=True),
                             dict(address="second-strip", start_pixel=3)], **kw)

    def compile(self, config):
        return ProceduralEffect(config, 15, engine.PIXEL_LAYOUTS, engine.ADDRESSES,
                                fps=engine.CONFIG["fps"])

    @staticmethod
    def frame(effect, t):
        return {(g, i): (rgb, opacity) for g, i, rgb, opacity in effect.render(t)}

    def test_parallel_origins_and_individual_arrivals(self):
        for fps in (10, 30, 60):
            for randomness in (0, 0.6, 1):
                with self.subTest(fps=fps, randomness=randomness), patch.dict(engine.CONFIG, {"fps": fps}):
                    effect = self.compile(self.config(randomness=randomness))
                    self.assertEqual(effect.arrivals[5], 0)
                    self.assertEqual(effect.arrivals[10], 0)
                    self.assertGreater(effect.arrivals[1], 0)
                    self.assertEqual(sorted(range(8), key=lambda i:effect.arrivals[i])[:2], [5,1])
                    previous = set()
                    for i in range(12*fps+1):
                        frame = set(self.frame(effect, i/fps))
                        self.assertTrue(previous <= frame)
                        for group in ("first", "second"):
                            self.assertLessEqual(sum(g == group for g,_ in frame-previous), 1)
                        previous = frame
                    self.assertEqual(len(previous), 13)

    def test_sequential_and_staggered(self):
        seq = self.config("sequential")
        seq["devices"][1]["delay"] = 0.5
        effect = self.compile(seq)
        self.assertGreater(min(effect.arrivals[8:])-max(effect.arrivals[:8]), 0.5)
        self.assertEqual(len(set(effect.arrivals)), 13)
        staggered = self.config("staggered")
        staggered["devices"][1]["delay"] = 2
        effect = self.compile(staggered)
        self.assertAlmostEqual(min(effect.arrivals[8:]), 2)
        self.assertGreater(max(effect.arrivals[:8]), 2)
        self.assertLessEqual(max(effect.arrivals), 10 + 1e-9)

    def test_speed_settle_palette_and_persistence(self):
        cfg = self.config()
        cfg["devices"][0].update(speed=3, randomness=0, variation=0, color="#000099",
                                 edge_color="#FFFFFF", settle=1)
        cfg["devices"][1].update(speed=0.5, start_pixel="second-strip.03", settle=3)
        effect = self.compile(cfg)
        self.assertLess(max(effect.arrivals[:8]), max(effect.arrivals[8:]))
        self.assertEqual(self.frame(effect,0)[("first",5)], ((255,255,255),1))
        self.assertEqual(self.frame(effect,1)[("first",5)], ((0,0,153),1))
        terminal = self.frame(effect,15)
        self.assertEqual(terminal[("first",5)], ((0,0,153),1))
        self.assertEqual(terminal[("second",2)], ((0,85,0),1))
        cfg["hold"] = False
        self.assertFalse(self.frame(self.compile(cfg),12))

    def test_collisions_never_retrigger_pixels(self):
        effect = self.compile(self.config(randomness=0, variation=0))
        self.assertEqual(len(set(effect.arrivals[:8])),8)
        previous = {}
        for tick in range(361):
            frame = self.frame(effect, tick/30)
            for location, (rgb, _) in frame.items():
                if location in previous:
                    self.assertLessEqual(rgb[0], previous[location][0])
                    self.assertLessEqual(rgb[1], previous[location][1])
                previous[location] = rgb
        # The ring seam is real only when explicitly declared.
        self.assertEqual(distances(8,[0,4],True,random.Random(1),0), [0,1,2,1,0,1,2,1])
        self.assertEqual(distances(8,[0,4],False,random.Random(1),0), [0,1,2,1,0,1,2,3])

    def test_all_origins_and_dense_fixed_deadline(self):
        cfg = self.config()
        cfg.update(duration=0.2,settle=0.1)
        cfg["devices"][0]["start_pixels"] = list(range(1,9))
        effect = self.compile(cfg)
        self.assertTrue(effect.frame_spacing_limited)
        self.assertEqual(len(set(effect.arrivals[:8])),8)
        self.assertLessEqual(max(effect.arrivals),0.1+1e-9)
        self.assertEqual(len(self.frame(effect,0.2)),13)

    def test_proposed_aliases_and_determinism(self):
        cfg = {"effect":"melt","propagation":"parallel","duration":12,
               "leading_color":"#FFFFFF","trailing_color":"#005500",
               "settle_duration":2,"persist":True,"devices":[
                   {"address":"first-strip","start_pixels":[2,6],"seed":7},
                   {"address":"second-strip","start_pixel":4,"randomness":0.9}]}
        a,b = self.compile(cfg),self.compile(cfg)
        self.assertEqual(a.arrivals,b.arrivals)
        self.assertEqual(a.edge_colors,b.edge_colors)
        self.assertEqual(self.frame(a,2),self.frame(b,2))
        cfg["devices"][0]["seed"] = 8
        self.assertNotEqual(a.arrivals[:8],self.compile(cfg).arrivals[:8])

    def test_reject_invalid_structured_configuration(self):
        cases = [
            lambda c:c.update(propagation="unknown"),
            lambda c:c.update(targets=["first-strip"]),
            lambda c:c.update(devices=[]),
            lambda c:c["devices"][0].update(start_pixels=[1,1]),
            lambda c:c["devices"][0].update(start_pixels=[]),
            lambda c:c["devices"][0].update(start_pixels=[9]),
            lambda c:c["devices"][0].update(start_pixels=["second-strip.01"]),
            lambda c:c["devices"][0].update(start_pixel=2),
            lambda c:c["devices"][0].update(closed_loop=1),
            lambda c:c["devices"][0].update(speed=0),
            lambda c:c["devices"][0].update(delay=2),
            lambda c:c["devices"][0].update(settle=12),
            lambda c:c["devices"][0].update(intensity=0.5),
            lambda c:c["devices"][0].update(typo=42),
            lambda c:c["devices"][1].update(address="demo.strip-a.argb"),
            lambda c:c["devices"][1].update(address="unknown"),
            lambda c:c.update(trailing_color="#000000"),
        ]
        for change in cases:
            cfg = self.config()
            change(cfg)
            with self.subTest(cfg=cfg), self.assertRaises(ValueError):
                self.compile(cfg)
        cfg = self.config("sequential")
        for device in cfg["devices"]:
            device["delay"] = 6
        with self.assertRaises(ValueError):
            self.compile(cfg)

    def test_five_demos_validate_and_complete(self):
        for kit in ("effect-library","keystone"):
            root = ROOT.parent / kit
            with patch.object(engine,"ROOT",root):
                engine.configure(root/"config/engine.example.json")
                for name in ("assimilation","lava","glaciation","reclamation","liquid-gold"):
                    with self.subTest(kit=kit,name=name):
                        sequence = engine.load_sequence("melt-"+name)
                        effect = ProceduralEffect(sequence["effects"][-1],sequence["duration"],
                                                   engine.PIXEL_LAYOUTS,engine.ADDRESSES,fps=30)
                        frame = self.frame(effect,effect.start+effect.duration)
                        self.assertEqual(len(frame),effect.count if effect.hold else 0)
                self.assertEqual(engine.load_sequence("melt-demo" if kit=="keystone" else "melt")["effects"][0]["type"],"melt")

    def test_play_and_final_profile_handoff(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        import io
        from contextlib import redirect_stdout

        instance = engine.LightingEngine.__new__(engine.LightingEngine)
        instance.last, instance.current, instance.targets = {}, {}, {}
        endpoints = {}
        for group, size in (("first",8),("second",5)):
            endpoint = SimpleNamespace(leds=[None]*size,set_color=Mock(),set_colors=Mock())
            endpoints[group] = endpoint
            instance.targets[group] = [engine.LightTarget(endpoint)]
        def clock(duration, callback):
            for t in (0,1,4,8,16,18):
                callback(t)
        with patch.object(engine,"run_clock",side_effect=clock), redirect_stdout(io.StringIO()):
            instance.play("melt-glaciation")
        self.assertEqual(instance.profile,"melt-glaciation")
        self.assertEqual(instance.last["first"],("pixels",((49,89,170),)*8))
        self.assertEqual(instance.last["second"],("pixels",((82,140,180),)*5))
        self.assertTrue(all(endpoint.set_colors.called for endpoint in endpoints.values()))

    def test_keystone_parallel_arrival_pacing(self):
        root = ROOT.parent/"keystone"
        with patch.object(engine,"ROOT",root):
            engine.configure(root/"config/engine.example.json")
            seq = engine.load_sequence("melt-assimilation")
            effect = ProceduralEffect(seq["effects"][0],seq["duration"],engine.PIXEL_LAYOUTS,
                                      engine.ADDRESSES,fps=30)
            self.assertEqual(effect.count,75)
            # Aura 00 and Aura 01 share the logical ambient zone, but are
            # independent device paths and have separate arrival budgets.
            devices = [set(effect.locations[:15]),set(effect.locations[15:45]),
                       set(effect.locations[45:])]
            previous = set()
            for i in range(16*30+1):
                frame = set(self.frame(effect,i/30))
                self.assertTrue(previous <= frame)
                for addresses in devices:
                    self.assertLessEqual(len((frame-previous)&addresses),1)
                previous = frame
            self.assertEqual(len(previous),75)

    def test_holding_final_profile_mismatch_rejected(self):
        seq = engine.load_sequence("melt-glaciation")
        seq["final_profile"] = "day"
        reader = engine.read_json
        def read(path):
            return seq if path.parent.name == "sequences" else reader(path)
        with patch.object(engine,"read_json",side_effect=read), self.assertRaisesRegex(ValueError,"Final address"):
            engine.load_sequence("melt-glaciation")
