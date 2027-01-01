"""Regression coverage for Melt ownership at the composed SDK-frame level."""
import copy
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from src import engine
from src.effects import ProceduralEffect
from examples.keystone.staging.prepare_rapid_assimilation import (
    prepare, device_timings, CORE_TIMELINE, COLLECTIVE_SPECTRUM, spectrum_trail,
)

ROOT = Path(__file__).resolve().parents[1]


class MeltIsolationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        shutil.copytree(ROOT / "examples/keystone", self.root, dirs_exist_ok=True)
        ctx = patch.object(engine, "ROOT", self.root)
        ctx.start()
        self.addCleanup(ctx.stop)
        cfg = engine.read_json(self.root / "config/engine.example.json")
        # Synthetic fixture mirrors the staging SDK shape; not a claim about
        # physical DIMM slot order or strip length.
        for i, controller in enumerate(("dimm-71", "dimm-72", "dimm-73", "dimm-70"), 1):
            cfg["devices"][f"dimm{i:02d}"].update(
                enabled=True, mapping={"controller":controller, "sdk_zone":0})
        cfg["devices"]["motherboard-argb1"]["aliases"] = ["case.argb"]
        del cfg["devices"]["case-strip"]
        self.write("config/engine.json", cfg)
        engine.configure()
        source = engine.read_json(self.root / "sequences/melt-assimilation.json")
        source.update(duration=8, final_profile="rapid-assimilation")
        effect = source["effects"][0]
        effect.pop("isolate", None)
        effect.update(duration=8, settle_duration=1, trailing_color="#000800")
        effect["trail"] = [
            {"color":"#58E82A","pixels":1},
            {"color":"#147224","pixels":3,"hold":1,"transition":"smooth"},
            {"color":"#000800","pixels":5,"transition":"smooth"},
        ]
        effect["devices"].extend(
            [{"address":f"aura{i:02d}.argb","start_pixels":[10,21]} for i in range(2,5)]
            + [{"address":f"dimm{i:02d}.argb","start_pixels":[3]} for i in range(1,5)]
            + [{"address":"wraith-fan.argb","start_pixel":1},
               {"address":"case.argb","start_pixels":[10,21]}])
        for group, frames in source["tracks"].items():
            original = frames[0][1]
            source["tracks"][group] = [[0,original],[1.6,original],
                                       [2.4,[88,232,42]],[3.2,[20,114,36]],[8,[0,8,0]]]
        self.write("sequences/rapid-assimilation.json", source)
        self.write("profiles/rapid-assimilation.json", {g:[0,8,0] for g in engine.GROUPS})
        self.source = source

    def write(self, path, value):
        (self.root / path).write_text(json.dumps(value))

    def compile(self, cfg):
        return ProceduralEffect(cfg, 8, engine.PIXEL_LAYOUTS, engine.ADDRESSES, fps=30)

    def test_full_staging_sequence_isolates_and_never_reignites(self):
        with redirect_stdout(io.StringIO()):
            path = prepare(self.root)
            self.assertEqual(prepare(self.root), path)
        scene = engine.read_json(path)
        self.assertEqual(scene["tracks"], self.source["tracks"])
        self.assertEqual(scene["final_profile"], self.source["final_profile"])
        self.assertEqual({k:v for k,v in scene["effects"][0].items() if k!="isolate"},
                         self.source["effects"][0])
        self.assertEqual(engine.read_json(self.root/"sequences/rapid-assimilation.json"), self.source)
        effect = self.compile(scene["effects"][0])
        baseline = self.compile(self.source["effects"][0])
        self.assertEqual(effect.arrivals, baseline.arrivals)
        self.assertEqual(effect.edge_colors, baseline.edge_colors)
        self.assertEqual(len(effect.locations),216)
        initial = {g:tuple(f[0][1]) for g,f in scene["tracks"].items()}
        t = 2.4
        backgrounds = {g:engine.keyframe_color(f,t) for g,f in scene["tracks"].items()}
        old = engine.procedural_frames([baseline], t, backgrounds, {})
        new = engine.procedural_frames([effect], t, backgrounds, {}, initial=initial)
        future = [(g,i) for (g,i),arrival in zip(effect.locations,effect.arrivals)
                  if arrival>t and g=="ambient"]
        self.assertTrue(future)
        for group,index in future:
            self.assertEqual(old[group][index], (88,232,42))
            self.assertEqual(new[group][index], initial[group])
        # Exercise the actual play callback and outgoing pixel frames at each
        # 30 FPS tick. Direct targets on other LEDs remain independent.
        scene["targets"] = {"wraith-logo.argb":{"effect":"direct","track":[
            [0,[30,62,92]],[2.4,[88,232,42]],[8,[0,8,0]]]}}
        self.write("sequences/rapid-assimilation-continuous.json",scene)
        instance = engine.LightingEngine.__new__(engine.LightingEngine)
        instance.last, instance.current = {}, {}
        output = {}
        previous = {}
        settled = set()
        arrivals = dict(zip(effect.locations,effect.arrivals))
        samples = []
        def pixels(group, colors, background):
            output[group] = tuple(colors)
        def clock(duration, callback):
            self.assertEqual(duration,8)
            for tick in range(241):
                elapsed = tick / 30
                callback(elapsed)
                for key,arrival in arrivals.items():
                    group,index=key
                    rgb=output[group][index]
                    if elapsed<arrival:
                        self.assertEqual(rgb,initial[group])
                    elif key in previous:
                        self.assertTrue(all(a<=b for a,b in zip(rgb,previous[key])),
                                        (key,elapsed,rgb,previous[key]))
                    if key in settled:
                        self.assertEqual(rgb,(0,8,0))
                    if elapsed>=arrival:
                        previous[key]=rgb
                        if rgb==(0,8,0):
                            settled.add(key)
                if tick==72:
                    samples.append(output["wraith"][0])
                    self.assertEqual(output["motherboard"][0], (88,232,42))
            self.assertEqual(len(settled),216)
            self.assertEqual(sum(len(colors) for colors in output.values()),222)
            self.assertTrue(all(rgb==(0,8,0) for colors in output.values() for rgb in colors))
        with patch.object(instance,"pixels",side_effect=pixels), \
             patch.object(instance,"apply_profile") as final, \
             patch.object(engine,"run_clock",side_effect=clock), redirect_stdout(io.StringIO()):
            instance.play("rapid-assimilation-continuous")
        self.assertEqual(samples,[(88,232,42)])
        final.assert_called_once_with("rapid-assimilation")

    def test_staging_flash_and_routed_variants(self):
        with redirect_stdout(io.StringIO()):
            flash_path = prepare(self.root, "flash")
            route_path = prepare(self.root, "routed")
        flash = engine.load_sequence(flash_path.stem)
        route = engine.load_sequence(route_path.stem)
        self.assertEqual(flash["duration"], 8.5)
        self.assertEqual(route["duration"], 8.5)
        baseline = self.compile(self.source["effects"][0])
        flash_effect = self.compile(flash["effects"][0])
        routed_effect = self.compile(route["effects"][0])
        self.assertEqual(flash_effect.arrivals, baseline.arrivals)
        self.assertEqual(flash_effect.edge_colors, baseline.edge_colors)
        self.assertEqual(len(routed_effect.active_locations), 216)
        # Check real outgoing composed frames, including non-Melt LEDs.
        instance = engine.LightingEngine.__new__(engine.LightingEngine)
        instance.last, instance.current = {}, {}
        output = {}
        def pixels(group, colors, background):
            output[group] = tuple(colors)
        active = set(routed_effect.active_locations)
        def clock(duration, callback):
            self.assertEqual(duration, 8.5)
            for t in (8, 8.15, 8.5):
                callback(t)
                self.assertEqual(sum(len(v) for v in output.values()),222)
                for group, colors in output.items():
                    for i,rgb in enumerate(colors):
                        expected = (88,232,42) if t==8.15 and (group,i) in active else (0,8,0)
                        self.assertEqual(rgb, expected)
        for name in (flash_path.stem, route_path.stem):
            with patch.object(instance,"pixels",side_effect=pixels), \
                 patch.object(instance,"apply_profile") as final, \
                 patch.object(engine,"run_clock",side_effect=clock), redirect_stdout(io.StringIO()):
                instance.play(name)
            final.assert_called_once_with("rapid-assimilation")
        # The routed demo branches at DIMM 01, then each route hands off
        # after coverage; converging handoffs start a target only once.
        cfg = copy.deepcopy(route["effects"][0])
        items = {engine.ADDRESSES.resolve(d["address"]).device:d for d in cfg["devices"]}
        def entry(name):
            return items[engine.ADDRESSES.resolve(name).device]
        def times(effect,name):
            keys=engine.ADDRESSES.resolve(name).keys
            return [effect.arrivals[effect.locations.index(engine.ADDRESSES.locations[k])] for k in keys]
        self.assertAlmostEqual(min(times(routed_effect,"dimm01.argb")),
                               max(times(routed_effect,"wraith-ring.argb")))
        self.assertAlmostEqual(min(times(routed_effect,"dimm02.argb")),
                               min(times(routed_effect,"aura00.argb")))
        entry("dimm04.argb").update(spread="next",spread_to=[entry("motherboard.argb.01")["address"]])
        converged=self.compile(cfg)
        earliest=min(max(times(converged,"dimm04.argb")),max(times(converged,"aura04.argb")))
        self.assertAlmostEqual(min(times(converged,"motherboard.argb.01")),earliest)
        self.assertEqual(len(set(times(converged,"motherboard.argb.01"))),30)

    def test_statement_bars_join_only_completion_flash(self):
        bars = {engine.ADDRESSES.locations[key]
                for name in ("motherboard01.rgb", "motherboard02.rgb")
                for key in engine.ADDRESSES.resolve(name).keys}
        self.assertEqual(len(bars), 2)
        for variant in ("flash", "routed"):
            with self.subTest(variant=variant), redirect_stdout(io.StringIO()):
                old = prepare(self.root, variant)
                statement = prepare(self.root, variant, statement_bars=True)
                scene = engine.load_sequence(statement.stem)
                previous = engine.load_sequence(old.stem)
                self.assertEqual(scene["duration"], 8.5)
                self.assertEqual(scene["effects"], previous["effects"])
                self.assertEqual(scene["tracks"], previous["tracks"])
                self.assertEqual(scene["final_profile"], previous["final_profile"])
                self.assertEqual(prepare(self.root, variant, True), statement)
                instance = engine.LightingEngine.__new__(engine.LightingEngine)
                instance.last, instance.current = {}, {}
                output = {}
                def pixels(group, colors, background):
                    output[group] = tuple(colors)
                effect = self.compile(scene["effects"][0])
                case = engine.ADDRESSES.resolve("case.argb.01")
                group, index = engine.ADDRESSES.locations[case.keys[0]]
                def clock(duration, callback):
                    self.assertEqual(duration, 8.5)
                    for t in (0, 1.6, 2.4, 3.2, 7.99, 8, 8.05,
                              8.1, 8.15, 8.2, 8.3, 8.4, 8.5):
                        callback(t)
                        actual = {output[g][i] for g,i in bars}
                        if t <= 8:
                            expected = (0,0,0)
                        elif t < 8.1:
                            expected = engine.interpolate((0,0,0),(88,232,42),(t-8)/0.1)
                        else:
                            expected = output[group][index]
                        self.assertEqual(actual, {expected})
                        if t == 8.15:
                            self.assertEqual(actual, {(88,232,42)})
                        if t == 8.5:
                            self.assertEqual(actual, {(0,8,0)})
                        # Every reached ARGB pixel retains the original Melt.
                        for g,i,rgb,_ in effect.render(t):
                            self.assertEqual(output[g][i], rgb)
                with patch.object(instance,"pixels",side_effect=pixels), \
                     patch.object(instance,"solid"), \
                     patch.object(instance,"apply_profile") as final, \
                     patch.object(engine,"run_clock",side_effect=clock):
                    instance.play(statement.stem)
                final.assert_called_once_with("rapid-assimilation")
        with self.assertRaisesRegex(ValueError, "require a completion flash"):
            prepare(self.root, "continuous", statement_bars=True)

    def test_routed_core_compiled_choreography_and_statement(self):
        with redirect_stdout(io.StringIO()) as report:
            original = prepare(self.root, "routed", True)
            original_bytes = original.read_bytes()
            core = prepare(self.root, "routed-core")
            self.assertEqual(prepare(self.root, "routed-core", True), core)
        self.assertEqual(original.read_bytes(), original_bytes)
        self.assertEqual(core.stem, "rapid-assimilation-routed-core")
        self.assertIn("Covered", report.getvalue())
        scene = engine.load_sequence(core.stem)
        previous = engine.load_sequence(original.stem)
        self.assertEqual(scene["duration"], 8.5)
        for key in ("tracks", "targets", "final_profile"):
            self.assertEqual(scene[key], previous[key])
        cfg = scene["effects"][0]
        self.assertEqual(cfg["duration"], 8)
        self.assertEqual(cfg["completion_flash"], previous["effects"][0]["completion_flash"])
        effect = self.compile(cfg)
        baseline = self.compile(previous["effects"][0])
        self.assertEqual(effect.edge_colors, baseline.edge_colors)
        self.assertEqual(effect.trail_colors, baseline.trail_colors)
        self.assertEqual(effect.energy_trails, baseline.energy_trails)
        self.assertEqual(effect.active_locations, baseline.active_locations)
        self.assertFalse(effect.frame_spacing_limited)
        timings = {name: device_timings(effect, name) for name in CORE_TIMELINE}
        for name, (first, last, settled) in timings.items():
            expected_first, expected_settled = CORE_TIMELINE[name]
            self.assertAlmostEqual(first, expected_first)
            self.assertAlmostEqual(settled, expected_settled if expected_settled is not None else 2.45)
            self.assertAlmostEqual(last, settled - 1.0)
        self.assertEqual(sorted(timings, key=lambda n: timings[n][2])[-5:],
                         ["dimm01.argb", "dimm02.argb", "dimm03.argb",
                          "wraith-ring.argb", "dimm04.argb"])
        for item in cfg["devices"]:
            if item["spread"] == "stop":
                continue
            self.assertEqual(item["handoff"]["when"], "pixel")
            addr = engine.ADDRESSES.resolve(item["address"])
            times = [effect.arrivals[effect.locations.index(engine.ADDRESSES.locations[k])]
                     for k in addr.keys]
            trigger = times[item["handoff"]["pixel"]-1]
            self.assertLess(trigger, max(times))
            for target in item["spread_to"]:
                child = next(d for d in cfg["devices"] if
                             engine.ADDRESSES.resolve(d["address"]).device ==
                             engine.ADDRESSES.resolve(target).device)
                self.assertAlmostEqual(device_timings(effect, target)[0], trigger + child["delay"])
        # Inspect actual outgoing frames through the full sequence and flash.
        bars = {engine.ADDRESSES.locations[k]
                for name in ("motherboard01.rgb", "motherboard02.rgb")
                for k in engine.ADDRESSES.resolve(name).keys}
        instance = engine.LightingEngine.__new__(engine.LightingEngine)
        instance.last, instance.current = {}, {}
        output, settled_pixels = {}, set()
        arrivals = dict(zip(effect.locations, effect.arrivals))
        def pixels(group, colors, background):
            output[group] = tuple(colors)
        def clock(duration, callback):
            self.assertEqual(duration, 8.5)
            for tick in range(256):
                t = tick / 30
                callback(t)
                if t <= 8:
                    self.assertEqual({output[g][i] for g,i in bars}, {(0,0,0)})
                    for g,i in settled_pixels:
                        self.assertEqual(output[g][i], (0,8,0))
                    settled_pixels.update((g,i) for (g,i), arrival in arrivals.items()
                                          if arrival <= t and output[g][i] == (0,8,0))
                if tick in (243, 244, 245, 246):
                    self.assertEqual({output[g][i] for g,i in bars | set(arrivals)}, {(88,232,42)})
                if tick == 255:
                    self.assertEqual({output[g][i] for g,i in bars | set(arrivals)}, {(0,8,0)})
            self.assertEqual(len(settled_pixels), 216)
        with patch.object(instance,"pixels",side_effect=pixels), \
             patch.object(instance,"apply_profile") as final, \
             patch.object(engine,"run_clock",side_effect=clock), redirect_stdout(io.StringIO()):
            instance.play(core.stem)
        final.assert_called_once_with("rapid-assimilation")

    def test_collective_spectrum_preserves_routed_core_and_original_files(self):
        # Exercise a per-device trail override and an ambient zone keyframe.
        cfg = self.source["effects"][0]
        cfg["devices"][0]["trail"] = copy.deepcopy(cfg["trail"])
        cfg["devices"][0]["leading_color"] = "#58E82A"
        cfg["devices"][0]["trailing_color"] = "#000800"
        self.source["tracks"]["motherboard"].insert(-1, [5, [0, 24, 0]])
        self.write("sequences/rapid-assimilation.json", self.source)
        with redirect_stdout(io.StringIO()):
            routed = prepare(self.root, "routed", True)
            core = prepare(self.root, "routed-core")
            snapshots = {path: path.read_bytes() for folder in ("profiles", "sequences")
                         for path in (self.root / folder).glob("*.json")}
            spectrum = prepare(self.root, "collective-spectrum")
            self.assertEqual(prepare(self.root, "collective-spectrum"), spectrum)
        for path, content in snapshots.items():
            self.assertEqual(path.read_bytes(), content)
        self.assertTrue(routed.exists())
        self.assertEqual(spectrum.stem, "rapid-assimilation-collective-spectrum")
        old = engine.load_sequence(core.stem)
        scene = engine.load_sequence(spectrum.stem)
        self.assertEqual(scene["duration"], 8.5)
        self.assertEqual(scene["final_profile"], spectrum.stem)
        self.assertEqual(engine.load_profile(spectrum.stem), {g:(4,8,0) for g in engine.GROUPS})
        for group, frames in scene["tracks"].items():
            self.assertEqual([f[0] for f in frames], [f[0] for f in old["tracks"][group]])
            self.assertEqual(frames[0], old["tracks"][group][0])
        self.assertEqual(scene["tracks"]["motherboard"][-2], [5,[20,32,6]])
        effect = self.compile(scene["effects"][0])
        baseline = self.compile(old["effects"][0])
        for attr in ("arrivals", "settle_times", "locations", "active_locations", "trail_ranks", "opacities"):
            self.assertEqual(getattr(effect, attr), getattr(baseline, attr))
        self.assertEqual(effect.duration, 8)
        self.assertEqual(effect.flash.color, (210,230,92))
        self.assertEqual(effect.flash.duration, 0.5)
        for new, previous in zip(effect.energy_trails, baseline.energy_trails):
            self.assertEqual(new.total, previous.total)
            self.assertEqual(new.unit, previous.unit)
            self.assertEqual([stage[0] for stage in new.stages],
                             [(164,200,50),(105,140,32),(48,68,12),(4,8,0)])
        for new, previous in zip(scene["effects"][0]["devices"], old["effects"][0]["devices"]):
            for key in ("address", "start_pixels", "start_pixel", "seed", "speed",
                        "delay", "root", "spread", "spread_to", "handoff"):
                self.assertEqual(new.get(key), previous.get(key))
        bars = {engine.ADDRESSES.locations[k]
                for name in ("motherboard01.rgb", "motherboard02.rgb")
                for k in engine.ADDRESSES.resolve(name).keys}
        instance = engine.LightingEngine.__new__(engine.LightingEngine)
        instance.last, instance.current = {}, {}
        output, settled = {}, set()
        arrivals = dict(zip(effect.locations, effect.arrivals))
        def pixels(group, colors, background):
            output[group] = tuple(colors)
        def clock(duration, callback):
            self.assertEqual(duration, 8.5)
            for tick in range(256):
                t = tick/30
                callback(t)
                if t <= 8:
                    self.assertEqual({output[g][i] for g,i in bars}, {(0,0,0)})
                    self.assertTrue(all(output[g][i] == (4,8,0) for g,i in settled))
                    settled.update((g,i) for (g,i), arrival in arrivals.items()
                                   if arrival <= t and output[g][i] == (4,8,0))
                if 243 <= tick <= 246:
                    self.assertEqual({output[g][i] for g,i in bars | set(arrivals)}, {(210,230,92)})
                if tick == 250:
                    self.assertEqual(len({output[g][i] for g,i in bars | set(arrivals)}), 1)
                if tick == 255:
                    self.assertEqual({rgb for colors in output.values() for rgb in colors}, {(4,8,0)})
            self.assertEqual(len(settled),216)
        with patch.object(instance,"pixels",side_effect=pixels), \
             patch.object(instance,"apply_profile") as final, \
             patch.object(engine,"run_clock",side_effect=clock), redirect_stdout(io.StringIO()):
            instance.play(spectrum.stem)
        final.assert_called_once_with(spectrum.stem)

    def test_collective_spectrum_trail_budget_and_conflict(self):
        # A short final pixel stage borrows width from the previous stage.
        short = [{"color":"#58E82A","pixels":1},
                 {"color":"#147224","pixels":2,"hold":1},
                 {"color":"#000800","pixels":1}]
        new = spectrum_trail(short)
        self.assertEqual(sum(s["pixels"] + s.get("hold",0) for s in new),5)
        self.assertEqual([s["color"] for s in new], [COLLECTIVE_SPECTRUM[k] for k in
                         ("leading","intermediate","residual","settled")])
        time = [{"color":"#58E82A","seconds":0.1},
                {"color":"#147224","seconds":0.2,"hold":0.1},
                {"color":"#000800","seconds":0.4,"hold":0.2}]
        new = spectrum_trail(time)
        self.assertAlmostEqual(sum(s["seconds"] + s.get("hold",0) for s in time),
                               sum(s["seconds"] + s.get("hold",0) for s in new))
        name = "rapid-assimilation-collective-spectrum"
        profile = self.root / "profiles" / (name + ".json")
        scene = self.root / "sequences" / (name + ".json")
        scene.write_text("custom scene")
        with self.assertRaises(FileExistsError):
            prepare(self.root, "collective-spectrum")
        self.assertFalse(profile.exists())
        self.assertEqual(scene.read_text(), "custom scene")
        scene.unlink()
        profile.write_text("custom profile")
        with self.assertRaises(FileExistsError):
            prepare(self.root, "collective-spectrum")
        self.assertFalse(scene.exists())
        self.assertEqual(profile.read_text(), "custom profile")

    def test_routed_core_preserves_existing_scene_on_incompatible_tail(self):
        self.source["effects"][0]["settle_duration"] = 3
        self.write("sequences/rapid-assimilation.json", self.source)
        with self.assertRaisesRegex(ValueError, "cannot fit the routed-core timing"):
            prepare(self.root, "routed-core")
        self.assertFalse((self.root/"sequences/rapid-assimilation-routed-core.json").exists())
        self.assertEqual(engine.read_json(self.root/"sequences/rapid-assimilation.json"), self.source)

    def test_rejects_overlapping_layers_by_physical_location(self):
        cfg = copy.deepcopy(self.source["effects"][0])
        cfg["isolate"] = True
        effect = self.compile(cfg)
        for address in ("case.argb.01","motherboard.argb.01","cpu.ring.05"):
            patches=engine.address_patches(engine.target_tracks(
                {address:{"effect":"direct","color":"#FFFFFF"}}),0)
            with self.subTest(address=address), self.assertRaisesRegex(ValueError,"Isolated Melt overlaps"):
                engine.validate_melt_isolation([effect],set(),patches)
        with self.assertRaisesRegex(ValueError,"Isolated Melt overlaps"):
            engine.validate_melt_isolation([effect],{"ambient"},{})
        overlay=self.compile({"type":"pulse","targets":["case.argb.02"],"start":2,
                              "duration":2,"color":"#FFFFFF"})
        with self.assertRaisesRegex(ValueError,"Isolated Melt overlaps"):
            engine.validate_melt_isolation([effect,overlay],set(),{})
        # Sequence validation, not just the helper, rejects an alias overlap.
        scene=copy.deepcopy(self.source)
        scene["effects"][0]["isolate"]=True
        scene["targets"]={"case.argb.01":{"effect":"direct","color":"#000800"}}
        self.write("sequences/conflict.json",scene)
        with self.assertRaisesRegex(ValueError,"Isolated Melt overlaps"):
            engine.load_sequence("conflict")

    def test_temporary_release_and_delayed_start(self):
        cfg={"type":"melt","devices":[{"address":"aura00.argb","start_pixels":[1,30],
                                     "delay":0.5}],
             "propagation":"staggered","start":1,"duration":5,"color":"#000800",
             "settle":1,"isolate":True,"hold":False,"intensity":0.5}
        effect=self.compile(cfg)
        initial={g:(0,0,0) for g in engine.GROUPS}
        backgrounds={g:(100,100,100) for g in engine.GROUPS}
        for t in (0,0.9,1,1.49):
            pixels=engine.procedural_frames([effect],t,backgrounds,{},initial=initial)
            self.assertEqual(pixels["ambient"][:30],[(0,0,0)]*30)
            self.assertEqual(pixels["ambient"][30:],[(100,100,100)]*120)
        self.assertEqual(engine.procedural_frames([effect],6,backgrounds,{},initial=initial),{})
        cfg["isolate"]="true"
        with self.assertRaisesRegex(ValueError,"isolate must be boolean"):
            self.compile(cfg)
