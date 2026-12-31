#!/usr/bin/env python3
"""Create a non-destructive isolated variant of Keystone's tuned staging scene."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from src import engine
from src.effects import ProceduralEffect, normalize_melt_config


def prepare(root):
    engine.ROOT = root
    engine.configure(root / "config/engine.json")
    source = "rapid-assimilation"
    destination = "rapid-assimilation-continuous"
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
    # Do not alter the local physical mapping, tuned origins, speeds, trails,
    # zone timings or final profile. Only change the compositing behavior.
    effects[0]["isolate"] = True
    scene["title"] = "Rapid Assimilation — Continuous Melt"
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
        engine.load_sequence(destination)
    except Exception:
        if created:
            path.unlink()
        raise
    print(f"Validated {destination}: 8 seconds, {len(expected)} Melt pixels")
    print(f"Saved {path}; original sequence, configuration and profile unchanged.")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    prepare(args.root.resolve())
