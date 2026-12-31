#!/usr/bin/env python3
"""Create a non-destructive isolated variant of Keystone's tuned staging scene."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from src import engine
from src.effects import ProceduralEffect, normalize_melt_config


def prepare(root, variant="continuous"):
    engine.ROOT = root
    engine.configure(root / "config/engine.json")
    source = "rapid-assimilation"
    if variant not in ("continuous", "flash", "routed"):
        raise ValueError("Unknown Rapid Assimilation variant")
    destination = f"rapid-assimilation-{variant}"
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
    if variant == "routed":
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
    path = engine.named_path("sequences", destination)
    content = json.dumps(scene, indent=2) + "\n"
    created = False
    if path.exists():
        if path.read_text() != content:
            raise FileExistsError(f"Refusing to overwrite {path}")
    else:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(content)
        created = True
    try:
        validated = engine.load_sequence(destination)
        compiled = ProceduralEffect(validated["effects"][0], validated["duration"],
                                    engine.PIXEL_LAYOUTS, engine.ADDRESSES,
                                    fps=engine.CONFIG["fps"])
        if set(compiled.active_locations) != expected:
            raise ValueError("Variant must assimilate every configured Melt target")
    except Exception:
        if created:
            path.unlink()
        raise
    print(f"Validated {destination}: {validated['duration']:.2f} seconds, {len(expected)} Melt pixels")
    print(f"Saved {path}; original sequence, configuration and profile unchanged.")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--variant", choices=("continuous", "flash", "routed"),
                        default="continuous")
    args = parser.parse_args()
    prepare(args.root.resolve(), args.variant)
