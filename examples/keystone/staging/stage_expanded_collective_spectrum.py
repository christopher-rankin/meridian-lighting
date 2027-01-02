#!/usr/bin/env python3
"""Prepare and optionally play a private, rollback-safe Keystone expansion."""
import argparse
import copy
import math
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

BASE = "rapid-assimilation-collective-spectrum"
NAME = BASE + "-expanded"
RELEASE = "342d891a431c5624559b284193ce2735e8f128ca"
EXPANDED = ("aura00.argb", "motherboard.argb.01")
MAX_TEST_COMPONENT = 38
SETTLED_FLOOR = 8
SERVICE = "meridian-lighting.service"


def test_color(rgb):
    """Keep dim colors exact; compress brighter colors without changing hue."""
    peak = max(rgb)
    if peak <= SETTLED_FLOOR:
        return tuple(rgb)
    ceiling = SETTLED_FLOOR + (peak - SETTLED_FLOOR) * (
        MAX_TEST_COMPONENT - SETTLED_FLOOR
    ) / (255 - SETTLED_FLOOR)
    return tuple(round(v * ceiling / peak) for v in rgb)


def diagnostic_frames(addresses):
    """Use the same logical zone coordinates as the actual Melt renderer."""
    endpoints = [addresses.resolve(name) for name in EXPANDED]
    if any(len(endpoint.keys) != 60 for endpoint in endpoints):
        raise ValueError("Expanded diagnostic requires two 60-pixel targets")
    colors = ((200, 0, 0), (0, 180, 180))
    for label, indices, hold in (
        ("Original pixels 01-30", range(30), 4),
        ("Extension pixels 31-60", range(30, 60), 4),
        ("Both complete 60-pixel channels", range(60), 4),
    ):
        patches = {}
        for endpoint, rgb in zip(endpoints, colors):
            for index in indices:
                group, offset = addresses.locations[endpoint.keys[index]]
                patches.setdefault(group, {})[offset] = rgb
        yield label, patches, hold
    for index in range(60):
        patches = {}
        for endpoint, rgb in zip(endpoints, colors):
            group, offset = addresses.locations[endpoint.keys[index]]
            patches.setdefault(group, {})[offset] = rgb
        yield f"Pixel {index+1:02d} on both channels", patches, .20


def run_diagnostics(instance, engine):
    print("\n=== LOGICAL ADDRESS COVERAGE TEST ===", flush=True)
    print("Aura 00 is red; motherboard aRGB is cyan.", flush=True)
    for label, patches, hold in diagnostic_frames(engine.ADDRESSES):
        print(label, flush=True)
        for group in ("ambient", "motherboard"):
            instance.render_group(group, (0, 0, 0), patches.get(group, {}))
        time.sleep(hold)
    for group in ("ambient", "motherboard"):
        instance.render_group(group, (0, 0, 0))
    print("Coverage test writes completed. Starting 8.5-second assimilation.", flush=True)


def write(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2)
        stream.write("\n")


def prepare(root, engine, helper):
    from src.effects import normalize_melt_config, color
    engine.ROOT = root
    original = root / "config/engine.original.json"
    cfg_path = root / "config/engine.json"
    # The staging copy is the only configuration that is edited.
    shutil.copy2(cfg_path, original)
    engine.configure(original)
    old = engine.load_sequence(BASE)
    scene = copy.deepcopy(old)
    profile = engine.read_json(engine.named_path("profiles", old["final_profile"]))
    baseline = helper.compile_effect(old["effects"][0], old["duration"])
    old_times = helper.verify_routed_core(baseline)
    if baseline.count != 216 or old["duration"] != 8.5:
        raise ValueError("Expected accepted 216-pixel, 8.5-second Collective Spectrum")
    if baseline.flash.color != color(helper.COLLECTIVE_SPECTRUM["flash"]):
        raise ValueError("Unexpected accepted flash palette")
    cfg = engine.read_json(original)
    changes = []
    for name in EXPANDED:
        address = engine.ADDRESSES.resolve(name)
        definition = cfg["devices"][address.device]
        mapping = definition["mapping"]
        controller, index = mapping["controller"], mapping["sdk_zone"]
        pixels = definition["pixels"]
        lengths = cfg["controllers"][controller]["zone_lengths"]
        if (not address.enabled or address.pixel is not None or
                definition["type"] != "argb" or len(address.keys) != 30 or
                lengths[index] != 30 or pixels["count"] != 30 or
                "leds" in mapping or "order" in pixels or pixels.get("reverse")):
            raise ValueError(f"Unexpected/nonstandard mapping for {name}; review manually")
        lengths[index] = pixels["count"] = 60
        changes.append((controller, index, 30, 60))
    # A private stage only: preserve selectors, zone definitions, aliases and schedule.
    cfg_path.write_text(json.dumps(cfg, indent=2) + "\n")
    engine.configure(cfg_path)
    melt = scene["effects"][0]
    # Use the accepted scene's palette/trail/seed, and compile a temporary
    # expanded parallel plan to get the actual per-device settling budgets.
    parallel = copy.deepcopy(normalize_melt_config(melt))
    parallel["propagation"] = "parallel"
    parallel.pop("completion_flash", None)
    for device in parallel["devices"]:
        for key in ("root", "spread", "spread_to", "handoff", "delay"):
            device.pop(key, None)
    expanded_plan = helper.compile_effect(parallel, 8)
    helper.tune_routed_core(melt, expanded_plan)
    scene["title"] = "Rapid Assimilation — Collective Spectrum Expanded"
    scene["final_profile"] = NAME
    write(engine.named_path("profiles", NAME), profile)
    write(engine.named_path("sequences", NAME), scene)
    new = engine.load_sequence(NAME)
    effect = helper.compile_effect(new["effects"][0], new["duration"])
    timings = helper.verify_routed_core(effect)
    if any(not math.isclose(a, b, abs_tol=1e-7)
           for name in timings for a, b in zip(timings[name], old_times[name])):
        raise ValueError("Core/peripheral timings changed")
    expected = {engine.ADDRESSES.locations[k]
                for name in helper.CORE_TIMELINE
                for k in engine.ADDRESSES.resolve(name).keys}
    if effect.count != 276 or len(expected) != 276 or set(effect.active_locations) != expected:
        raise ValueError("Expected 276 unique active Melt addresses")
    if (effect.duration != 8 or new["duration"] != 8.5 or
            not math.isclose(effect.flash.duration, .5) or
            effect.flash.color != baseline.flash.color or
            any(rgb != color(helper.COLLECTIVE_SPECTRUM["settled"]) for rgb in effect.trail_colors)):
        raise ValueError("Unexpected duration or palette")
    # Preserve all authored palette/profile/route fields except compiled timing.
    for a, b in zip(old["effects"][0]["devices"], new["effects"][0]["devices"]):
        if {k:v for k,v in a.items() if k not in ("speed","delay","handoff")} != {
                k:v for k,v in b.items() if k not in ("speed","delay","handoff")}:
            raise ValueError("Existing device choreography or palette changed")
    if new["tracks"] != old["tracks"] or new.get("targets") != old.get("targets"):
        raise ValueError("Original background/statement tracks changed")
    # Compose actual outgoing frames with the existing engine. Verify collision
    # monotonicity, synchronized flash, and terminal profile before hardware I/O.
    bars = {engine.ADDRESSES.locations[k]
            for name in ("motherboard01.rgb", "motherboard02.rgb")
            for k in engine.ADDRESSES.resolve(name).keys}
    overrides = engine.target_tracks(new.get("targets", {}), new["duration"])
    initial = {g:engine.keyframe_color(f,0) for g,f in new["tracks"].items()}
    settled_color = color(helper.COLLECTIVE_SPECTRUM["settled"])
    flash_color = effect.flash.color
    settled = set()
    fps = engine.CONFIG["fps"]
    def render(t):
        bg = {g:engine.keyframe_color(f,t) for g,f in new["tracks"].items()}
        result = engine.procedural_frames([effect],t,bg,{},initial=initial)
        patches = engine.address_patches(overrides,t)
        frames = {g:list(result.get(g,[c]*sum(engine.PIXEL_LAYOUTS[g])))
                  for g,c in bg.items()}
        for g, patch in patches.items():
            for i,c in patch.items():
                frames[g][i] = c
        return {(g,i):c for g,frame in frames.items() for i,c in enumerate(frame)}
    for tick in range(math.floor(8*fps)+1):
        t = tick/fps
        frame = render(t)
        if any(frame[k] != (0,0,0) for k in bars):
            raise ValueError("Statement bars illuminated early")
        if any(frame[k] != settled_color for k in settled):
            raise ValueError("Settled pixel reactivated")
        settled.update(k for k,arrival in zip(effect.locations,effect.arrivals)
                       if arrival <= t and frame[k] == settled_color)
    if set(settled) != expected:
        raise ValueError("Not all Melt pixels settled at eight seconds")
    for t in (8.1, 8.2):
        frame = render(t)
        if any(frame[k] != flash_color for k in expected | bars):
            raise ValueError("Statement flash not synchronized")
    final = render(8.5)
    if any(c != settled_color for c in final.values()):
        raise ValueError("Final frame is not uniformly settled")
    engine.validate()
    print("\n=== EXPANDED COMPILED TIMING ===")
    print(f"{'Device':24} {'Start':>7} {'Covered':>9} {'Settled':>9}")
    for name, times in timings.items():
        print(f"{name:24} {times[0]:7.3f} {times[1]:9.3f} {times[2]:9.3f}")
    print(f"Validated {effect.count} unique pixels; 8.0 + 0.5 seconds")
    if effect.frame_spacing_limited:
        print("Some arrivals are closer than one frame; exact duration takes priority.")
    return changes


def retime(root, engine, helper, seconds, include_rgb_fans=False, organic=False, chunked=False, immediate_flash=False):
    """Make a separate slower scene, preserving the pulse and energy palette."""
    import copy
    from src.effects import color
    if chunked and not organic:
        raise ValueError("Chunked staging requires organic routing")
    if seconds == 8 and not include_rgb_fans and not organic and not immediate_flash:
        return NAME
    if not math.isfinite(seconds) or seconds < 8:
        raise ValueError("Propagation duration must be at least eight seconds")
    if organic and seconds < 9:
        raise ValueError("Organic expansion needs at least 9 seconds of propagation")
    original = engine.read_json(engine.named_path("sequences", NAME))
    scene = copy.deepcopy(original)
    effect = scene["effects"][0]
    baseline = helper.compile_effect(effect, original["duration"])
    scale = seconds / 8
    def timestamp(t):
        return round(t * scale if t <= 8 else t + seconds - 8, 9)
    effect["duration"] = seconds
    scene["duration"] = seconds + .5
    for track in scene["tracks"].values():
        for frame in track:
            frame[0] = timestamp(frame[0])
    for target in scene.get("targets", {}).values():
        if "track" in target:
            for frame in target["track"]:
                frame[0] = timestamp(frame[0])
    fan_tracks = {}
    if include_rgb_fans:
        palette = helper.COLLECTIVE_SPECTRUM
        for n, fraction in (("motherboard01.rgb", .70), ("motherboard02.rgb", .74)):
            # These are conventional RGB outputs, not individually addressable.
            # Physical fan versus bar wiring is not inferred.
            target = scene["targets"][n]
            beginning = seconds * fraction
            early = [
                [0, "#000000"],
                [round(beginning, 9), "#000000"],
                [round(beginning + .10, 9), palette["leading"]],
                [round(beginning + .25, 9), palette["leading"]],
                [round(beginning + .40, 9), palette["intermediate"]],
                [round(beginning + .75, 9), palette["residual"]],
                [round(beginning + 1.20, 9), palette["settled"]],
                [seconds, palette["settled"]],
            ]
            if early[-2][0] >= seconds:
                raise ValueError("RGB fan trail must complete before the flash")
            target["track"] = early + [f for f in target["track"] if f[0] > seconds]
            fan_tracks[n] = early
    old_timeline = helper.CORE_TIMELINE
    helper.CORE_TIMELINE = {
        name: (start * scale, end * scale if end is not None else None)
        for name, (start, end) in old_timeline.items()
    }
    if organic:
        # Give the two expanded channels their own long travel windows, with
        # early pixel-based handoffs to keep the peripheral route overlapping.
        peripheral = {
            "aura00.argb": (2.7, 10.0),
            "aura01.argb": (3.35, 7.7),
            "aura02.argb": (4.1, 8.6),
            "aura03.argb": (4.9, 9.5),
            "aura04.argb": (5.6, 10.9),
            "motherboard.argb.01": (6.3, 11.9),
        }
        helper.CORE_TIMELINE.update({
            n: (start * seconds / 14, end * seconds / 14)
            for n,(start,end) in peripheral.items()
        })
        origins = {"aura00.argb": 12, "motherboard.argb.01": 43}
        by_id = {engine.ADDRESSES.resolve(n).device: origin for n,origin in origins.items()}
        for item in effect["devices"]:
            address = engine.ADDRESSES.resolve(item["address"])
            if address.device in by_id:
                item.pop("start_pixels", None)
                item["start_pixel"] = by_id[address.device]
                item["randomness"] = .95
                item["closed_loop"] = False
                if chunked:
                    item["chunk_size"] = 6
            elif len(address.keys) > 1:
                item["randomness"] = max(.65, item.get("randomness", effect.get("randomness", 0)))
    # Keep all prior deadlines except move the final visible arrival closer
    # to the flash. The flash still starts exactly at the propagation deadline.
    tuning_baseline = baseline
    if immediate_flash:
        last = engine.ADDRESSES.resolve("dimm04.argb")
        tuning_baseline = copy.copy(baseline)
        tuning_baseline.settle_times = list(baseline.settle_times)
        for key in last.keys:
            idx = baseline.locations.index(engine.ADDRESSES.locations[key])
            tuning_baseline.settle_times[idx] = .10
        item = next(d for d in effect["devices"]
                    if engine.ADDRESSES.resolve(d["address"]).device == last.device)
        item.pop("settle_duration", None)
        item["settle"] = .10
    try:
        helper.tune_routed_core(effect, tuning_baseline)
        compiled = helper.compile_effect(effect, scene["duration"])
        timings = helper.verify_routed_core(compiled)
    finally:
        helper.CORE_TIMELINE = old_timeline
    if (compiled.duration != seconds or compiled.count != 276 or
            set(compiled.active_locations) != set(baseline.active_locations) or
            compiled.flash != baseline.flash or compiled.trail_colors != baseline.trail_colors):
        raise ValueError("Retiming altered the Melt coverage, flash or palette")
    name = NAME + "-" + format(seconds, "g").replace(".", "p") + "s"
    if immediate_flash:
        gap = seconds - max(compiled.arrivals)
        if not math.isclose(gap, .10, abs_tol=1e-7):
            raise ValueError(f"Last arrival must precede flash by 0.10s, got {gap}")
        print(f"Last pixel at {seconds-gap:.3f}s; flash begins at {seconds:.3f}s")
        name += "-instant-flash"
    if organic:
        for n in EXPANDED:
            address = engine.ADDRESSES.resolve(n)
            times = sorted(compiled.arrivals[compiled.locations.index(engine.ADDRESSES.locations[k])]
                           for k in address.keys)
            intervals = [b-a for a,b in zip(times,times[1:])]
            if min(intervals) < 1/engine.CONFIG["fps"] - 1e-7 or max(intervals) < 1.2*min(intervals):
                raise ValueError(f"Organic spread on {n} is not visibly separated and irregular")
            print(f"{n}: {times[-1]-times[0]:.2f}s propagation, "
                  f"individual intervals {min(intervals):.3f}–{max(intervals):.3f}s")
        name += "-organic"
        if chunked:
            for n in EXPANDED:
                a = engine.ADDRESSES.resolve(n)
                pairs = [(compiled.arrivals[compiled.locations.index(engine.ADDRESSES.locations[k])],i)
                         for i,k in enumerate(a.keys)]
                order = [i for _,i in sorted(pairs)]
                chunks = [order[i:i+6] for i in range(0,60,6)]
                observed = [chunk[0]//6 for chunk in chunks]
                if (any(len({i//6 for i in chunk}) != 1 for chunk in chunks)
                        or len(set(observed)) != 10 or observed == sorted(observed)
                        or observed == sorted(observed, reverse=True)):
                    raise ValueError(f"Chunked propagation did not produce ten distinct local takeovers on {n}")
                print(f"{n} chunk order: {[i+1 for i in observed]}")
            name += "-chunked"
    if include_rgb_fans:
        name += "-rgb-fans"
    scene["title"] += f" — {seconds:g}s propagation"
    if include_rgb_fans:
        scene["title"] += " — RGB fan takeover"
    scene["final_profile"] = name
    bars = {engine.ADDRESSES.locations[k]
            for n in ("motherboard01.rgb", "motherboard02.rgb")
            for k in engine.ADDRESSES.resolve(n).keys}
    overrides = engine.target_tracks(scene.get("targets", {}), scene["duration"])
    initial = {g:engine.keyframe_color(f,0) for g,f in scene["tracks"].items()}
    expected = set(compiled.active_locations)
    settled_rgb = color(helper.COLLECTIVE_SPECTRUM["settled"])
    def frame(t):
        bg = {g:engine.keyframe_color(f,t) for g,f in scene["tracks"].items()}
        result = engine.procedural_frames([compiled],t,bg,{},initial=initial)
        patches = engine.address_patches(overrides,t)
        frames = {g:list(result.get(g,[c]*sum(engine.PIXEL_LAYOUTS[g])))
                  for g,c in bg.items()}
        for group, patch in patches.items():
            for i, rgb in patch.items():
                frames[group][i] = rgb
        return {(g,i):rgb for g,frame in frames.items() for i,rgb in enumerate(frame)}
    settled = set()
    fps = engine.CONFIG["fps"]
    for t in [tick/fps for tick in range(math.floor(seconds*fps)+1)] + [seconds]:
        rendered = frame(t)
        if not include_rgb_fans and any(rendered[k] != (0,0,0) for k in bars):
            raise ValueError("Statement bars illuminated before flash")
        if any(rendered[k] != settled_rgb for k in settled):
            raise ValueError("Settled pixel reactivated")
        settled.update(k for k,a in zip(compiled.locations,compiled.arrivals)
                       if a <= t and rendered[k] == settled_rgb)
    if settled != expected:
        raise ValueError("Incomplete Melt at the flash deadline")
    for n, track in fan_tracks.items():
        keys = {engine.ADDRESSES.locations[k] for k in engine.ADDRESSES.resolve(n).keys}
        for t, rgb in track:
            sampled = frame(t)
            if any(sampled[k] != color(rgb) for k in keys):
                raise ValueError(f"RGB fan takeover missed keyframe: {n} at {t}")
        if track[-2][0] >= min(timings[n][2] for n in timings
                               if n.startswith("dimm") or n == "wraith-ring.argb"):
            raise ValueError("RGB fan takeover must settle before CPU and memory")
    for t in (seconds+.1, seconds+.2):
        rendered = frame(t)
        if any(rendered[k] != compiled.flash.color for k in expected | bars):
            raise ValueError("Retimed flash not synchronized")
    if any(rgb != settled_rgb for rgb in frame(seconds+.5).values()):
        raise ValueError("Retimed final frame differs from settled palette")
    write(engine.named_path("sequences", name), scene)
    write(engine.named_path("profiles", name),
          engine.read_json(engine.named_path("profiles", NAME)))
    engine.validate()
    print(f"Validated retimed {compiled.count} pixels; {seconds:g} + 0.5 seconds")
    for device,times in timings.items():
        print(f"{device:24} {times[0]:7.3f} {times[1]:9.3f} {times[2]:9.3f}")
    return name


def flash_takeover(root, engine, helper, original_name):
    """Keep the compiled route; let the collective pulse finish two pixels."""
    from src.effects import color
    original = engine.read_json(engine.named_path("sequences", original_name))
    scene = copy.deepcopy(original)
    original_effect = helper.compile_effect(original["effects"][0], original["duration"])
    scene["effects"][0]["completion_flash"]["trigger_remaining"] = 2
    effect = helper.compile_effect(scene["effects"][0], scene["duration"])
    trigger = effect.flash_start
    finish = effect.end
    pending = {location for location, arrival in zip(effect.locations, effect.arrivals)
               if effect.start + arrival > trigger}
    if (len(pending) != 2 or effect.arrivals != original_effect.arrivals
            or effect.locations != original_effect.locations
            or not math.isclose(finish-trigger, .5, abs_tol=1e-7)
            or effect.flash.color != original_effect.flash.color):
        raise ValueError("Early flash changed routing, coverage or palette")
    if finish > scene["duration"]:
        raise ValueError("Early flash exceeds authored duration")
    # Non-Melt group tracks settle by the end of the flash. The Melt isolation
    # still preserves the original time-zero colors of pending pixels.
    settled = color(helper.COLLECTIVE_SPECTRUM["settled"])
    for group, track in scene["tracks"].items():
        prefix = [f for f in track if f[0] < trigger]
        at_trigger = engine.keyframe_color(track, trigger)
        scene["tracks"][group] = prefix + [[trigger, list(at_trigger)], [finish, list(settled)]]
    # The independently controlled RGB outputs pulse on the same clock, from
    # their actual color at the trigger, even if their prior decay is unfinished.
    bars = set()
    for name in ("motherboard01.rgb", "motherboard02.rgb"):
        addr = engine.ADDRESSES.resolve(name)
        bars.update(engine.ADDRESSES.locations[k] for k in addr.keys)
        target = scene["targets"][name]
        track = target["track"]
        decoded = [[t,color(rgb)] for t,rgb in track]
        at_trigger = engine.keyframe_color(decoded, trigger)
        prefix = [f for f in track if f[0] < trigger]
        target["track"] = prefix + [
            [trigger, list(at_trigger)],
            [trigger+effect.flash.rise, list(effect.flash.color)],
            [trigger+effect.flash.rise+effect.flash.hold, list(effect.flash.color)],
            [finish, list(settled)]]
    initial = {g:engine.keyframe_color(f,0) for g,f in scene["tracks"].items()}
    overrides = engine.target_tracks(scene["targets"], scene["duration"])
    expected = set(effect.active_locations)
    def frame(t):
        bg = {g:engine.keyframe_color(f,t) for g,f in scene["tracks"].items()}
        result = engine.procedural_frames([effect],t,bg,{},initial=initial)
        patches = engine.address_patches(overrides,t)
        frames = {g:list(result.get(g,[rgb]*sum(engine.PIXEL_LAYOUTS[g])))
                  for g,rgb in bg.items()}
        for group, patch in patches.items():
            for i, rgb in patch.items():
                frames[group][i] = rgb
        return {(g,i):rgb for g,frame in frames.items() for i,rgb in enumerate(frame)}
    for t in (0, trigger/2, math.nextafter(trigger,-math.inf)):
        if list(effect.render(t)) != list(original_effect.render(t)):
            raise ValueError("Early flash altered propagation before its trigger")
    first = frame(trigger)
    if any(first[k] != initial[k[0]] for k in pending):
        raise ValueError("Pending pixels were illuminated before the final pulse")
    mid = frame(trigger + effect.flash.rise / 2)
    if any(mid[k] == first[k] for k in pending):
        raise ValueError("Pending pixels did not join the pulse on its rise")
    peak = frame(trigger + effect.flash.rise + effect.flash.hold/2)
    if any(peak[k] != effect.flash.color for k in expected | bars):
        raise ValueError("Early flash failed to capture all Melt pixels and RGB outputs")
    if any(rgb != settled for t in (finish,scene["duration"]) for rgb in frame(t).values()):
        raise ValueError("Early flash did not settle the entire scene")
    name = original_name + "-flash-takeover"
    scene["title"] += " — final two pixels captured by flash"
    scene["final_profile"] = name
    write(engine.named_path("sequences", name), scene)
    write(engine.named_path("profiles", name),
          engine.read_json(engine.named_path("profiles", original_name)))
    engine.validate()
    print(f"Flash takeover: {trigger:.3f}s trigger, {finish:.3f}s settled; "
          f"two pending Melt pixels captured, {scene['duration']:.2f}s nominal scene")
    return name


def collective_dread(root, engine, helper, takeover_name):
    """Darken only the post-flash destination, leaving all Melt arrivals intact."""
    from src.effects import color
    original = engine.read_json(engine.named_path("sequences", takeover_name))
    scene = copy.deepcopy(original)
    baseline = helper.compile_effect(original["effects"][0], original["duration"])
    if not baseline.flash or baseline.flash.trigger_remaining != 2:
        raise ValueError("Collective Dread requires the two-pixel flash takeover")
    dark = color("#030400")
    scene["effects"][0]["completion_flash"]["final_color"] = "#030400"
    effect = helper.compile_effect(scene["effects"][0], scene["duration"])
    if (effect.arrivals != baseline.arrivals or effect.locations != baseline.locations
            or effect.trail_colors != baseline.trail_colors
            or effect.flash_start != baseline.flash_start or effect.end != baseline.end
            or effect.flash.color != baseline.flash.color or effect.count != 276):
        raise ValueError("Collective Dread changed the original propagation")
    for track in scene["tracks"].values():
        if not math.isclose(track[-1][0], effect.end, abs_tol=1e-7):
            raise ValueError("Unexpected group settlement time")
        track[-1][1] = list(dark)
    for target in scene["targets"].values():
        track = target["track"]
        if not math.isclose(track[-1][0], effect.end, abs_tol=1e-7):
            raise ValueError("Unexpected RGB settlement time")
        track[-1][1] = list(dark)
    initial = {g:engine.keyframe_color(f,0) for g,f in scene["tracks"].items()}
    overrides = engine.target_tracks(scene["targets"], scene["duration"])
    expected = set(effect.active_locations)
    bars = {engine.ADDRESSES.locations[k]
            for n in ("motherboard01.rgb","motherboard02.rgb")
            for k in engine.ADDRESSES.resolve(n).keys}
    def frame(t):
        bg = {g:engine.keyframe_color(f,t) for g,f in scene["tracks"].items()}
        result = engine.procedural_frames([effect],t,bg,{},initial=initial)
        patches = engine.address_patches(overrides,t)
        frames = {g:list(result.get(g,[rgb]*sum(engine.PIXEL_LAYOUTS[g])))
                  for g,rgb in bg.items()}
        for group, patch in patches.items():
            for i, rgb in patch.items():
                frames[group][i] = rgb
        return {(g,i):rgb for g,frame in frames.items() for i,rgb in enumerate(frame)}
    # Even already-settled Melt pixels retain their original green before the
    # flash. The darker color becomes the destination during the flash fall.
    fps = engine.CONFIG["fps"]
    for tick in range(math.ceil(effect.flash_start * fps)):
        t = tick / fps
        if list(effect.render(t)) != list(baseline.render(t)):
            raise ValueError("Collective Dread altered pre-flash Melt rendering")
    for t in (effect.flash_start, effect.flash_start+effect.flash.rise/2):
        if list(effect.render(t)) != list(baseline.render(t)):
            raise ValueError("Collective Dread altered the pulse rise")
    peak = frame(effect.flash_start+effect.flash.rise+effect.flash.hold/2)
    if any(peak[k] != baseline.flash.color for k in expected | bars):
        raise ValueError("Collective Dread flash peak changed")
    if any(rgb != dark for t in (effect.end,scene["duration"]) for rgb in frame(t).values()):
        raise ValueError("Collective Dread did not settle every LED to #030400")
    if test_color(dark) != dark:
        raise ValueError("Brightness limiter altered the final color")
    name = takeover_name + "-collective-dread"
    scene["title"] += " — Collective Dread"
    scene["final_profile"] = name
    write(engine.named_path("sequences", name), scene)
    write(engine.named_path("profiles", name), {g:list(dark) for g in scene["tracks"]})
    engine.validate()
    print("Collective Dread: unchanged flash and route; final color #030400")
    return name


def play(root, engine, changes, name=NAME, diagnostics=True):
    from openrgb import OpenRGBClient
    from openrgb.utils import RGBColor
    original = root / "config/engine.original.json"
    staged = root / "config/engine.json"
    engine.configure(original)
    service_active = subprocess.run(["systemctl","is-active","--quiet",SERVICE]).returncode == 0
    subprocess.run(["sudo","-v"], check=True)
    subprocess.run(["sudo","systemctl","stop",SERVICE], check=True)
    restoration_ok = False
    sdk = engine.CONFIG["sdk"].copy()
    selectors = copy.deepcopy(engine.CONTROLLERS)
    def connect():
        return OpenRGBClient(address=sdk["host"],port=sdk["port"],name="Meridian Expanded Staging")
    def select(client, alias):
        selector = selectors[alias]["selector"]
        matches = [d for d in client.devices if d.name == selector["name"]
                   and ("serial" not in selector or d.metadata.serial == selector["serial"])
                   and ("address" not in selector or d.metadata.location.endswith("address "+selector["address"]))]
        if len(matches) != 1:
            raise RuntimeError(f"Unexpected controller match for {alias}")
        return matches[0]
    def discover():
        client = connect()
        try:
            probe = engine.LightingEngine.__new__(engine.LightingEngine)
            probe.client = client
            probe.discover(report=False)
            if any(d.modes[d.active_mode].name.lower() != "direct"
                   for d in probe.controllers.values()):
                raise RuntimeError("All mapped controllers must already be in Direct mode")
        finally:
            client.disconnect()
    def resize(alias, index, expected, target, clear=False):
        client = connect()
        try:
            zone = select(client,alias).zones[index]
            actual = len(zone.leds)
            if actual not in expected:
                raise RuntimeError(f"{alias} zone {index}: unexpected size {actual}")
            if actual != target:
                if clear:
                    zone.set_colors([RGBColor(0,0,0)]*actual,fast=True)
                    time.sleep(1)
                zone.resize(target)
                time.sleep(1)
        finally:
            client.disconnect()
        time.sleep(1)
        client = connect()
        try:
            if len(select(client,alias).zones[index].leds) != target:
                raise RuntimeError(f"{alias} zone {index} failed resize to {target}")
        finally:
            client.disconnect()
    attempted = []
    try:
        with engine.exclusive_control():
            try:
                discover()  # validates original inventory before any writes
                for alias,index,old,new in changes:
                    attempted.append((alias,index,old,new))
                    resize(alias,index,{old},new)
                engine.configure(staged)
                discover()  # checks full expanded SDK mapping, including LED IDs
                # Preserve the exact authored palette and only scale outgoing RGB.
                original_solid, original_pixels = engine.LightTarget.solid, engine.LightTarget.pixels
                scale = test_color
                engine.LightTarget.solid = lambda self,rgb: original_solid(self,scale(rgb))
                engine.LightTarget.pixels = lambda self,rgbs: original_pixels(self,[scale(c) for c in rgbs])
                instance = None
                try:
                    # All mapped devices are already in Direct mode. Avoid
                    # unnecessary mode writes/readbacks during this staging test.
                    instance = engine.LightingEngine.__new__(engine.LightingEngine)
                    instance.client = None
                    instance.controllers, instance.devices, instance.targets = {}, {}, {}
                    instance.last, instance.current, instance.profile = {}, {}, None
                    instance.client = connect()
                    instance.discover()
                    if any(d.modes[d.active_mode].name.lower() != "direct"
                           for d in instance.controllers.values()):
                        raise RuntimeError("Controller mode changed after resize")
                    if diagnostics:
                        run_diagnostics(instance, engine)
                    instance.play(name)
                    print("Holding the original settled green (#040800) for 10 seconds.", flush=True)
                    time.sleep(10)
                finally:
                    if instance is not None:
                        instance.close()
                    engine.LightTarget.solid, engine.LightTarget.pixels = original_solid, original_pixels
            finally:
                engine.configure(original)
                errors = []
                for alias,index,old,new in reversed(attempted):
                    try:
                        resize(alias,index,{old,new},old,clear=True)
                    except Exception as exc:
                        errors.append(f"{alias}: {exc}")
                if errors:
                    raise RuntimeError("Restoration incomplete: "+"; ".join(errors))
                discover()
                restoration_ok = True
                print("Original SDK mappings verified; private runtime unchanged.")
    finally:
        if restoration_ok and service_active:
            subprocess.run(["sudo","systemctl","start",SERVICE],check=True)
            print("Production service restarted with original configuration.")
        elif not restoration_ok:
            print("RESTORATION NOT VERIFIED: service remains stopped. See rollback instructions.",file=sys.stderr)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime",type=Path,default=Path.home()/"Services/meridian-lighting")
    parser.add_argument("--play",action="store_true",help="After validation, temporarily stop service and play")
    parser.add_argument("--helper",type=Path,required=True,help="Pinned prepare_rapid_assimilation.py from GitHub")
    parser.add_argument("--propagation-seconds", type=float, default=8.0)
    parser.add_argument("--skip-diagnostics", action="store_true")
    parser.add_argument("--chunked", action="store_true")
    parser.add_argument("--collective-dread", action="store_true", help="Dark olive #030400 after the takeover flash")
    parser.add_argument("--flash-takeover", action="store_true", help="Start final flash at third-to-last pixel arrival")
    parser.add_argument("--immediate-flash", action="store_true", help="Finish final visible pixel 100ms before flash")
    parser.add_argument("--effects-file", type=Path, help="Verified experimental renderer for private stage only")
    parser.add_argument("--organic", action="store_true", help="Longer, irregular contiguous spread on expanded strips")
    parser.add_argument("--include-rgb-fans", action="store_true",
                        help="Bring both conventional motherboard RGB outputs into the takeover")
    args=parser.parse_args()
    runtime=args.runtime.resolve()
    if (runtime/"release-commit.txt").read_text().strip()!=RELEASE:
        raise ValueError("Production release differs from inspected GitHub release")
    os.umask(0o077)
    parent=Path.home()/"Development"
    parent.mkdir(exist_ok=True)
    root=Path(tempfile.mkdtemp(prefix="meridian-lighting-expanded-",dir=parent))
    print(f"Private staging folder: {root}",flush=True)
    for folder in ("src","config","profiles","sequences"):
        shutil.copytree(runtime/folder,root/folder)
    if args.chunked and args.effects_file is None:
        raise ValueError("Chunked staging requires the updated effects file")
    if args.effects_file is not None:
        shutil.copyfile(args.effects_file, root/"src/effects.py")
    # Use the inspected upstream helper in the isolated staging directory.
    helper_path=root/"examples/keystone/staging/prepare_rapid_assimilation.py"
    helper_path.parent.mkdir(parents=True)
    shutil.copyfile(args.helper,helper_path)
    sys.path.insert(0,str(root))
    from src import engine
    from examples.keystone.staging import prepare_rapid_assimilation as helper
    changes=prepare(root,engine,helper)
    name=retime(root,engine,helper,args.propagation_seconds,args.include_rgb_fans,args.organic,args.chunked,args.immediate_flash)
    if args.flash_takeover:
        if not (args.chunked and args.organic and args.include_rgb_fans and args.immediate_flash):
            raise ValueError("Flash takeover requires the latest chunked RGB-fan immediate-flash variant")
        name=flash_takeover(root,engine,helper,name)
    if args.collective_dread:
        if not args.flash_takeover:
            raise ValueError("Collective Dread requires --flash-takeover")
        name=collective_dread(root,engine,helper,name)
    if args.play:
        play(root,engine,changes,name,not args.skip_diagnostics)
    else:
        print("Offline preparation complete; no service or hardware changes.")
    print(f"Stage retained: {root}")


if __name__=="__main__":
    main()
