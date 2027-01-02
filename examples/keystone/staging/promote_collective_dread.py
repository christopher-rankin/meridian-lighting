#!/usr/bin/env python3
"""Generate an isolated production candidate from Keystone's private accepted baseline."""
import argparse
import json
from pathlib import Path
import sys
import os

def promote(root, engine, helper, expanded):
    engine.ROOT = root
    changes = expanded.prepare(root, engine, helper)
    name = expanded.retime(root, engine, helper, 9.0, True, True, True, True)
    name = expanded.flash_takeover(root, engine, helper, name)
    name = expanded.collective_dread(root, engine, helper, name)
    scene = engine.read_json(engine.named_path("sequences", name))
    profile = engine.read_json(engine.named_path("profiles", name))
    scene["title"] = "Collective Dread"
    scene["final_profile"] = "collective-dread"
    expanded.write(engine.named_path("sequences","collective-dread"),scene)
    expanded.write(engine.named_path("profiles","collective-dread"),profile)
    cfg_path = root / "config/engine.json"
    cfg = engine.read_json(cfg_path)
    cfg["resize_on_start"] = {n:30 for n in expanded.EXPANDED}
    cfg["max_output_component"] = min(cfg.get("max_output_component",255),38)
    cfg_path.write_text(json.dumps(cfg,indent=2)+"\n")
    cfg_path.chmod(0o600)
    engine.configure(cfg_path)
    engine.validate()
    assert len(changes)==2
    assert all(len(engine.ADDRESSES.resolve(n).keys)==60 for n in expanded.EXPANDED)
    print("Production candidate prepared; no hardware changes made.")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("prepare","check","resize","restore"))
    parser.add_argument("root",type=Path)
    args=parser.parse_args()
    root=args.root.resolve()
    os.umask(0o077)
    sys.path.insert(0,str(root))
    from src import engine
    from examples.keystone.staging import prepare_rapid_assimilation as helper
    from examples.keystone.staging import stage_expanded_collective_spectrum as expanded
    engine.ROOT=root
    if args.action=="prepare":
        promote(root,engine,helper,expanded)
    else:
        engine.configure()
        from openrgb import OpenRGBClient
        from contextlib import nullcontext
        with (nullcontext() if args.action=="check" else engine.exclusive_control()):
            client=OpenRGBClient(engine.CONFIG["sdk"]["host"],engine.CONFIG["sdk"]["port"])
            try:
                engine.reconcile_managed_sizes(client, restore=args.action=="restore",check_only=args.action=="check")
            finally:
                client.disconnect()

if __name__=="__main__":
    main()
