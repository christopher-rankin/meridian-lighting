"""Procedural pixel math, configuration and final-frame integration, without hardware."""
import copy
import io
from contextlib import redirect_stdout
from pathlib import Path
import unittest
from unittest.mock import patch

from src import engine
from src.effects import KINDS, ProceduralEffect

ROOT = Path(__file__).resolve().parents[1] / "examples/effect-library"


class EffectTests(unittest.TestCase):
    def setUp(self):
        root = patch.object(engine, "ROOT", ROOT)
        root.start()
        self.addCleanup(root.stop)
        engine.configure(ROOT / "config/engine.example.json")

    def effect(self, kind, **options):
        config = {"type": kind, "targets": ["first-strip"], "start": 0,
                  "duration": 8, "color": [0, 100, 20]}
        config.update(options)
        return ProceduralEffect(config, 12, engine.PIXEL_LAYOUTS, engine.ADDRESSES, fps=engine.CONFIG["fps"])

    def melt(self, **options):
        config = {"targets": ["first-strip", "second-strip"], "start_pixel": "first-strip.04",
                  "edge_color": [0, 250, 50], "settle": 2, "hold": True}
        config.update(options)
        return self.effect("melt", **config)

    @staticmethod
    def samples(effect, timestamp):
        return {(g, i): (c, a) for g, i, c, a in effect.render(timestamp)}

    def test_all_example_effects_and_bounds(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                sequence = engine.load_sequence(kind)
                effect = ProceduralEffect(sequence["effects"][0], sequence["duration"],
                                          engine.PIXEL_LAYOUTS, engine.ADDRESSES, fps=engine.CONFIG["fps"])
                self.assertFalse(self.samples(effect, -1))
                self.assertTrue(any(self.samples(effect, i/30) for i in range(180)))
                for i in range(0, int(sequence["duration"]*30)+1):
                    frame = self.samples(effect, i/30)
                    self.assertTrue(all(0 < a <= 1 and all(0 <= v <= 255 for v in c)
                                        for c, a in frame.values()))
                    self.assertEqual(frame, self.samples(effect, i/30))
                if kind != "melt":
                    self.assertFalse(self.samples(effect, sequence["duration"]))

    def test_spatial_sweeps(self):
        for kind, first in (("center-out", {3,4}), ("ends-in", {0,7}),
                            ("propagation", {0})):
            effect = self.effect(kind, softness=0)
            self.assertEqual({i for g,i in self.samples(effect,0)}, first)
            self.assertEqual(len(self.samples(effect,7.99)), 8)
        reversed_effect = self.effect("propagation", softness=0, reverse=True)
        self.assertEqual(set(self.samples(reversed_effect,0)), {("first",7)})

    def test_chase_orbit_and_scanner(self):
        chase = self.effect("chase", width=2)
        self.assertEqual(set(self.samples(chase,0)), {("first",0)})
        self.assertTrue(any(i > 0 for g,i in self.samples(chase,4)))
        self.assertIn(("first",7), self.samples(chase,7.99))
        orbit = self.effect("orbit", width=2)
        self.assertEqual(set(self.samples(orbit,0)), {("first",0),("first",1),("first",7)})
        scanner = self.effect("scanner", width=1)
        self.assertEqual(set(self.samples(scanner,4)), {("first",7)})
        self.assertEqual(self.samples(scanner,2), self.samples(scanner,6))

    def test_gradient_breathing_wave_pulse(self):
        gradient = self.effect("gradient", end_color="#FF0000")
        sample = self.samples(gradient,0)
        self.assertEqual(sample[("first",0)], ((0,100,20),1))
        self.assertEqual(sample[("first",7)], ((255,0,0),1))
        breath = self.effect("breathing", minimum=0.1)
        self.assertAlmostEqual(self.samples(breath,0)[("first",0)][1],0.1)
        self.assertAlmostEqual(self.samples(breath,4)[("first",0)][1],1)
        wave = self.effect("wave", wavelength=4)
        self.assertIn(("first",0), self.samples(wave,0))
        self.assertNotIn(("first",2), self.samples(wave,0))
        self.assertIn(("first",2), self.samples(wave,4))
        pulse = self.effect("pulse", duty_cycle=0.5)
        self.assertAlmostEqual(self.samples(pulse,2)[("first",0)][1],1)
        self.assertFalse(self.samples(pulse,5))

    def test_melt_starts_at_seed_strict_order_and_settles(self):
        effect = self.melt(randomness=0, variation=0)
        first = self.samples(effect,0)
        self.assertEqual(first,{("first",3): ((0,250,50),1)})
        self.assertLess(effect.arrivals[2], effect.arrivals[4])
        self.assertLess(effect.arrivals[2], effect.arrivals[1])
        self.assertLess(max(effect.arrivals[:8]), min(effect.arrivals[8:]))
        previous = set()
        for i in range(241):
            frame = self.samples(effect,i/30)
            self.assertTrue(previous <= set(frame))
            self.assertLessEqual(len(set(frame) - previous), 1)
            previous = set(frame)
        half = self.samples(effect,1)[("first",3)][0]
        self.assertEqual(half,(0,175,35))
        self.assertEqual(self.samples(effect,2)[("first",3)][0],(0,100,20))
        self.assertEqual(len(self.samples(effect,8)),13)
        self.assertTrue(all(c == (0,100,20) for c,a in self.samples(effect,11).values()))
        self.assertFalse(self.samples(self.melt(hold=False),8))

    def test_melt_randomness_and_logical_entries(self):
        a = self.melt(seed=12, randomness=1, variation=0.3, entry_pixels=["second-strip.03"])
        b = self.melt(seed=12, randomness=1, variation=0.3, entry_pixels=["second-strip.03"])
        c = self.melt(seed=13, randomness=1, variation=0.3, entry_pixels=["second-strip.03"])
        self.assertEqual(a.arrivals,b.arrivals)
        self.assertEqual(a.edge_colors,b.edge_colors)
        self.assertNotEqual(a.arrivals,c.arrivals)
        self.assertNotEqual(a.edge_colors,c.edge_colors)
        self.assertEqual(a.edge_colors[3],(0,250,50))
        self.assertEqual(min(range(8,13), key=lambda i:a.arrivals[i]),10)
        # The second device is configured in reverse physical order. The renderer
        # must resolve its logical .03 address using the existing zone offsets.
        self.assertEqual(a.locations[10],engine.ADDRESSES.locations[engine.ADDRESSES.resolve("second-strip.03").keys[0]])
        ring = self.melt(start_pixel="first-strip.01", closed=["first-strip"], randomness=0)
        self.assertLess(ring.arrivals[1],ring.arrivals[7])
        self.assertLess(ring.arrivals[7],ring.arrivals[2])

    def test_invalid_parameters(self):
        for kind, options in [
            ("gradient", {}), ("wave", {"wavelength":0}), ("pulse", {"duty_cycle":1.1}),
            ("chase", {"width":0}), ("orbit", {"cycles":float("nan")}),
            ("breathing", {"minimum":-1}), ("center-out", {"softness":2}),
            ("scanner", {"reverse":1}), ("propagation", {"intensity":1.1}),
            ("propagation", {"group":"first"}), ("propagation", {"duration":13}),
            ("propagation", {"targets":["first-strip","demo.strip-a.argb.01"]}),
            ("propagation", {"targets":["missing"]}),
            ("propagation", {"color":[0,300,0]}), ("propagation", {"typo":1}),
        ]:
            with self.subTest(kind=kind, options=options), self.assertRaises(ValueError):
                self.effect(kind, **options)
        for options in [
            {"start_pixel":"second-strip.01"}, {"start_pixel":"first-strip"},
            {"targets":["first-strip.04"]}, {"targets":["first-strip","demo.strip-a.argb"]},
            {"entry_pixels":["first-strip.01"]}, {"closed":["second-strip.01"]},
            {"settle":8}, {"randomness":-1}, {"seed":False}, {"variation":2},
            {"hold":"true"}, {"intensity":0.5}, {"edge_color":"not-a-color"},
        ]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.melt(**options)

    def test_layering_and_final_profile_validation(self):
        engine.load_sequence("melt")
        engine.load_sequence("melt-temporary")
        bad = copy.deepcopy(engine.load_sequence("melt"))
        bad["final_profile"] = "day"
        reader = engine.read_json
        def read(path):
            return bad if path.parent.name == "sequences" else reader(path)
        with patch.object(engine,"read_json",side_effect=read), self.assertRaisesRegex(ValueError,"Final address"):
            engine.load_sequence("melt")
        first = self.effect("gradient", end_color="#006414")
        second = self.effect("gradient", end_color="#FF0000",color="#FF0000",intensity=0.5)
        backgrounds = {"first":(0,0,0)}
        frame = engine.procedural_frames([first,second],1,backgrounds,{})
        self.assertEqual(frame["first"][0],(128,50,10))
        self.assertNotEqual(frame,engine.procedural_frames([second,first],1,backgrounds,{}))

    def test_play_uses_composed_melt_frames_and_final_profile(self):
        instance = engine.LightingEngine.__new__(engine.LightingEngine)
        instance.profile = None
        frames = []
        def record(group, background, patch=None, pixels=None):
            frames.append((group, tuple(pixels) if pixels is not None else None, patch))
        def clock(duration, callback):
            for t in (0,1,5,10,12):
                callback(t)
        with patch.object(instance,"render_group",side_effect=record), \
             patch.object(instance,"apply_profile") as final, \
             patch.object(engine,"run_clock",side_effect=clock), redirect_stdout(io.StringIO()):
            instance.play("melt")
        self.assertEqual(frames[0][1][3],(107,255,48))
        self.assertIsNone(frames[1][1])
        self.assertEqual(frames[-2][1],((0,100,20),)*8)
        self.assertEqual(frames[-1][1],((0,100,20),)*5)
        final.assert_called_once_with("assimilated")

    def test_sdk_dispatch_with_persistent_effect_and_direct_pixel_override(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        seq = copy.deepcopy(engine.load_sequence("melt"))
        # A constant direct pixel masks the Melt on that pixel only.
        seq["targets"] = {"second-strip.01": {"effect": "direct", "color": "#FF0000"}}
        profile = engine.read_json(ROOT / "profiles/assimilated.json")
        profile["targets"] = seq["targets"]
        reader = engine.read_json
        def read(path):
            if path.parent.name == "sequences":
                return seq
            if path.stem == "assimilated":
                return profile
            return reader(path)

        instance = engine.LightingEngine.__new__(engine.LightingEngine)
        instance.last, instance.current, instance.targets = {}, {}, {}
        endpoints = {}
        for group, size in (("first", 8), ("second", 5)):
            endpoint = SimpleNamespace(leds=[None]*size, set_color=Mock(), set_colors=Mock())
            endpoints[group] = endpoint
            instance.targets[group] = [engine.LightTarget(endpoint)]
        def clock(duration, callback):
            for t in (0, 4, 9, 12):
                callback(t)
        with patch.object(engine, "read_json", side_effect=read), \
             patch.object(engine, "run_clock", side_effect=clock), redirect_stdout(io.StringIO()):
            instance.play("melt")
        self.assertEqual(instance.profile, "assimilated")
        self.assertEqual(instance.last["second"], ("pixels", ((255,0,0),)+((0,100,20),)*4))
        self.assertEqual(instance.current["first"], (0,100,20))
        for endpoint in endpoints.values():
            self.assertTrue(endpoint.set_colors.called)
        final_colors = endpoints["second"].set_colors.call_args.args[0]
        self.assertEqual((final_colors[0].red, final_colors[0].green, final_colors[0].blue), (255,0,0))

    def test_group_mode_without_named_devices_and_pending_hardware(self):
        from src.addressing import AddressBook
        cfg = {"type":"center-out", "group":"legacy", "start":0,
               "duration":4, "color":"#00FF00", "softness":0}
        effect = ProceduralEffect(cfg,4,{"legacy":[3,2]},AddressBook({},{}))
        self.assertEqual(set(self.samples(effect,0)), {("legacy",2)})
        self.assertEqual(len(self.samples(effect,3.99)),5)
        with self.assertRaisesRegex(ValueError,"Missing pixel layout"):
            ProceduralEffect(cfg,4,{},AddressBook({},{}))
        example = ROOT.parent / "keystone"
        engine.configure(example / "config/engine.example.json")
        with self.assertRaisesRegex(ValueError,"Disabled"):
            self.effect("melt",targets=["dimm01.argb"],start_pixel="dimm01.argb.01")
        with self.assertRaisesRegex(ValueError,"whole ARGB"):
            self.effect("melt",targets=["motherboard01.led"],start_pixel="motherboard01.led")

    def test_melt_serializes_arrivals_across_devices_and_fps(self):
        # At several configured rates, each normal-cadence frame should
        # introduce at most one previously untouched pixel, even at a ring
        # seam or when two expanding fronts would previously have tied.
        for fps in (10, 24, 30, 60):
            for randomness in (0, 0.5, 1):
                with self.subTest(fps=fps, randomness=randomness), patch.dict(engine.CONFIG, {"fps": fps}):
                    effect = self.melt(start=0.017, randomness=randomness,
                                       closed=["first-strip"], entry_pixels=["second-strip.03"])
                    previous = set()
                    for frame_index in range(8 * fps + 2):
                        frame = set(self.samples(effect, frame_index / fps))
                        self.assertTrue(previous <= frame)
                        self.assertLessEqual(len(frame - previous), 1)
                        previous = frame
                    self.assertEqual(len(previous), 13)
                    ordered = sorted(effect.arrivals)
                    self.assertEqual(len(set(ordered)), 13)
                    self.assertFalse(effect.frame_spacing_limited)
                    self.assertAlmostEqual(ordered[-1], 6)
                    self.assertTrue(all(b-a >= 1/fps for a,b in zip(ordered,ordered[1:])))
                    self.assertLess(max(effect.arrivals[:8]), min(effect.arrivals[8:]))

    def test_melt_short_duration_and_dropped_frames_preserve_deadline(self):
        # There are only three 30-FPS frame intervals for 12 arrivals.
        # Compress evenly rather than extending the timeline or clumping
        # arrivals, and still settle every pixel at the configured end.
        effect = self.melt(duration=0.2, settle=0.1, randomness=1)
        ordered = sorted(effect.arrivals)
        self.assertEqual(len(set(ordered)), 13)
        self.assertTrue(effect.frame_spacing_limited)
        self.assertAlmostEqual(ordered[-1], 0.1)
        for a,b in zip(ordered,ordered[1:]):
            self.assertAlmostEqual(b-a, 0.1/12)
        self.assertEqual(len(self.samples(effect,0)),1)
        self.assertGreater(len(self.samples(effect,1/30)),1)
        self.assertEqual(len(self.samples(effect,0.2)),13)
        self.assertTrue(all(c == (0,100,20) for c,a in self.samples(effect,0.2).values()))
        # A skipped frame may also cross several otherwise distinct arrivals.
        normal = self.melt(randomness=0.8)
        self.assertGreater(len(self.samples(normal,5)),1)
        self.assertEqual(len(self.samples(normal,8)),13)

    def test_keystone_melt_demo_introduces_only_one_new_pixel_per_frame(self):
        example = ROOT.parent / "keystone"
        with patch.object(engine, "ROOT", example):
            engine.configure(example / "config/engine.example.json")
            sequence = engine.load_sequence("melt-demo")
            fps = engine.CONFIG["fps"]
            effect = ProceduralEffect(sequence["effects"][0], sequence["duration"],
                                      engine.PIXEL_LAYOUTS, engine.ADDRESSES, fps=fps)
            previous = set()
            introduced = 0
            for index in range(int(sequence["duration"] * fps) + 1):
                frame = set(self.samples(effect, index / fps))
                new = frame - previous
                self.assertLessEqual(len(new), 1)
                self.assertTrue(previous <= frame)
                if any(group == "ambient" for group, _ in new):
                    self.assertTrue(all(slot in previous for slot in effect.locations[:15]))
                introduced += len(new)
                previous = frame
            self.assertEqual(introduced, 45)
            self.assertEqual(len(previous), 45)
