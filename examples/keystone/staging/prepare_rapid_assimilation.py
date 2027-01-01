#!/usr/bin/env python3
"""Create a non-destructive isolated variant of Keystone's tuned staging scene."""

import argparse
import copy
import math
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from src import engine
from src.effects import ProceduralEffect, normalize_melt_config, color


# Logical choreography: (first arrival, final settling deadline). The fan
# has a single pixel, so its deadline is its start plus its existing tail.
CORE_TIMELINE = {
    "wraith-ring.argb": (0.0, 7.8),
    "dimm01.argb": (0.8, 7.25),
    "dimm02.argb": (1.3, 7.45),
    "dimm03.argb": (1.8, 7.65),
    "dimm04.argb": (2.25, 8.0),
    "wraith-fan.argb": (1.45, None),
    "aura00.argb": (1.55, 4.2),
    "aura01.argb": (2.2, 4.8),
    "aura02.argb": (2.85, 5.4),
    "aura03.argb": (3.5, 6.0),
    "aura04.argb": (4.15, 6.45),
    "motherboard.argb.01": (4.8, 6.95),
}


def compile_effect(config, duration=8):
    return ProceduralEffect(config, duration, engine.PIXEL_LAYOUTS,
                            engine.ADDRESSES, fps=engine.CONFIG["fps"])


def device_timings(effect, name):
    """Compiled absolute first/last arrival and latest decay deadline."""
    address = engine.ADDRESSES.resolve(name)
    indices = [effect.locations.index(engine.ADDRESSES.locations[key])
               for key in address.keys]
    first = min(effect.arrivals[i] for i in indices)
    last = max(effect.arrivals[i] for i in indices)
    settled = max(effect.arrivals[i] + effect.settle_times[i] for i in indices)
    return tuple(t + effect.start for t in (first, last, settled))


def tune_routed_core(melt, original):
    """Use the actual renderer to choose early pixel handoffs, not guessed ranks."""
    items = {engine.ADDRESSES.resolve(item["address"]).device: (ordinal, item)
             for ordinal, item in enumerate(melt["devices"])}
    names = {engine.ADDRESSES.resolve(name).device: name for name in CORE_TIMELINE}
    trigger = {}
    for name, (start, deadline) in CORE_TIMELINE.items():
        address = engine.ADDRESSES.resolve(name)
        ordinal, item = items[address.device]
        count = len(address.keys)
        first_index = original.locations.index(engine.ADDRESSES.locations[address.keys[0]])
        settle = original.settle_times[first_index]
        item["delay"] = max(0.0, start - trigger.get(address.device, 0.0))
        if deadline is None:
            if count != 1:
                raise ValueError(f"Expected one pixel on {name}")
            continue
        travel = deadline - start - settle
        if count <= 1 or travel <= 0:
            raise ValueError(f"{name} cannot fit the routed-core timing with its existing pixel count and trail")
        item["speed"] = (count - 1) / travel
        if item["spread"] == "stop":
            continue

        # A single-device parallel compile with the same seed, trail and
        # travel budget yields the exact local arrival times of the routed
        # scheduler at the desired scale. Delay and route fields are excluded.
        local = copy.deepcopy(normalize_melt_config(melt))
        local.pop("completion_flash", None)
        local_item = {k: v for k, v in item.items()
                      if k not in ("root", "spread", "spread_to", "handoff", "delay")}
        local_item.setdefault("seed", local.get("seed", 0) + ordinal)
        local_item.pop("settle_duration", None)
        local_item["settle"] = settle
        local.update(propagation="parallel", devices=[local_item], duration=travel + settle)
        compiled = compile_effect(local, travel + settle)
        destinations = [engine.ADDRESSES.resolve(dst).device for dst in item["spread_to"]]
        earliest = min(CORE_TIMELINE[names[dst]][0] for dst in destinations)
        # Choose the latest early pixel that leaves at least 50 ms for the
        # branch. Never wait for the whole device to be covered.
        candidates = [(arrival, index) for index, arrival in enumerate(compiled.arrivals)
                      if arrival < travel and start + arrival <= earliest - 0.05]
        if not candidates:
            raise ValueError(f"No early pixel handoff fits {name}")
        arrival, index = max(candidates)
        item["handoff"] = {"when": "pixel", "pixel": index + 1}
        for dst in destinations:
            trigger[dst] = start + arrival


def verify_routed_core(effect):
    """Reject incompatible local timing rather than silently changing the palette."""
    timings = {name: device_timings(effect, name) for name in CORE_TIMELINE}
    for name, (start, deadline) in CORE_TIMELINE.items():
        first, last, settled = timings[name]
        if not math.isclose(first, start, abs_tol=1e-7) or (
                deadline is not None and not math.isclose(settled, deadline, abs_tol=1e-7)):
            raise ValueError(f"Compiled routed-core timing missed its deadline on {name}: {timings[name]}")
    core = [name for name in timings if name.startswith("dimm") or name == "wraith-ring.argb"]
    other = [name for name in timings if name not in core]
    for column in (1, 2):
        if min(timings[name][column] for name in core) <= max(timings[name][column] for name in other):
            raise ValueError("The CPU ring and every DIMM must finish after every peripheral")
    return timings


COLLECTIVE_SPECTRUM = {
    "flash": "#D2E65C",
    "leading": "#A4C832",
    "intermediate": "#698C20",
    "residual": "#30440C",
    "settled": "#040800",
    "ambient": "#142006",
}


def spectrum_trail(trail):
    """Recolor the original energy envelope, splitting its last decay if needed."""
    stages = copy.deepcopy(trail)
    if len(stages) == 3:
        # Preserve the total pixel/time budget, including existing holds.
        unit = "pixels" if "pixels" in stages[-1] else "seconds"
        split = 2 if unit == "pixels" else 0
        index = 2
        if unit == "pixels" and stages[index][unit] < split:
            index = 1
        width = stages[index][unit]
        if width <= 0 or (unit == "pixels" and width < split):
            raise ValueError("Collective Spectrum needs room for a secondary trail stage")
        first = width // 2 if unit == "pixels" else width / 2
        previous = stages[index]
        extra = dict(previous)
        extra[unit] = first
        if index == 2:
            extra.pop("hold", None)
        else:
            previous.pop("hold", None)
        previous[unit] = width - first
        stages.insert(index, extra)
    if len(stages) < 4:
        raise ValueError("Collective Spectrum requires at least three original trail stages")
    for i, stage in enumerate(stages):
        role = ("leading" if i == 0 else "intermediate" if i == 1 else
                "settled" if i == len(stages)-1 else "residual")
        stage["color"] = COLLECTIVE_SPECTRUM[role]
    return stages


def spectrum_melt(config):
    if "trail" in config:
        config["trail"] = spectrum_trail(config["trail"])
    for name in ("edge_color", "leading_color"):
        if name in config:
            config[name] = COLLECTIVE_SPECTRUM["leading"]
    for name in ("color", "trailing_color"):
        if name in config:
            config[name] = COLLECTIVE_SPECTRUM["settled"]


def spectrum_track_color(value):
    """Translate green zone/direct keyframes without altering pre-takeover blue."""
    r, g, b = color(value)
    if (r, g, b) == (0, 8, 0):
        role = "settled"
    elif g > max(r, b):
        role = ("leading" if g >= 180 else "intermediate" if g >= 80 else
                "residual" if g >= 35 else "ambient")
    else:
        return value
    replacement = COLLECTIVE_SPECTRUM[role]
    return list(color(replacement)) if isinstance(value, list) else replacement


def apply_collective_spectrum(scene):
    """Recolor the routed-core scene without changing any route or keyframe time."""
    melt = scene["effects"][0]
    if "trail" not in melt:
        raise ValueError("Collective Spectrum requires the tuned multi-stage Melt trail")
    spectrum_melt(melt)
    for item in melt["devices"]:
        spectrum_melt(item)
    melt["completion_flash"]["color"] = COLLECTIVE_SPECTRUM["flash"]
    for frames in scene["tracks"].values():
        for frame in frames[1:]:
            frame[1] = spectrum_track_color(frame[1])
        # A constant previously settled background must match the new profile.
        if len(frames) == 1 and color(frames[0][1]) == (0, 8, 0):
            frames[0][1] = list(color(COLLECTIVE_SPECTRUM["settled"]))
    for name, target in scene.get("targets", {}).items():
        if name in ("motherboard01.rgb", "motherboard02.rgb"):
            for frame in target["track"][2:4]:
                frame[1] = COLLECTIVE_SPECTRUM["flash"]
            target["track"][-1][1] = COLLECTIVE_SPECTRUM["settled"]
        elif "track" in target:
            for frame in target["track"][1:]:
                frame[1] = spectrum_track_color(frame[1])
            if len(target["track"]) == 1:
                target["track"][0][1] = spectrum_track_color(target["track"][0][1])
        elif "color" in target:
            target["color"] = spectrum_track_color(target["color"])
    scene["title"] = "Rapid Assimilation — Collective Spectrum"
    scene["final_profile"] = "rapid-assimilation-collective-spectrum"
    return {group: list(color(COLLECTIVE_SPECTRUM["settled"])) for group in sorted(engine.GROUPS)}


def save_new_files(files, created):
    """Preflight every destination; never overwrite a user's existing scene/profile."""
    payloads = [(path, json.dumps(data, indent=2) + "\n") for path, data in files]
    for path, content in payloads:
        if path.exists() and path.read_text() != content:
            raise FileExistsError(f"Refusing to overwrite {path}")
    for path, content in payloads:
        if not path.exists():
            with path.open("x", encoding="utf-8") as stream:
                created.append(path)
                stream.write(content)


def prepare(root, variant="continuous", statement_bars=False):
    engine.ROOT = root
    engine.configure(root / "config/engine.json")
    source = "rapid-assimilation"
    if variant not in ("continuous", "flash", "routed", "routed-core", "collective-spectrum"):
        raise ValueError("Unknown Rapid Assimilation variant")
    if statement_bars and variant == "continuous":
        raise ValueError("Statement bars require a completion flash")
    core_variant = variant in ("routed-core", "collective-spectrum")
    if core_variant:
        statement_bars = True
    destination = f"rapid-assimilation-{variant}" + ("-statement" if statement_bars and not core_variant else "")
    engine.load_sequence(source)
    scene = engine.read_json(engine.named_path("sequences", source))
    effects = scene.get("effects", [])
    if scene["duration"] != 8 or len(effects) != 1:
        raise ValueError("Expected the tuned eight-second single-Melt scene")
    config = normalize_melt_config(effects[0])
    if (config.get("type") != "melt" or config.get("start") != 0
            or config.get("duration") != 8 or config.get("hold") is not True):
        raise ValueError("Expected a persistent eight-second Melt starting at zero")
    expected_names = (
        "wraith-fan.argb", "wraith-ring.argb",
        *(f"dimm{i:02d}.argb" for i in range(1, 5)),
        *(f"aura{i:02d}.argb" for i in range(5)),
        "motherboard.argb.01",
    )
    expected = {engine.ADDRESSES.locations[key] for name in expected_names
                for key in engine.ADDRESSES.resolve(name).keys}
    effect = ProceduralEffect(config, 8, engine.PIXEL_LAYOUTS, engine.ADDRESSES,
                              fps=engine.CONFIG["fps"])
    if set(effect.locations) != expected:
        raise ValueError("Existing Rapid Assimilation Melt must cover all 12 mapped ARGB devices")
    if any(rgb != (0, 8, 0) for rgb in effect.trail_colors):
        raise ValueError("Expected the tuned settled color #000800 on every Melt target")
    final, patches = engine.load_profile_scene(scene["final_profile"])
    if any(patches.get(group, {}).get(index, rgb) != (0, 8, 0)
           for group, rgb in final.items()
           for index in range(sum(engine.PIXEL_LAYOUTS[group]))):
        raise ValueError("Expected the full final profile to settle to #000800")
    # Do not alter local mappings, origins, speeds, trails or base tracks.
    melt = effects[0]
    melt["isolate"] = True
    scene["title"] = "Rapid Assimilation — Continuous Melt"
    if variant != "continuous":
        melt["completion_flash"] = {
            "enabled": True, "color": "#58E82A", "rise": 0.1, "hold": 0.1,
            "fall": 0.3, "transition": "smooth", "repetitions": 1,
            "timing": "extend_duration",
        }
        scene["title"] = "Rapid Assimilation — Completion Flash"
    if variant == "routed" or core_variant:
        # A demonstration of a logical path, not a physical wiring claim.
        # Keep original device ordering (and implicit random seeds).
        melt["propagation"] = "routed"
        by_id = {engine.ADDRESSES.resolve(item["address"]).device: item
                 for item in melt["devices"]}
        def device(name):
            return by_id[engine.ADDRESSES.resolve(name).device]
        def link(source, *destinations):
            item = device(source)
            item.update(spread="next" if len(destinations) == 1 else "branch",
                        spread_to=[device(name)["address"] for name in destinations],
                        handoff={"when": "covered"})
        for item in melt["devices"]:
            item.update(root=False, spread="stop")
        device("wraith-ring.argb")["root"] = True
        link("wraith-ring.argb", "dimm01.argb")
        link("dimm01.argb", "dimm02.argb", "aura00.argb", "wraith-fan.argb")
        link("dimm02.argb", "dimm03.argb")
        link("dimm03.argb", "dimm04.argb")
        for i in range(4):
            link(f"aura{i:02d}.argb", f"aura{i+1:02d}.argb")
        link("aura04.argb", "motherboard.argb.01")
        scene["title"] = "Rapid Assimilation — Routed Melt and Completion Flash"
        if core_variant:
            tune_routed_core(melt, effect)
            scene["title"] = "Rapid Assimilation — Routed Core and Completion Flash"
    if statement_bars:
        # Reserve the complete half-second flash in the authored scene so
        # ordinary direct keyframes may extend past the Melt's eight seconds.
        flash = melt["completion_flash"]
        start = melt["start"] + melt["duration"]
        peak = round(start + flash["rise"], 9)
        fall = round(peak + flash["hold"], 9)
        end = round(fall + flash["fall"], 9)
        scene["duration"] = end
        targets = scene.setdefault("targets", {})
        for name in ("motherboard01.rgb", "motherboard02.rgb"):
            address = engine.ADDRESSES.resolve(name)
            if engine.ADDRESSES.definitions[address.device]["type"] != "rgb":
                raise ValueError(f"Expected a conventional RGB endpoint: {name}")
            # Remove an existing spelling of this same target, but leave all
            # other direct targets intact. No ARGB Melt endpoint is changed.
            for old in list(targets):
                if engine.ADDRESSES.resolve(old).identity == address.identity:
                    del targets[old]
            targets[name] = {
                "effect": "direct",
                "track": [[0, "#000000"], [start, "#000000"],
                          [peak, flash["color"]], [fall, flash["color"]],
                          [end, "#000800"]],
            }
        scene["title"] += " — Statement Bars"
    path = engine.named_path("sequences", destination)
    files = []
    if variant == "collective-spectrum":
        baseline = compile_effect(melt, scene["duration"])
        profile = apply_collective_spectrum(scene)
        files.append((engine.named_path("profiles", scene["final_profile"]), profile))
    files.append((path, scene))
    created = []
    try:
        save_new_files(files, created)
        validated = engine.load_sequence(destination)
        compiled = ProceduralEffect(validated["effects"][0], validated["duration"],
                                    engine.PIXEL_LAYOUTS, engine.ADDRESSES,
                                    fps=engine.CONFIG["fps"])
        if core_variant:
            timings = verify_routed_core(compiled)
            if variant == "collective-spectrum":
                if (compiled.locations != baseline.locations or compiled.arrivals != baseline.arrivals
                        or compiled.settle_times != baseline.settle_times
                        or compiled.trail_ranks != baseline.trail_ranks
                        or compiled.trail_colors != [color(COLLECTIVE_SPECTRUM["settled"])] * compiled.count):
                    raise ValueError("Collective Spectrum must retain routed-core timing and settle to its own color")
                if any(not a or not b or a.unit != b.unit or not math.isclose(a.total, b.total)
                       for a, b in zip(compiled.energy_trails, baseline.energy_trails)):
                    raise ValueError("Collective Spectrum must retain the routed-core trail budget")
            elif compiled.edge_colors != effect.edge_colors or compiled.trail_colors != effect.trail_colors:
                raise ValueError("Routed-core must retain the tuned palette")
        if set(compiled.active_locations) != expected:
            raise ValueError("Variant must assimilate every configured Melt target")
    except Exception:
        for new_path in reversed(created):
            new_path.unlink()
        raise
    print(f"Validated {destination}: {validated['duration']:.2f} seconds, {len(expected)} Melt pixels")
    if core_variant:
        print(f'{"Device":24} {"First":>7} {"Covered":>9} {"Settled":>9}')
        for name, times in timings.items():
            print(f"{name:24} {times[0]:7.3f} {times[1]:9.3f} {times[2]:9.3f}")
        if compiled.frame_spacing_limited:
            print("Some pixel arrivals are closer than one configured frame; duration takes priority.")
    print(f"Saved {path}; original sequence, configuration and profile unchanged.")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--variant", choices=("continuous", "flash", "routed", "routed-core", "collective-spectrum"),
                        default="continuous")
    parser.add_argument("--statement-bars", action="store_true",
                        help="Keep conventional motherboard RGB bars dark until the flash")
    args = parser.parse_args()
    prepare(args.root.resolve(), args.variant, args.statement_bars)
