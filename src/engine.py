#!/usr/bin/env python3

"""
Meridian Systems - Meridian Lighting Engine
Configuration-driven lighting orchestration.
"""

import fcntl
import json
import json5
import math
import os
import random
import re
import socket
import sys

from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from time import monotonic, sleep

from openrgb import OpenRGBClient
from openrgb.utils import ModeColors, RGBColor, ZoneType

if __package__:
    from .addressing import AddressBook
    from .effects import ProceduralEffect, normalize_melt_config
else:
    from addressing import AddressBook
    from effects import ProceduralEffect, normalize_melt_config


ROOT = Path(__file__).resolve().parents[1]
SOCKET_PATH = Path("/run/meridian-lighting/control.sock")
BOOT_MARKER = Path("/run/meridian-lighting/boot-initialized")
LOCK_PATH = Path.home() / ".cache/meridian-lighting.lock"

BLACK = (0, 0, 0)


def log(message):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] {message}", flush=True)


def read_json(path):
    return json5.loads(path.read_text(encoding="utf-8"), allow_duplicate_keys=False)


def named_path(directory, name):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
        raise ValueError(f"Invalid configuration name: {name}")

    return ROOT / directory / f"{name}.json"


CONFIG = {}
GROUPS = set()
CONTROLLERS = {}
ZONES = {}
PIXEL_LAYOUTS = {}
ADDRESSES = AddressBook({}, {})


def finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def valid_name(value):
    return isinstance(value, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]*", value) is not None


def validate_selector(selector, label):
    if not isinstance(selector, dict) or not isinstance(selector.get("name"), str) or not selector["name"]:
        raise ValueError(f"Invalid selector: {label}")
    if set(selector) - {"name", "serial", "address"}:
        raise ValueError(f"Unknown selector field: {label}")
    for field in ("serial", "address"):
        if field in selector and (not isinstance(selector[field], str) or not selector[field]):
            raise ValueError(f"Invalid selector {field}: {label}")


def legacy_mapping(config):
    """Translate v0.1.3 whole-controller groups without changing their behavior."""
    hardware = config.get("hardware")
    if not isinstance(hardware, dict) or not hardware:
        raise ValueError("At least one hardware group is required")
    for group, selectors in hardware.items():
        if not isinstance(group, str) or not group:
            raise ValueError("Invalid hardware group name")
        if not isinstance(selectors, list) or not selectors:
            raise ValueError(f"Missing selectors: {group}")
        for selector in selectors:
            validate_selector(selector, group)
    layouts = config.get("pixel_layouts", {})
    if not isinstance(layouts, dict):
        raise ValueError("Pixel layouts must be an object")
    for group, lengths in layouts.items():
        if group not in hardware or len(hardware[group]) != 1:
            raise ValueError(f"Pixel group requires one controller: {group}")
        if not isinstance(lengths, list) or not lengths or any(type(n) is not int or n <= 0 for n in lengths):
            raise ValueError(f"Invalid pixel zone lengths: {group}")
    controllers = {}
    zones = {}
    for group, selectors in hardware.items():
        members = []
        for index, selector in enumerate(selectors):
            alias = f"{group}:{index}"
            controllers[alias] = {"selector": selector}
            if group in layouts:
                controllers[alias]["zone_lengths"] = layouts[group]
            members.append({"controller": alias})
        zones[group] = {"effect": "direct", "members": members}
    return controllers, zones, layouts, AddressBook({}, {})


def mapping(config):
    """Validate a logical zone map and derive pixel layouts for sequence effects."""
    if "controllers" not in config and "zones" not in config:
        if "devices" in config:
            raise ValueError("Device addresses require controllers/zones configuration")
        return legacy_mapping(config)
    if "hardware" in config or "pixel_layouts" in config:
        raise ValueError("Use controllers/zones or legacy hardware/pixel_layouts, not both")

    controllers = config.get("controllers")
    zones = config.get("zones")
    if not isinstance(controllers, dict) or not controllers:
        raise ValueError("At least one controller is required")
    if not isinstance(zones, dict) or not zones:
        raise ValueError("At least one lighting zone is required")

    for alias, controller in controllers.items():
        if not isinstance(alias, str) or not alias.strip() or not isinstance(controller, dict):
            raise ValueError(f"Invalid controller: {alias}")
        if set(controller) - {"selector", "zone_lengths", "zone_names"}:
            raise ValueError(f"Unknown controller field: {alias}")
        validate_selector(controller.get("selector"), alias)
        if "zone_lengths" in controller:
            lengths = controller["zone_lengths"]
            if (not isinstance(lengths, list) or not lengths or
                    any(type(n) is not int or n < 0 for n in lengths) or not any(lengths)):
                raise ValueError(f"Invalid SDK zone lengths: {alias}")
        if "zone_names" in controller:
            names = controller["zone_names"]
            lengths = controller.get("zone_lengths")
            if (lengths is None or not isinstance(names, list) or len(names) != len(lengths)
                    or any(not isinstance(n, str) or not n for n in names)):
                raise ValueError(f"Invalid SDK zone names: {alias}")

    book = AddressBook(config.get("devices", {}), controllers)
    if book.definitions and "targets" in zones:
        raise ValueError("targets is reserved for address overrides")
    # Resolve named members to the existing exclusive physical mapping model.
    normalized = {}
    for name, zone in zones.items():
        if not isinstance(zone, dict):
            raise ValueError(f"Invalid lighting zone: {name}")
        members = zone.get("members")
        if isinstance(members, list):
            members = [
                book.resolve(member["address"]).member.copy()
                if isinstance(member, dict) and set(member) == {"address"} else member
                for member in members
            ]
        normalized[name] = {**zone, "members": members}
    zones = normalized

    # A whole controller conflicts with every member on that controller.
    # A whole SDK zone conflicts with any LED selection in that SDK zone.
    # Disjoint individual LED selections can share a physical zone.
    claims = {}
    layouts = {}
    for name, zone in zones.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(zone, dict):
            raise ValueError(f"Invalid lighting zone: {name}")
        if set(zone) - {"effect", "members"}:
            raise ValueError(f"Unknown lighting zone field: {name}")
        if zone.get("effect") != "direct":
            raise ValueError(f"Zone {name} requires effect 'direct' (supported baseline effect)")
        members = zone.get("members")
        if not isinstance(members, list) or not members:
            raise ValueError(f"Zone {name} requires at least one light/controller member")
        lengths = []
        pixel_mapped = True
        for index, member in enumerate(members):
            label = f"{name}/members[{index}]"
            if not isinstance(member, dict) or set(member) - {"controller", "zone", "leds"}:
                raise ValueError(f"Invalid member: {label}")
            alias = member.get("controller")
            if not isinstance(alias, str) or alias not in controllers:
                raise ValueError(f"Unknown controller: {label}")
            layout = controllers[alias].get("zone_lengths")
            sdk_zone = member.get("zone")
            if "zone" in member:
                if (type(sdk_zone) is not int or layout is None or
                        not 0 <= sdk_zone < len(layout) or layout[sdk_zone] == 0):
                    raise ValueError(f"Member requires a nonempty configured SDK zone: {label}")
            elif "leds" in member:
                raise ValueError(f"LED selection requires an SDK zone: {label}")
            selected = None
            if "leds" in member:
                leds = member["leds"]
                if (not isinstance(leds, list) or not leds or
                        any(type(i) is not int or not 0 <= i < layout[sdk_zone] for i in leds) or
                        len(set(leds)) != len(leds)):
                    raise ValueError(f"Invalid LED selection: {label}")
                selected = set(leds)

            for prior_zone, prior_leds, prior_name in claims.get(alias, []):
                if (sdk_zone is None or prior_zone is None or
                        (sdk_zone == prior_zone and
                         (selected is None or prior_leds is None or selected & prior_leds))):
                    raise ValueError(f"Overlapping lights: {label} conflicts with {prior_name}")
            claims.setdefault(alias, []).append((sdk_zone, selected, label))

            if layout is None:
                pixel_mapped = False
            elif sdk_zone is None:
                lengths.extend(n for n in layout if n)
            else:
                lengths.append(len(selected) if selected is not None else layout[sdk_zone])
        if pixel_mapped:
            layouts[name] = lengths

    unused = set(controllers) - set(claims)
    invalid_unused = unused - book.pending_controllers
    if invalid_unused:
        raise ValueError(f"Controllers without a configured zone/effect: {', '.join(sorted(invalid_unused))}")
    book.bind(zones, controllers, layouts)
    # Disabled-only spare controllers are not discovered or written.
    return {name: c for name, c in controllers.items() if name in claims}, zones, layouts, book


def validate_engine_config(config):
    """Validate settings before opening a socket or touching hardware."""
    if not isinstance(config, dict):
        raise ValueError("Engine configuration must be an object")
    if not isinstance(config.get("system"), str) or not config["system"]:
        raise ValueError("Missing system name")
    sdk = config.get("sdk", {})
    if not isinstance(sdk, dict) or not isinstance(sdk.get("host"), str) or not sdk["host"]:
        raise ValueError("Invalid SDK host")
    if type(sdk.get("port")) is not int or not 1 <= sdk["port"] <= 65535:
        raise ValueError("Invalid SDK port")
    fps = config.get("fps")
    if not finite_number(fps) or fps <= 0:
        raise ValueError("FPS must be finite and positive")
    mapped = mapping(config)
    cap = config.get("max_output_component", 255)
    if type(cap) is not int or not 8 <= cap <= 255:
        raise ValueError("max_output_component must be an integer 8–255")
    managed = config.get("resize_on_start", {})
    if not isinstance(managed, dict) or (managed and cap > 38):
        raise ValueError("Managed resize requires a capped output (38 or below)")
    resize_targets(config, mapped[0], mapped[3])
    schedule = config.get("schedule")
    if not isinstance(schedule, dict):
        raise ValueError("Missing schedule")
    for key in ("day_start", "night_start"):
        value = schedule.get(key)
        if not isinstance(value, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
            raise ValueError(f"Invalid schedule time: {key}")
    if schedule["day_start"] >= schedule["night_start"]:
        raise ValueError("day_start must precede night_start on the same day")
    for category in ("boot", "transitions"):
        actions = schedule.get(category)
        if not isinstance(actions, dict) or set(actions) != {"day", "night-watch"}:
            raise ValueError(f"{category} requires day and night-watch actions")
        for slot, action in actions.items():
            if not isinstance(action, dict) or ("sequence" in action) == ("profile" in action):
                raise ValueError(f"Invalid scheduled action: {category}/{slot}")
            if "sequence" in action:
                if set(action) != {"sequence"} or not valid_name(action["sequence"]):
                    raise ValueError(f"Invalid scheduled sequence: {category}/{slot}")
            else:
                fade = action.get("fade", 0)
                if set(action) - {"profile", "fade"} or not valid_name(action["profile"]) or not finite_number(fade) or fade < 0:
                    raise ValueError(f"Invalid scheduled profile: {category}/{slot}")

    return mapped


def resize_targets(config, controllers, book):
    """Resolve opt-in whole ARGB zones and their allowed original sizes."""
    result = {}
    for name, prior in config.get("resize_on_start", {}).items():
        a = book.resolve(name)
        definition = book.definitions[a.device]
        m = definition.get("mapping", {})
        if (not a.enabled or a.pixel is not None or definition["type"] != "argb"
                or "leds" in m or type(prior) is not int or prior <= 0):
            raise ValueError(f"Invalid managed resize endpoint: {name}")
        alias, index = m["controller"], m["sdk_zone"]
        target = controllers[alias]["zone_lengths"][index]
        if prior >= target or (alias,index) in result:
            raise ValueError(f"Invalid/duplicate resize size: {name}")
        result[alias,index] = (prior,target)
    return result


def reconcile_managed_sizes(client, restore=False, check_only=False):
    """Check every mapped controller before changing any opted-in zone."""
    managed = resize_targets(CONFIG, CONTROLLERS, ADDRESSES)
    if not managed:
        return
    selected, ids, plan = {}, set(), []
    for alias, definition in CONTROLLERS.items():
        selector = definition["selector"]
        matches = [d for d in client.devices if d.name == selector["name"]
                   and ("serial" not in selector or d.metadata.serial == selector["serial"])
                   and ("address" not in selector or d.metadata.location.endswith("address " + selector["address"]))]
        if len(matches) != 1 or matches[0].device_id in ids:
            raise RuntimeError(f"Unexpected hardware match: {alias}")
        device = matches[0]
        ids.add(device.device_id)
        selected[alias] = device
        expected = definition.get("zone_lengths")
        if expected is None:
            continue
        if len(device.zones) != len(expected) or sum(len(z.leds) for z in device.zones) != len(device.leds):
            raise RuntimeError(f"Unexpected SDK layout: {alias}")
        if "zone_names" in definition and [z.name for z in device.zones] != definition["zone_names"]:
            raise RuntimeError(f"Unexpected SDK zone names: {alias}")
        for index, wanted in enumerate(expected):
            zone = device.zones[index]
            actual = len(zone.leds)
            if (alias,index) not in managed:
                if actual != wanted:
                    raise RuntimeError(f"Unexpected unmanaged zone length: {alias}/{index}")
                continue
            prior, target = managed[alias,index]
            meta = device.data.zones[index]
            if (zone.type not in (ZoneType.LINEAR, ZoneType.LINEAR_LOOP)
                    or not meta.leds_min <= prior < target <= meta.leds_max
                    or actual not in (prior,target)):
                raise RuntimeError(f"SDK bounds/layout reject managed resize: {alias}/{index}")
            if device.modes[device.active_mode].name.lower() != "direct":
                raise RuntimeError(f"Managed resize requires Direct mode: {alias}/{index}")
            log(f"Managed zone {alias}/{index}: SDK {meta.leds_min}–{meta.leds_max}, current {actual}, desired {prior if restore else target}")
            wanted = prior if restore else target
            if actual != wanted:
                plan.append((device,index,actual,wanted))
    if check_only:
        return
    attempted = []
    try:
        for device,index,actual,wanted in plan:
            attempted.append((device,index,actual))
            device.zones[index].set_color(RGBColor(0,0,0),fast=True)
            sleep(.2)
            device.zones[index].resize(wanted)
            device.update()
            if len(device.zones[index].leds) != wanted:
                raise RuntimeError("SDK resize read-back mismatch")
            device.zones[index].set_color(RGBColor(0,0,0),fast=True)
    except BaseException:
        for device,index,prior in reversed(attempted):
            try:
                device.update()
                device.zones[index].set_color(RGBColor(0,0,0),fast=True)
                device.zones[index].resize(prior)
                device.update()
                if len(device.zones[index].leds) != prior:
                    raise RuntimeError("Resize rollback read-back mismatch")
            except Exception as exc:
                log(f"Managed resize rollback failed: {exc}")
        raise


def output_color(rgb):
    """Same hue-preserving ceiling as Keystone's accepted staging renderer."""
    cap = CONFIG.get("max_output_component",255)
    peak = max(rgb)
    if cap == 255 or peak <= 8:
        return tuple(rgb)
    ceiling = 8 + (peak-8)*(cap-8)/(255-8)
    return tuple(round(v*ceiling/peak) for v in rgb)


def configure(path=None):
    global CONFIG, GROUPS, CONTROLLERS, ZONES, PIXEL_LAYOUTS, ADDRESSES
    path = path or ROOT / "config/engine.json"
    if not path.is_file():
        raise ValueError("Missing config/engine.json; copy config/engine.example.json and customize it first")
    config = read_json(path)
    controllers, zones, layouts, book = validate_engine_config(config)
    CONFIG = config
    CONTROLLERS, ZONES, PIXEL_LAYOUTS, ADDRESSES = controllers, zones, layouts, book
    GROUPS = set(zones)


def valid_color(color):
    return (
        isinstance(color, list)
        and len(color) == 3
        and all(
            type(value) is int and 0 <= value <= 255
            for value in color
        )
    )


def target_color(value):
    if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return tuple(int(value[i:i+2], 16) for i in (1, 3, 5))
    if valid_color(value):
        return tuple(value)
    raise ValueError(f"Invalid target color: {value}")


def target_tracks(targets, duration=None):
    """Validate address overrides, normalize to tracks and reject alias duplicates."""
    if not isinstance(targets, dict):
        raise ValueError("targets must be an object")
    result = []
    seen = set()
    for name, target in targets.items():
        address = ADDRESSES.resolve(name)
        if address.identity in seen:
            raise ValueError(f"Duplicate target via primary name or alias: {name}")
        seen.add(address.identity)
        if not isinstance(target, dict) or target.get("effect") != "direct":
            raise ValueError(f"Target {name} requires effect 'direct'")
        if set(target) == {"effect", "color"}:
            frames = [[0, target_color(target["color"])]]
        elif duration is not None and set(target) == {"effect", "track"}:
            track = target["track"]
            if not isinstance(track, list) or not track:
                raise ValueError(f"Invalid target track: {name}")
            frames = []
            previous = -1
            for frame in track:
                if not isinstance(frame, list) or len(frame) != 2:
                    raise ValueError(f"Invalid target keyframe: {name}")
                t, color = frame
                if not finite_number(t) or not previous < t <= duration or (not frames and t != 0):
                    raise ValueError(f"Invalid target keyframe time: {name}")
                frames.append([t, target_color(color)])
                previous = t
        else:
            raise ValueError(f"Invalid direct target definition: {name}")
        result.append((address, frames))
    return result


def address_patches(tracks, elapsed):
    return ADDRESSES.patches((address, keyframe_color(frames, elapsed)) for address, frames in tracks)


def load_profile_scene(name):
    profile = read_json(named_path("profiles", name))
    if not isinstance(profile, dict):
        raise ValueError(f"Invalid profile: {name}")
    colors = dict(profile)
    overrides = colors.pop("targets", {}) if "targets" not in GROUPS else {}
    if set(colors) != GROUPS:
        raise ValueError(f"Invalid profile groups: {name}")
    for group, color in colors.items():
        if not valid_color(color):
            raise ValueError(f"Invalid color: {name}/{group}")
    return {group: tuple(color) for group, color in colors.items()}, address_patches(target_tracks(overrides), 0)


def load_profile(name):
    """Retain the historical base-color API; validate overrides as well."""
    return load_profile_scene(name)[0]


def load_sequence(name):
    sequence = read_json(named_path("sequences", name))

    if not isinstance(sequence, dict):
        raise ValueError("Sequence must be an object")
    if not isinstance(sequence.get("title"), str) or not sequence["title"].strip():
        raise ValueError("Sequence title must be non-empty")
    duration = sequence.get("duration")

    if not finite_number(duration) or duration <= 0:
        raise ValueError("Sequence duration must be positive")

    if not isinstance(sequence.get("tracks"), dict) or set(sequence["tracks"]) != GROUPS:
        raise ValueError(f"Invalid sequence groups: {name}")

    final_profile, final_patches = load_profile_scene(sequence["final_profile"])

    for group, frames in sequence["tracks"].items():
        if not isinstance(frames, list) or not frames or any(not isinstance(f, list) or len(f) != 2 for f in frames) or frames[0][0] != 0:
            raise ValueError(
                f"Track must begin at zero: {group}"
            )

        previous = -1

        for timestamp, color in frames:
            if not finite_number(timestamp) or not previous < timestamp <= duration:
                raise ValueError(
                    f"Invalid keyframe time: {group}"
                )

            if not valid_color(color):
                raise ValueError(
                    f"Invalid keyframe color: {group}"
                )

            previous = timestamp

    overrides = target_tracks(sequence.get("targets", {}), duration)
    end_patches = address_patches(overrides, duration)
    effect_groups = set()
    procedural = []

    effects = sequence.get("effects", [])
    if not isinstance(effects, list):
        raise ValueError("Effects must be a list")
    normalized_effects = [normalize_melt_config(effect) for effect in effects]
    if "effects" in sequence:
        sequence["effects"] = normalized_effects
    for effect in normalized_effects:
        if not isinstance(effect, dict):
            raise ValueError("Invalid effect")
        if effect.get("type") != "sparkle":
            procedural.append(ProceduralEffect(effect, duration, PIXEL_LAYOUTS, ADDRESSES, fps=CONFIG["fps"]))
            continue
        if not isinstance(effect.get("group"), str):
            raise ValueError("Invalid sparkle group")
        group = effect["group"]

        if group not in PIXEL_LAYOUTS:
            raise ValueError(
                f"Missing pixel layout: {group}"
            )

        if group in effect_groups:
            raise ValueError(
                f"Multiple effects on group: {group}"
            )

        effect_groups.add(group)

        if not valid_color(effect["color"]):
            raise ValueError("Invalid sparkle color")

        if not all(finite_number(effect.get(field)) for field in
                   ("intensity", "start", "duration", "duration_min", "duration_max",
                    "interval_min", "interval_max")):
            raise ValueError("Effect timing and intensity must be finite numbers")
        if not 0 <= effect["intensity"] <= 1:
            raise ValueError("Invalid sparkle intensity")

        if effect["start"] < 0 or effect["duration"] <= 0:
            raise ValueError("Invalid effect timing")

        if effect["start"] + effect["duration"] > duration:
            raise ValueError("Effect exceeds sequence duration")

        if not (
            0 < effect["duration_min"] <= effect["duration_max"]
        ):
            raise ValueError("Invalid sparkle duration range")

        if not (
            0 < effect["interval_min"] <= effect["interval_max"]
        ):
            raise ValueError("Invalid sparkle interval range")

        if type(effect.get("max_per_zone")) is not int or effect["max_per_zone"] < 1:
            raise ValueError("Invalid sparkle limit")

    validate_melt_isolation(procedural, effect_groups, end_patches)
    # An explicitly extended flash may continue beyond the authored sequence.
    # All original keyframes still use their declared timing and hold afterward.
    duration = max([duration] + [effect.end for effect in procedural])
    sequence["duration"] = duration

    # A holding Melt may intentionally supply the final color rather than the
    # base keyframe. Compare the actual composed terminal frame to the profile.
    # Without a holding effect, retain the historical strict keyframe contract.
    backgrounds = {group: keyframe_color(frames, duration)
                   for group, frames in sequence["tracks"].items()}
    initial = {group: keyframe_color(frames, 0)
               for group, frames in sequence["tracks"].items()}
    terminal = procedural_frames(procedural, duration, backgrounds, {}, initial=initial)
    for group, background in backgrounds.items():
        if group not in terminal and background != final_profile[group]:
            raise ValueError(f"Final keyframe/profile mismatch: {group}")
        actual = terminal.get(group)
        actual_patches = end_patches.get(group, {})
        expected = final_patches.get(group, {})
        indices = range(len(actual)) if actual is not None else set(expected) | set(actual_patches)
        for index in indices:
            existing = actual[index] if actual is not None else background
            if expected.get(index, final_profile[group]) != actual_patches.get(index, existing):
                raise ValueError(f"Final address target/profile mismatch: {group} LED {index + 1}")

    return sequence


def validate_melt_isolation(effects, sparkle_groups, patches):
    """Reserve isolated physical slots for a single Melt for this sequence.

    Direct overrides and other effects continue to have their documented
    precedence for ordinary Melt. Reject conflicting configurations rather
    than silently hiding a track or reigniting an isolated pixel.
    """
    for effect in effects:
        if not effect.isolate:
            continue
        reserved = set(effect.active_locations)
        if any(group in sparkle_groups or index in patches.get(group, {})
               for group, index in reserved):
            raise ValueError("Isolated Melt overlaps a sparkle or direct target")
        if any(other is not effect and reserved.intersection(other.active_locations)
               for other in effects):
            raise ValueError("Isolated Melt overlaps another procedural effect")


def procedural_frames(effects, elapsed, backgrounds, frames, *, initial=None):
    """Compose overlays; isolated Melt uses the sequence's time-zero base."""
    for effect in effects:
        if effect.isolate and (effect.hold or elapsed < effect.end):
            if initial is None:
                raise ValueError("Isolated Melt requires initial zone colors")
            # Also reserve pixels before the effect's start, including delayed
            # devices. No zone flash can pre-illuminate a future Melt target.
            for group, index in effect.active_locations:
                if group not in frames:
                    frames[group] = [backgrounds[group]] * sum(PIXEL_LAYOUTS[group])
                frames[group][index] = initial[group]
        for group, index, rgb, opacity in effect.render(elapsed):
            if group not in frames:
                frames[group] = [backgrounds[group]] * sum(PIXEL_LAYOUTS[group])
            frames[group][index] = blend(frames[group][index], rgb, opacity)
    return frames


def blend(start, end, progress):
    progress = max(0.0, min(1.0, progress))

    return tuple(
        round(a + (b - a) * progress)
        for a, b in zip(start, end)
    )


def interpolate(start, end, progress):
    progress = max(0.0, min(1.0, progress))
    eased = (1 - math.cos(math.pi * progress)) / 2

    return blend(start, end, eased)


def keyframe_color(frames, elapsed):
    if elapsed <= frames[0][0]:
        return tuple(frames[0][1])

    for index in range(1, len(frames)):
        previous_time, previous_color = frames[index - 1]
        next_time, next_color = frames[index]

        if elapsed <= next_time:
            progress = (
                (elapsed - previous_time)
                / (next_time - previous_time)
            )

            return interpolate(
                previous_color,
                next_color,
                progress
            )

    return tuple(frames[-1][1])


def run_clock(duration, callback):
    fps = CONFIG["fps"]
    started = monotonic()

    while True:
        elapsed = min(
            monotonic() - started,
            duration
        )

        callback(elapsed)

        if elapsed >= duration:
            break

        next_frame = int(elapsed * fps) + 1
        deadline = started + next_frame / fps

        sleep(max(0, deadline - monotonic()))


class SparkleEffect:

    def __init__(self, config, zone_lengths):
        self.config = config
        self.rng = random.Random()
        self.zones = []

        offset = 0

        for length in zone_lengths:
            self.zones.append({
                "offset": offset,
                "length": length,
                "sparkles": [],
                "next_sparkle": self.rng.uniform(0, 0.1),
            })

            offset += length

        self.led_count = offset

    def active(self, elapsed):
        local = elapsed - self.config["start"]

        return 0 < local < self.config["duration"]

    def render(self, elapsed, background):
        config = self.config

        local = elapsed - config["start"]
        duration = config["duration"]

        colors = [background] * self.led_count

        if not self.active(elapsed):
            return colors

        envelope = math.sin(math.pi * local / duration)

        for zone in self.zones:

            zone["sparkles"] = [
                event for event in zone["sparkles"]
                if local < event["start"] + event["duration"]
            ]

            if local >= zone["next_sparkle"]:

                zone["next_sparkle"] = (
                    local + self.rng.uniform(
                        config["interval_min"],
                        config["interval_max"]
                    )
                )

                if (
                    len(zone["sparkles"])
                    < config["max_per_zone"]
                    and self.rng.random() < envelope
                ):
                    occupied = {
                        event["led"]
                        for event in zone["sparkles"]
                    }

                    available = [
                        index
                        for index in range(zone["length"])
                        if index not in occupied
                    ]

                    if available:
                        zone["sparkles"].append({
                            "led": self.rng.choice(available),
                            "start": local,
                            "duration": self.rng.uniform(
                                config["duration_min"],
                                config["duration_max"]
                            ),
                            "strength": self.rng.uniform(
                                0.65, 1.0
                            ),
                        })

            for event in zone["sparkles"]:

                progress = (
                    (local - event["start"])
                    / event["duration"]
                )

                progress = max(0.0, min(1.0, progress))

                pulse = math.sin(math.pi * progress) ** 2

                intensity = (
                    pulse
                    * config["intensity"]
                    * event["strength"]
                    * envelope
                )

                index = zone["offset"] + event["led"]

                colors[index] = blend(
                    background,
                    config["color"],
                    intensity
                )

        return colors


class LightTarget:
    """A whole controller, an SDK zone, or an explicit list of SDK LEDs."""

    def __init__(self, endpoint, leds=None):
        self.endpoint = endpoint
        self.leds = leds
        self.count = len(endpoint.leds) if leds is None else len(leds)

    def solid(self, color):
        rgb = RGBColor(*output_color(color))
        if self.leds is None:
            self.endpoint.set_color(rgb, fast=True)
        else:
            for led in self.leds:
                led.set_color(rgb, fast=True)

    def pixels(self, colors):
        if len(colors) != self.count:
            raise ValueError("Pixel frame does not match mapped LED count")
        if self.leds is None:
            self.endpoint.set_colors([RGBColor(*output_color(color)) for color in colors], fast=True)
        else:
            for led, color in zip(self.leds, colors):
                led.set_color(RGBColor(*output_color(color)), fast=True)


class LightingEngine:

    def __init__(self):
        self.client = None
        self.controllers = {}
        self.devices = {}
        self.targets = {}
        self.last = {}
        self.current = {}
        self.profile = None

        try:
            self.connect()
            reconcile_managed_sizes(self.client)
            self.discover(report=False)

            for device in self.controllers.values():
                device.set_mode("Direct")

            # Setting the mode refreshes SDK controller metadata. Rebind targets
            # and fail if their advertised LED layout has changed.
            self.discover()

        except BaseException:
            self.close()
            raise

    def connect(self):

        for attempt in range(1, 21):
            try:
                self.client = OpenRGBClient(
                    address=CONFIG["sdk"]["host"],
                    port=CONFIG["sdk"]["port"],
                    name="Meridian Lighting Engine"
                )

                log("Connected to OpenRGB SDK")
                return

            except Exception as exc:
                log(
                    f"SDK connection attempt "
                    f"{attempt}/20: {exc}"
                )

                sleep(2)

        raise RuntimeError("Unable to connect to OpenRGB")

    def discover(self, report=True):
        """Resolve and validate every configured target against SDK metadata."""
        controllers = {}
        selected_ids = set()
        for alias, definition in CONTROLLERS.items():
            selector = definition["selector"]
            matches = [
                device for device in self.client.devices
                if device.name == selector["name"]
                and ("serial" not in selector or device.metadata.serial == selector["serial"])
                and ("address" not in selector or device.metadata.location.endswith(
                    "address " + selector["address"]))
            ]
            if len(matches) != 1:
                raise RuntimeError(f"Unexpected hardware match: {selector}")
            device = matches[0]
            if device.device_id in selected_ids:
                raise RuntimeError(f"Duplicate controller: {selector}")
            selected_ids.add(device.device_id)
            expected = definition.get("zone_lengths")
            if expected is not None:
                actual = [len(zone.leds) for zone in device.zones]
                if actual != expected or sum(actual) != len(device.leds):
                    raise RuntimeError(
                        f"Unexpected pixel layout: {alias}; expected {expected}, found {actual}"
                    )
            if "zone_names" in definition and [zone.name for zone in device.zones] != definition["zone_names"]:
                raise RuntimeError(f"Unexpected SDK zone names: {alias}")
            if expected is not None and any(
                address.member["controller"] == alias for address in ADDRESSES.active
            ):
                # Whole-controller pixel frames assume SDK zone concatenation.
                # Compare actual IDs to catch changed or overlapping SDK ordering.
                flat = [led.id for zone in device.zones for led in zone.leds]
                if flat != [led.id for led in device.leds] or len(set(flat)) != len(flat):
                    raise RuntimeError(f"Unexpected SDK LED order: {alias}")
            if not device.leds:
                raise RuntimeError(f"Controller has no available LEDs: {alias}")
            direct = next((mode for mode in device.modes if mode.name.lower() == "direct"), None)
            if direct is None or direct.color_mode not in (ModeColors.PER_LED, ModeColors.MODE_SPECIFIC):
                raise RuntimeError(f"Controller has no usable Direct mode: {alias}")
            needs_pixels = any(
                member["controller"] == alias and ("zone" in member or group in PIXEL_LAYOUTS)
                for group, zone in ZONES.items() for member in zone["members"]
            )
            if needs_pixels and direct.color_mode != ModeColors.PER_LED:
                raise RuntimeError(f"Controller requires per-LED Direct mode: {alias}")
            controllers[alias] = device

        targets = {}
        devices = {}
        claimed_leds = set()
        for group, zone in ZONES.items():
            targets[group] = []
            devices[group] = []
            for member in zone["members"]:
                device = controllers[member["controller"]]
                endpoint = device if "zone" not in member else device.zones[member["zone"]]
                leds = [endpoint.leds[i] for i in member["leds"]] if "leds" in member else None
                target = LightTarget(endpoint, leds)
                if target.count < 1:
                    raise RuntimeError(f"Zone {group} has an empty light target")
                # SDK zone LED IDs are controller-relative. Guard against SDK
                # layouts that unexpectedly expose the same LED in two zones.
                if "zone" in member:
                    for led in leds if leds is not None else endpoint.leds:
                        identity = (device.device_id, led.id)
                        if identity in claimed_leds:
                            raise RuntimeError(f"Overlapping SDK LED in zone: {group}")
                        claimed_leds.add(identity)
                targets[group].append(target)
                if device not in devices[group]:
                    devices[group].append(device)
            if report:
                log(f"Lighting zone {group}: {len(devices[group])} controller(s), "
                    f"{sum(target.count for target in targets[group])} LEDs, effect {zone['effect']}")

        self.controllers = controllers
        self.devices = devices
        self.targets = targets

    def solid(self, group, color):
        color = tuple(color)
        signature = ("solid", color)
        if self.last.get(group) != signature:
            for target in self.targets[group]:
                target.solid(color)
            self.last[group] = signature
        self.current[group] = color

    def pixels(self, group, colors, background):
        colors = tuple(colors)
        signature = ("pixels", colors)
        if self.last.get(group) != signature:
            targets = self.targets[group]
            if len(colors) != sum(target.count for target in targets):
                raise ValueError(f"Pixel frame does not match zone: {group}")
            offset = 0
            for target in targets:
                target.pixels(colors[offset:offset + target.count])
                offset += target.count
            self.last[group] = signature
        self.current[group] = tuple(background)

    def render_group(self, group, background, patch=None, pixels=None):
        """Compose a frame before sending any SDK writes; overrides win over effects."""
        if pixels is None and not patch:
            self.solid(group, background)
            return
        frame = list(pixels) if pixels is not None else [background] * sum(PIXEL_LAYOUTS[group])
        for index, color in (patch or {}).items():
            frame[index] = color
        self.pixels(group, frame, background)

    def apply_profile(self, name, duration=0):
        target, patches = load_profile_scene(name)
        initial = {group: self.current.get(group, color) for group, color in target.items()}
        previous = dict(self.last)

        if duration > 0:
            def frame(elapsed):
                progress = elapsed / duration
                for group, color in target.items():
                    background = interpolate(initial[group], color, progress)
                    patch = patches.get(group)
                    prior = previous.get(group)
                    if patch or (prior and prior[0] == "pixels"):
                        count = sum(PIXEL_LAYOUTS[group])
                        end = [color] * count
                        for index, value in (patch or {}).items():
                            end[index] = value
                        start = (prior[1] if prior and prior[0] == "pixels"
                                 else [initial[group]] * count if prior else end)
                        self.pixels(group, [interpolate(a, b, progress) for a, b in zip(start, end)], background)
                    else:
                        self.solid(group, background)
            run_clock(duration, frame)

        for group, color in target.items():
            self.render_group(group, color, patches.get(group))

        self.profile = name
        log(f"Profile established: {name}")

    def play(self, name):
        sequence = load_sequence(name)
        overrides = target_tracks(sequence.get("targets", {}), sequence["duration"])

        effects = {
            effect["group"]: SparkleEffect(
                effect,
                PIXEL_LAYOUTS[effect["group"]]
            )
            for effect in sequence.get("effects", [])
            if effect["type"] == "sparkle"
        }
        procedural = [
            ProceduralEffect(effect, sequence["duration"], PIXEL_LAYOUTS, ADDRESSES, fps=CONFIG["fps"])
            for effect in sequence.get("effects", []) if effect["type"] != "sparkle"
        ]

        log(
            f"Playing {sequence['title']} "
            f"({sequence['duration']:.2f}s)"
        )

        for effect in procedural:
            if effect.kind == "melt" and effect.frame_spacing_limited:
                log("Melt has more pixel arrivals than available frame intervals; "
                    "maintaining sequence duration may reveal multiple pixels per frame")

        self.profile = None
        initial = {group: keyframe_color(frames, 0)
                   for group, frames in sequence["tracks"].items()}

        def frame(elapsed):
            patches = address_patches(overrides, elapsed)
            backgrounds = {group: keyframe_color(frames, elapsed)
                           for group, frames in sequence["tracks"].items()}
            pixels = {group: effect.render(elapsed, backgrounds[group])
                      for group, effect in effects.items() if effect.active(elapsed)}
            procedural_frames(procedural, elapsed, backgrounds, pixels, initial=initial)
            for group, background in backgrounds.items():
                self.render_group(group, background, patches.get(group), pixels.get(group))

        try:
            run_clock(
                float(sequence["duration"]),
                frame
            )

        except BaseException:
            try:
                self.apply_profile(
                    sequence["final_profile"]
                )
            except Exception as exc:
                log(f"Unable to restore final profile: {exc}")

            raise

        self.apply_profile(sequence["final_profile"])

        log(f"Sequence complete: {sequence['title']}")

    def close(self):
        if self.client is not None:
            self.client.disconnect()
            self.client = None


@contextmanager
def exclusive_control():

    LOCK_PATH.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with LOCK_PATH.open("a") as lock:

        try:
            fcntl.flock(
                lock,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )
        except BlockingIOError:
            raise RuntimeError(
                "Another Meridian Lighting Engine "
                "process is already running"
            )

        yield


def scheduled_profile():
    now = datetime.now().strftime("%H:%M")

    schedule = CONFIG["schedule"]

    if schedule["day_start"] <= now < schedule["night_start"]:
        return "day"

    return "night-watch"


def execute_action(engine, action):

    if "sequence" in action:
        engine.play(action["sequence"])

    elif "profile" in action:
        engine.apply_profile(
            action["profile"],
            float(action.get("fade", 0))
        )

    else:
        raise ValueError("Invalid scheduled action")


def read_request(connection):
    with connection.makefile("rb") as incoming:
        line = incoming.readline(4097)
    if len(line) > 4096 or not line.endswith(b"\n"):
        raise ValueError("Invalid command framing")
    request = json.loads(line)
    if not isinstance(request, dict) or not isinstance(request.get("command"), str):
        raise ValueError("Invalid command request")
    if request["command"] in ("play", "profile") and not valid_name(request.get("name")):
        raise ValueError("Invalid configuration name")
    return request


def send_reply(connection, reply):

    try:
        connection.sendall(
            (json.dumps(reply) + "\n").encode()
        )
    except OSError:
        pass


def serve(engine):

    slot = scheduled_profile()

    if BOOT_MARKER.exists():

        log("Service restart; restoring current profile")

        engine.apply_profile(slot)

    else:

        log(f"Initial startup: {slot}")

        execute_action(
            engine,
            CONFIG["schedule"]["boot"][slot]
        )

        BOOT_MARKER.touch()

    SOCKET_PATH.unlink(missing_ok=True)

    with socket.socket(
        socket.AF_UNIX,
        socket.SOCK_STREAM
    ) as server:

        server.bind(str(SOCKET_PATH))

        os.chmod(SOCKET_PATH, 0o600)

        server.listen(4)
        server.settimeout(1.0)

        log("Lighting command interface ready")

        try:
            while True:

                desired = scheduled_profile()

                if desired != slot:

                    log(
                        f"Scheduled transition: "
                        f"{slot} -> {desired}"
                    )

                    if engine.profile != desired:

                        execute_action(
                            engine,
                            CONFIG["schedule"][
                                "transitions"
                            ][desired]
                        )

                    slot = desired

                try:
                    connection, _ = server.accept()
                except socket.timeout:
                    continue

                with connection:

                    connection.settimeout(5.0)

                    try:
                        request = read_request(connection)

                        command = request["command"]

                        if command == "status":

                            reply = {
                                "status": "online",
                                "system": CONFIG["system"],
                                "profile": engine.profile,
                                "scheduled_profile": slot,
                                "controllers": len(engine.controllers),
                                "zones": len(engine.targets),
                            }

                        elif command == "play":

                            engine.play(request["name"])

                            reply = {
                                "status": "complete",
                                "profile": engine.profile,
                            }

                        elif command == "profile":

                            engine.apply_profile(
                                request["name"],
                                2.5
                            )

                            reply = {
                                "status": "complete",
                                "profile": engine.profile,
                            }

                        else:
                            raise ValueError(
                                f"Unknown command: {command}"
                            )

                    except (
                        ValueError,
                        KeyError,
                        FileNotFoundError,
                        TypeError,
                        socket.timeout,
                        ConnectionError
                    ) as exc:

                        reply = {"error": str(exc)}

                    except Exception as exc:

                        send_reply(
                            connection,
                            {"error": str(exc)}
                        )

                        raise

                    send_reply(connection, reply)

        finally:
            SOCKET_PATH.unlink(missing_ok=True)


def remote_command(command, name=None):

    request = {"command": command}

    if name is not None:
        request["name"] = name

    with socket.socket(
        socket.AF_UNIX,
        socket.SOCK_STREAM
    ) as client:

        client.settimeout(120)

        client.connect(str(SOCKET_PATH))

        client.sendall(
            (json.dumps(request) + "\n").encode()
        )

        with client.makefile("r") as incoming:
            reply = json.loads(incoming.readline())

        print(json.dumps(reply, indent=2))

        return 1 if "error" in reply else 0


def validate():

    print(f"[PASS] Zone mapping: {len(ZONES)} zones, {len(CONTROLLERS)} controllers")
    print(f"[PASS] Device addressing: {len(ADDRESSES.active)} active, {len(ADDRESSES.definitions) - len(ADDRESSES.active)} disabled")

    for path in sorted(
        (ROOT / "profiles").glob("*.json")
    ):
        load_profile(path.stem)

        print(f"[PASS] Profile: {path.stem}")

    for path in sorted(
        (ROOT / "sequences").glob("*.json")
    ):
        sequence = load_sequence(path.stem)

        print(
            f"[PASS] Sequence: {path.stem} "
            f"({sequence['duration']:.2f}s)"
        )

    for category in ("boot", "transitions"):
        for slot, action in CONFIG["schedule"][category].items():

            if "sequence" in action:
                sequence = load_sequence(action["sequence"])
                if sequence["final_profile"] != slot:
                    raise ValueError(f"Scheduled sequence must finish in {slot}")

            elif "profile" in action:
                load_profile(action["profile"])
                if action["profile"] != slot:
                    raise ValueError(f"Scheduled profile must be {slot}")

            else:
                raise ValueError(
                    f"Invalid schedule action: {category}"
                )

    print("[PASS] Schedule configuration validated")



def print_help():

    print("""
========================================================
 MERIDIAN SYSTEMS
 MERIDIAN LIGHTING ENGINE - v0.1.3
========================================================

 Configuration-driven lighting orchestration

USAGE

  meridian-lighting [command] [argument]

COMMANDS

  status             Display engine status
  list               List available sequences
  play ls            List available sequences (also play --list)
  addresses          List configured device and pixel addresses (offline)
  play <sequence>    Execute a lighting sequence
  profile <name>     Apply a lighting profile
  validate           Validate configuration files
  test <sequence>    Run a standalone hardware test
  serve              Start the lighting engine
  --help, -h, help   Display this help information

AVAILABLE PROFILES
""")

    for path in sorted((ROOT / "profiles").glob("*.json")):
        print(f"  {path.stem}")

    print("\nAVAILABLE SEQUENCES\n")

    for path in sorted((ROOT / "sequences").glob("*.json")):
        sequence = load_sequence(path.stem)

        print(
            f"  {path.stem:20} "
            f"{sequence['duration']:5.1f}s  "
            f"{sequence['title']}"
        )

    print("""
EXAMPLES

  meridian-lighting status
  meridian-lighting play ls
  meridian-lighting play blue-horizon
  meridian-lighting play dark-horizon
  meridian-lighting profile day
  meridian-lighting profile night-watch
  meridian-lighting profile blackout

NOTES

  Sequence and profile changes do not require a restart.
  Hardware and schedule changes require a service restart.
  Standalone tests require the production engine to stop.

SERVICE MANAGEMENT

  sudo systemctl status meridian-lighting.service
  sudo systemctl restart meridian-lighting.service
  sudo journalctl -u meridian-lighting.service -f

========================================================
""")


def main():

    args = sys.argv[1:]
    configure()

    if not args or args[0] in ("--help", "-h", "help"):
        import io
        import shutil
        import subprocess

        from contextlib import redirect_stdout

        buffer = io.StringIO()

        with redirect_stdout(buffer):
            print_help()

        output = buffer.getvalue()
        pager = shutil.which("less")

        if sys.stdout.isatty() and pager:
            subprocess.run(
                [pager, "-F", "-R", "-X"],
                input=output,
                text=True,
                check=False
            )
        else:
            print(output, end="")

        return 0

    command = args[0]

    if command == "validate":
        validate()
        return 0

    if command == "addresses":
        for name, address in sorted(ADDRESSES.addresses.items()):
            state = "active" if address.enabled else "disabled"
            print(f"{name:45} {state:8} {address.device}")
        return 0

    if command == "list" or args in (["play", "ls"], ["play", "--list"]):

        for path in sorted(
            (ROOT / "sequences").glob("*.json")
        ):

            sequence = load_sequence(path.stem)

            print(
                f"{path.stem:20} "
                f"{sequence['duration']:5.1f}s  "
                f"{sequence['title']}"
            )

        return 0

    if command in ("test", "serve"):

        if command == "test" and len(args) != 2:
            raise ValueError("Specify a sequence name")

        if command == "test":
            load_sequence(args[1])
        else:
            validate()

        with exclusive_control():

            engine = LightingEngine()

            try:

                if command == "test":
                    engine.play(args[1])

                else:
                    serve(engine)

            finally:
                engine.close()

        return 0

    if command == "status":
        return remote_command("status")

    if command in ("play", "profile"):

        if len(args) != 2:
            raise ValueError("Specify a configuration name")

        return remote_command(command, args[1])

    raise ValueError(f"Unknown command: {command}")


if __name__ == "__main__":

    try:
        sys.exit(main())

    except KeyboardInterrupt:
        log("Interrupted")
        sys.exit(130)

    except Exception as exc:
        log(f"[ERROR] {exc}")
        sys.exit(1)
