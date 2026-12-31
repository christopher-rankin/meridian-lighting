"""Hardware-independent procedural lighting effects for a shared sequence clock.

Effects emit ordered (group, index, RGB, opacity) samples. They never write to
the SDK, mutate the address map, or depend on previously rendered frames.
"""
from bisect import bisect_right
from dataclasses import dataclass
import heapq
import math
import random
import re


KINDS = frozenset({
    "center-out", "ends-in", "chase", "orbit", "breathing", "gradient",
    "wave", "scanner", "propagation", "pulse", "melt",
})
COMMON = {"type", "group", "targets", "start", "duration", "color", "intensity"}
OPTIONS = {
    "center-out": {"softness"},
    "ends-in": {"softness"},
    "propagation": {"softness", "reverse"},
    "chase": {"width", "cycles", "reverse"},
    "orbit": {"width", "cycles", "reverse"},
    "scanner": {"width", "cycles", "reverse"},
    "breathing": {"cycles", "minimum"},
    "gradient": {"end_color", "reverse"},
    "wave": {"cycles", "wavelength", "minimum", "reverse", "end_color"},
    "pulse": {"cycles", "duty_cycle"},
    "melt": {"start_pixel", "edge_color", "settle", "randomness", "variation",
             "seed", "hold", "closed", "entry_pixels", "propagation", "devices", "trail", "isolate"},
}


def number(value, label, minimum=None, maximum=None, positive=False):
    try:
        finite = type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        finite = False
    if (not finite or (positive and value <= 0)
            or (minimum is not None and value < minimum)
            or (maximum is not None and value > maximum)):
        raise ValueError(f"Invalid {label}: {value}")
    return float(value)


def color(value):
    if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return tuple(int(value[i:i+2], 16) for i in (1, 3, 5))
    if isinstance(value, list) and len(value) == 3 and all(
        type(v) is int and 0 <= v <= 255 for v in value
    ):
        return tuple(value)
    raise ValueError(f"Invalid effect color: {value}")


def clamp(x):
    return max(0.0, min(1.0, x))


def smooth(x):
    return (1 - math.cos(math.pi * clamp(x))) / 2


def mix(a, b, amount):
    return tuple(round(x + (y-x) * clamp(amount)) for x, y in zip(a, b))


@dataclass(frozen=True)
class EnergyTrail:
    """A per-pixel, ordered color program in seconds or device arrival units."""
    unit: str
    stages: tuple

    @property
    def first(self):
        return self.stages[0][0]

    @property
    def last(self):
        return self.stages[-1][0]

    @property
    def total(self):
        return sum(width + hold for _, width, hold, _ in self.stages)

    def with_colors(self, first, last):
        if len(self.stages) == 1 and first != last:
            raise ValueError("A one-stage Melt trail cannot have different endpoint colors")
        stages = list(self.stages)
        stages[0] = (first, *stages[0][1:])
        stages[-1] = (last, *stages[-1][1:])
        return EnergyTrail(self.unit, tuple(stages))

    def sample(self, progress, edge):
        # Variation is applied only to the initial state; subsequent stages
        # always converge to their exact configured color.
        previous = edge
        for i, (target, width, hold, curve) in enumerate(self.stages):
            if i == 0:
                target = edge if len(self.stages) > 1 else self.last
                if progress < width + hold:
                    return target
            else:
                if progress < width:
                    t = clamp(progress / width)
                    if curve == "smooth":
                        t = smooth(t)
                    elif curve == "exponential":
                        t = -math.expm1(-5*t) / -math.expm1(-5)
                    elif curve == "immediate":
                        t = 1
                    return mix(previous, target, t)
                if progress < width + hold:
                    return target
            progress -= width + hold
            previous = target
        return self.last


def parse_trail(raw):
    if not isinstance(raw, list) or not raw:
        raise ValueError("Melt trail must be a nonempty list of stages")
    stages, unit = [], None
    for i, stage in enumerate(raw):
        if not isinstance(stage, dict) or set(stage) - {"color", "pixels", "seconds", "hold", "transition"}:
            raise ValueError("Invalid Melt trail stage fields")
        units = set(stage) & {"pixels", "seconds"}
        if len(units) != 1:
            raise ValueError("Each Melt trail stage requires exactly one of pixels or seconds")
        stage_unit = units.pop()
        if unit is not None and stage_unit != unit:
            raise ValueError("Melt trail cannot mix pixels and seconds")
        unit = stage_unit
        width = number(stage[unit], "Melt trail stage width", positive=True)
        hold = number(stage.get("hold", 0), "Melt trail stage hold", 0)
        if unit == "pixels" and (type(stage[unit]) is not int or type(stage.get("hold", 0)) is not int):
            raise ValueError("Melt trail pixel widths and holds must be integers")
        curve = stage.get("transition", "immediate" if i == 0 else "smooth")
        if curve not in ("linear", "smooth", "exponential", "immediate"):
            raise ValueError("Invalid Melt trail transition")
        if i == 0 and curve != "immediate":
            raise ValueError("The initial Melt trail stage is a hold, not a transition")
        stages.append((color(stage.get("color")), width, hold, curve))
    trail = EnergyTrail(unit, tuple(stages))
    if not math.isfinite(trail.total):
        raise ValueError("Melt trail total exceeds supported numeric range")
    return trail


def trail_endpoints(trail, config):
    for key, expected in (("edge_color", trail.first), ("color", trail.last)):
        if key in config and color(config[key]) != expected:
            raise ValueError(f"Melt {key} must match the explicit trail endpoint")


def trail_settle(trail, settle):
    return max(settle, trail.total) if trail and trail.unit == "seconds" else settle


@dataclass(frozen=True)
class ArrivalClock:
    """Continuous per-device arrival rank, with a virtual tail after coverage."""
    times: tuple
    tail_width: float
    settle: float

    def progress(self, local):
        rank = bisect_right(self.times, local) - 1
        if rank < 0:
            return 0
        if rank == len(self.times)-1:
            return rank + self.tail_width * clamp((local-self.times[-1])/self.settle)
        interval = self.times[rank+1] - self.times[rank]
        return rank + (local-self.times[rank])/interval


def resolve_targets(config, layouts, book):
    """Return ordered frame locations, and the corresponding whole device objects."""
    if ("group" in config) == ("targets" in config):
        raise ValueError("Effect requires exactly one of group or targets")
    if "group" in config:
        group = config["group"]
        if not isinstance(group, str) or group not in layouts:
            raise ValueError(f"Missing pixel layout: {group}")
        return [(group, i) for i in range(sum(layouts[group]))], []
    targets = config["targets"]
    if not isinstance(targets, list) or not targets:
        raise ValueError("Effect targets must be a nonempty ordered list")
    locations, devices = [], []
    for name in targets:
        address = book.resolve(name)
        devices.append(address)
        locations.extend(book.locations[key] for key in address.keys)
    if not locations or len(set(locations)) != len(locations):
        raise ValueError("Effect targets contain overlapping or duplicate lights")
    return locations, devices


def distances(count, entry, closed, rng, randomness):
    """Travel times along adjacent logical pixels, optionally including the seam."""
    graph = [[] for _ in range(count)]
    edges = [(i, i+1) for i in range(count-1)]
    if closed and count > 2:
        edges.append((count-1, 0))
    for a, b in edges:
        # A positive lower bound guarantees monotonic travel away from the front.
        weight = 1 + randomness * rng.uniform(-0.8, 0.8)
        graph[a].append((b, weight))
        graph[b].append((a, weight))
    best = [math.inf] * count
    entries = [entry] if isinstance(entry, int) else entry
    for origin in entries:
        best[origin] = 0
    queue = [(0, origin) for origin in entries]
    heapq.heapify(queue)
    while queue:
        distance, node = heapq.heappop(queue)
        if distance != best[node]:
            continue
        for neighbor, weight in graph[node]:
            candidate = distance + weight
            if candidate < best[neighbor]:
                best[neighbor] = candidate
                heapq.heappush(queue, (candidate, neighbor))
    return best


def stagger_arrivals(arrivals, spread, fps, randomness, priority=None):
    """Serialize the growing front without changing its total travel time.

    Sorting graph distances preserves causality: an adjacent predecessor always
    arrives first, and each device is completed before the next one starts.
    Reserve a frame interval (with slight scheduling headroom) between newly
    reached pixels when possible. If the sequence is too short, distribute
    arrivals evenly instead of bunching them into avoidable multi-pixel jumps.
    """
    if len(arrivals) == 1:
        return [0.0]
    order = sorted(range(len(arrivals)), key=lambda index: (arrivals[index], priority[index] if priority else index))
    steps = len(order) - 1
    average = spread / steps
    minimum = min(average, max(1.05 / fps, average * 0.25))
    slack = max(0.0, spread - minimum * steps)
    span = arrivals[order[-1]]
    result = [0.0] * len(order)
    for rank, index in enumerate(order):
        # With randomness disabled, use exactly uniform arrival spacing.
        # Otherwise retain graph timing differences in the remaining budget.
        fraction = arrivals[index] / span if randomness and span else rank / steps
        result[index] = rank * minimum + fraction * slack
    result[order[-1]] = spread
    return result


def normalize_melt_config(config):
    """Accept the original fields and the descriptive names from the new design."""
    if not isinstance(config, dict):
        return config
    if config.get("type") != "melt" and config.get("effect") != "melt":
        return config
    result = dict(config)
    for alias, canonical in (("effect", "type"), ("leading_color", "edge_color"),
                             ("trailing_color", "color"), ("settle_duration", "settle"),
                             ("persist", "hold")):
        if alias in result:
            if canonical in result:
                raise ValueError(f"Specify only one of {alias} or {canonical}")
            result[canonical] = result.pop(alias)
    if "devices" in result:
        result.setdefault("start", 0)
    return result


def device_settings(raw):
    if not isinstance(raw, dict):
        raise ValueError("Melt devices must be objects")
    result = dict(raw)
    for alias, canonical in (("leading_color", "edge_color"), ("trailing_color", "color"),
                             ("settle_duration", "settle")):
        if alias in result:
            if canonical in result:
                raise ValueError(f"Specify only one of {alias} or {canonical}")
            result[canonical] = result.pop(alias)
    unknown = set(result) - {"address", "start_pixel", "start_pixels", "closed_loop",
                             "delay", "speed", "randomness", "variation", "seed",
                             "color", "edge_color", "settle", "intensity", "trail"}
    if unknown:
        raise ValueError(f"Unknown Melt device fields: {', '.join(sorted(unknown))}")
    return result


class ProceduralEffect:
    def __init__(self, config, duration, layouts, book, *, fps=30):
        config = normalize_melt_config(config)
        if not isinstance(config, dict) or not isinstance(config.get("type"), str):
            raise ValueError("Invalid procedural effect")
        self.kind = config["type"]
        if self.kind not in KINDS:
            raise ValueError(f"Unknown effect: {self.kind}")
        unknown = set(config) - COMMON - OPTIONS[self.kind]
        if unknown:
            raise ValueError(f"Unknown {self.kind} effect fields: {', '.join(sorted(unknown))}")
        self.start = number(config.get("start"), "effect start", 0)
        self.duration = number(config.get("duration"), "effect duration", positive=True)
        if self.start + self.duration > duration:
            raise ValueError("Effect exceeds sequence duration")
        self.default_trail = parse_trail(config["trail"]) if self.kind == "melt" and "trail" in config else None
        if self.default_trail:
            trail_endpoints(self.default_trail, config)
        self.color = self.default_trail.last if self.default_trail else color(config.get("color"))
        self.intensity = number(config.get("intensity", 1), "effect intensity", 0, 1)
        structured = self.kind == "melt" and "devices" in config
        if structured:
            if set(config) & {"targets", "group", "start_pixel", "closed", "entry_pixels"}:
                raise ValueError("Melt devices cannot be combined with legacy targets or origins")
            raw = config["devices"]
            if not isinstance(raw, list) or not raw:
                raise ValueError("Melt devices must be a nonempty ordered list")
            settings = [device_settings(item) for item in raw]
            self.locations, devices = resolve_targets(
                {"targets": [item.get("address") for item in settings]}, layouts, book)
        else:
            self.locations, devices = resolve_targets(config, layouts, book)
        self.count = len(self.locations)
        self.reverse = config.get("reverse", False)
        if type(self.reverse) is not bool:
            raise ValueError("Effect reverse must be boolean")
        self.hold = False
        self.isolate = config.get("isolate", False)
        if type(self.isolate) is not bool:
            raise ValueError("Melt isolate must be boolean")
        if "cycles" in OPTIONS[self.kind]:
            self.cycles = number(config.get("cycles", 1), "effect cycles", positive=True)
        if "minimum" in OPTIONS[self.kind]:
            self.minimum = number(config.get("minimum", 0), "effect minimum", 0, 1)
        if "width" in OPTIONS[self.kind]:
            self.width = number(config.get("width", 3), "effect width", positive=True)
        if "softness" in OPTIONS[self.kind]:
            self.softness = number(config.get("softness", 0.15), "effect softness", 0, 1)
        if self.kind == "gradient":
            self.end_color = color(config.get("end_color"))
        if self.kind == "wave":
            self.wavelength = number(config.get("wavelength", max(1, self.count)), "wave wavelength", positive=True)
            self.end_color = color(config["end_color"]) if "end_color" in config else None
        if self.kind == "pulse":
            self.duty_cycle = number(config.get("duty_cycle", 0.35), "pulse duty cycle", positive=True, maximum=1)
        if self.kind == "melt":
            fps = number(fps, "FPS", positive=True)
            if structured:
                self._prepare_multi_melt(config, devices, settings, book, fps)
            else:
                if config.get("propagation", "sequential") != "sequential":
                    raise ValueError("Parallel/staggered Melt requires the devices list")
                self._prepare_melt(config, devices, book, fps)
                self.trail_colors = [self.color] * self.count
                self.settle_times = [self.settle] * self.count
                self.opacities = [self.intensity] * self.count
                self.energy_trails = [self.default_trail] * self.count
            self._bind_trail_clocks(devices)

    def _bind_trail_clocks(self, devices):
        self.trail_clocks = [None] * self.count
        self.trail_ranks = [0] * self.count
        offset = 0
        for device in devices:
            count = len(device.keys)
            trail = self.energy_trails[offset]
            if trail and trail.unit == "pixels":
                indices = sorted(range(offset, offset+count), key=self.arrivals.__getitem__)
                clock = ArrivalClock(tuple(self.arrivals[i] for i in indices),
                                     trail.total, self.settle_times[offset])
                for rank, i in enumerate(indices):
                    self.trail_clocks[i] = clock
                    self.trail_ranks[i] = rank
            offset += count

    def _prepare_melt(self, config, devices, book, fps):
        if not devices or any(d.pixel is not None or book.definitions[d.device]["type"] != "argb" for d in devices):
            raise ValueError("Melt targets must be ordered whole ARGB device addresses")
        first = book.resolve(config.get("start_pixel"))
        if first.device != devices[0].device or first.pixel is None:
            raise ValueError("Melt start_pixel must be an individual pixel on the first target device")
        self.hold = config.get("hold", False)
        if type(self.hold) is not bool:
            raise ValueError("Melt hold must be boolean")
        if self.hold and self.intensity != 1:
            raise ValueError("Holding Melt requires intensity 1 for an exact final color")
        self.edge_color = self.default_trail.first if self.default_trail else (
            color(config["edge_color"]) if "edge_color" in config else self.color)
        self.settle = trail_settle(self.default_trail,
                                   number(config.get("settle", self.duration / 4), "melt settle", positive=True))
        if self.settle >= self.duration:
            raise ValueError("Melt settle must be less than duration")
        randomness = number(config.get("randomness", 0.5), "melt randomness", 0, 1)
        variation = number(config.get("variation", 0), "melt variation", 0, 1)
        seed = config.get("seed", 0)
        if type(seed) is not int:
            raise ValueError("Melt seed must be an integer")
        rng = random.Random(seed)
        target_ids = {d.device for d in devices}
        closed = config.get("closed", [])
        if not isinstance(closed, list):
            raise ValueError("Melt closed must be a list of target device names")
        rings = set()
        for name in closed:
            addr = book.resolve(name)
            if addr.pixel is not None or addr.device not in target_ids or addr.device in rings:
                raise ValueError("Melt closed must contain unique whole target devices")
            rings.add(addr.device)
        entries = {first.device: first.pixel - 1}
        others = config.get("entry_pixels", [])
        if not isinstance(others, list):
            raise ValueError("Melt entry_pixels must be a list")
        for name in others:
            addr = book.resolve(name)
            if addr.pixel is None or addr.device not in target_ids or addr.device in entries:
                raise ValueError("Melt entry_pixels must be unique pixels on subsequent target devices")
            entries[addr.device] = addr.pixel-1
        arrivals = []
        offset = 0.0
        for device in devices:
            times = distances(len(device.keys), entries.get(device.device, 0),
                              device.device in rings, rng, randomness)
            arrivals.extend(offset + t for t in times)
            # Start the next device only after the previous one is fully covered.
            offset += max(times) + 1 + randomness * rng.uniform(-0.8, 0.8)
        spread = self.duration - self.settle
        self.frame_spacing_limited = self.count > 1 and spread < (self.count - 1) / fps
        self.arrivals = stagger_arrivals(arrivals, spread, fps, randomness)
        self.edge_colors = [
            tuple(round(max(0, min(255, v * factor))) for v in self.edge_color)
            for factor in [1 + variation * rng.uniform(-1, 1) for _ in arrivals]
        ]
        # The nominated seed begins in the exact configured leading-edge color.
        self.edge_colors[first.pixel - 1] = self.edge_color

    def _prepare_multi_melt(self, config, devices, settings, book, fps):
        mode = config.get("propagation", "sequential")
        if mode not in ("sequential", "parallel", "staggered"):
            raise ValueError("Melt propagation must be sequential, parallel or staggered")
        if any(d.pixel is not None or book.definitions[d.device]["type"] != "argb" for d in devices):
            raise ValueError("Melt targets must be ordered whole ARGB device addresses")
        self.hold = config.get("hold", False)
        if type(self.hold) is not bool:
            raise ValueError("Melt hold must be boolean")
        default_settle = number(config.get("settle", self.duration / 4), "melt settle", positive=True)
        default_randomness = number(config.get("randomness", 0.5), "melt randomness", 0, 1)
        default_variation = number(config.get("variation", 0), "melt variation", 0, 1)
        default_edge = self.default_trail.first if self.default_trail else (
            color(config["edge_color"]) if "edge_color" in config else self.color)
        seed = config.get("seed", 0)
        if type(seed) is not int:
            raise ValueError("Melt seed must be an integer")
        plans = []
        self.edge_colors, self.trail_colors, self.settle_times, self.opacities = [], [], [], []
        self.energy_trails = []
        for ordinal, (device, item) in enumerate(zip(devices, settings)):
            n = len(device.keys)
            if "start_pixel" in item and "start_pixels" in item:
                raise ValueError("Specify only one of start_pixel or start_pixels")
            origins = item.get("start_pixels", [item.get("start_pixel", 1)])
            if not isinstance(origins, list) or not origins:
                raise ValueError("Melt start_pixels must be a nonempty list")
            entries = []
            for origin in origins:
                if type(origin) is int:
                    pixel = origin
                else:
                    addr = book.resolve(origin)
                    if addr.device != device.device or addr.pixel is None:
                        raise ValueError("Melt origin must be a pixel on its own device")
                    pixel = addr.pixel
                if not 1 <= pixel <= n or pixel - 1 in entries:
                    raise ValueError("Melt origins must be unique valid one-based pixels")
                entries.append(pixel - 1)
            closed = item.get("closed_loop", False)
            if type(closed) is not bool:
                raise ValueError("Melt closed_loop must be boolean")
            delay = number(item.get("delay", 0), "melt device delay", 0)
            if mode == "parallel" and delay:
                raise ValueError("Use staggered propagation for delayed parallel devices")
            speed = number(item.get("speed", 1), "melt device speed", positive=True)
            energy = parse_trail(item["trail"]) if "trail" in item else self.default_trail
            if "trail" in item:
                trail_endpoints(energy, item)
            settle = trail_settle(energy, number(item.get("settle", default_settle), "melt device settle", positive=True))
            if delay + settle >= self.duration:
                raise ValueError("Melt device delay and settle must leave travel time")
            randomness = number(item.get("randomness", default_randomness), "melt device randomness", 0, 1)
            variation = number(item.get("variation", default_variation), "melt device variation", 0, 1)
            opacity = number(item.get("intensity", self.intensity), "melt device intensity", 0, 1)
            if self.hold and opacity != 1:
                raise ValueError("Holding Melt requires intensity 1 for an exact final color")
            device_seed = item.get("seed", seed + ordinal)
            if type(device_seed) is not int:
                raise ValueError("Melt device seed must be an integer")
            rng = random.Random(device_seed)
            trail = color(item["color"]) if "color" in item else self.color
            edge = color(item["edge_color"]) if "edge_color" in item else (
                trail if "color" in item and "edge_color" not in config else default_edge)
            if energy:
                if "trail" in item:
                    edge, trail = energy.first, energy.last
                else:
                    edge = color(item["edge_color"]) if "edge_color" in item else energy.first
                    trail = color(item["color"]) if "color" in item else energy.last
                    energy = energy.with_colors(edge, trail)
            times = distances(n, entries, closed, rng, randomness)
            priority = [entries.index(i) if i in entries else len(entries) + i for i in range(n)]
            # First arrival wins: multi-source shortest paths never re-enter a pixel.
            order = sorted(range(n), key=lambda i: (times[i], priority[i]))
            weight = (n - 1) / speed
            if not math.isfinite(weight):
                raise ValueError("Melt device speed is too small")
            span = max(times)
            # Blend graph timing with a uniform progression; preserve origin order
            # and use the relative speed to allocate the device travel budget.
            rank = {index: r for r, index in enumerate(order)}
            fractions = [(rank[i] / (n-1)) if n > 1 else 0 for i in range(n)]
            if randomness and span:
                fractions = [(1-randomness)*fractions[i] + randomness*times[i]/span for i in range(n)]
            plans.append((n, delay, settle, weight, fractions, priority))
            for i in range(n):
                factor = 1 + variation * rng.uniform(-1, 1)
                self.edge_colors.append(edge if i in entries else
                                        tuple(round(max(0, min(255, v*factor))) for v in edge))
                self.trail_colors.append(trail)
                self.settle_times.append(settle)
                self.opacities.append(opacity)
                self.energy_trails.append(energy)

        self.arrivals = []
        self.frame_spacing_limited = False
        if mode == "sequential":
            # Reserve all pre-device gaps and the longest settle tail, then
            # distribute the remaining fixed travel budget globally.
            budget = self.duration - sum(p[1] for p in plans) - max(p[2] for p in plans)
            if budget <= 0:
                raise ValueError("Sequential Melt delays and settling exceed duration")
            raw, priorities, delays = [], [], []
            offset = elapsed_delay = 0.0
            for n, delay, settle, weight, fractions, priority in plans:
                elapsed_delay += delay
                raw.extend(offset + weight*f for f in fractions)
                priorities.extend(priority)
                delays.extend([elapsed_delay]*n)
                offset += weight + 1
            if not math.isfinite(offset):
                raise ValueError("Combined Melt speeds exceed supported numeric range")
            staged = stagger_arrivals(raw, budget, fps, 1, priorities)
            self.arrivals = [a+d for a,d in zip(staged, delays)]
            self.frame_spacing_limited = budget < (self.count-1)/fps
        else:
            # Normalize all independent speeds against the latest permitted
            # landing time. Different settle periods and delays stay exact.
            scale = min(((self.duration-delay-settle)/weight
                         for n,delay,settle,weight,_,_ in plans if weight), default=0)
            if not math.isfinite(scale):
                raise ValueError("Melt speeds exceed supported numeric range")
            for n, delay, settle, weight, fractions, priority in plans:
                spread = min(weight*scale, self.duration-delay-settle) if weight else 0
                self.arrivals.extend(delay+t for t in
                                     stagger_arrivals(fractions, spread, fps, 1, priority))
                self.frame_spacing_limited |= n > 1 and spread < (n-1)/fps

    def render(self, elapsed):
        """Yield samples in configured order; omitted pixels leave lower layers intact."""
        local = elapsed - self.start
        finished = elapsed >= self.start + self.duration
        if elapsed < self.start or (finished and not self.hold):
            return
        p = clamp(local / self.duration)
        n = self.count
        kind = self.kind
        for index, (group, slot) in enumerate(self.locations):
            i = n - 1 - index if self.reverse else index
            x = i / max(1, n - 1)
            amount, rgb = 1, self.color
            if kind == "melt":
                age = local - self.arrivals[index]
                if finished:
                    rgb = self.trail_colors[index]
                elif age < 0:
                    continue
                elif self.energy_trails[index]:
                    trail = self.energy_trails[index]
                    clock = self.trail_clocks[index]
                    progress = (max(0, clock.progress(local)-self.trail_ranks[index])
                                if clock else age)
                    rgb = trail.sample(progress, self.edge_colors[index])
                else:
                    rgb = mix(self.edge_colors[index], self.trail_colors[index],
                              smooth(age / self.settle_times[index]))
            elif kind in ("center-out", "ends-in", "propagation"):
                # Quantized distances give both central pixels the same start on
                # even-length strips. Edge pixels start together for ends-in.
                if kind == "center-out":
                    rank = (abs(i - (n-1)/2) - (0.5 if n % 2 == 0 else 0))
                    distance = rank / max(1, (n-1)//2 + 1)
                elif kind == "ends-in":
                    distance = min(i, n-1-i) / max(1, (n-1)//2 + 1)
                else:
                    distance = i / n
                front = p * (1 + self.softness)
                amount = (smooth((front - distance) / self.softness)
                          if self.softness else float(front >= distance))
            elif kind in ("chase", "orbit", "scanner"):
                phase = (p * self.cycles) % 1
                if kind == "orbit":
                    head = phase * n
                    distance = min(abs(i-head), n-abs(i-head))
                elif kind == "scanner":
                    head = (1 - abs(2*phase-1)) * (n-1)
                    distance = abs(i-head)
                else:
                    head = phase * n
                    distance = (head-i) if i <= head else math.inf
                amount = smooth(1 - distance / self.width) if math.isfinite(distance) else 0
            elif kind == "breathing":
                amount = self.minimum + (1-self.minimum) * (1-math.cos(2*math.pi*((p*self.cycles) % 1)))/2
            elif kind == "gradient":
                rgb = mix(self.color, self.end_color, x)
            elif kind == "wave":
                wave = (1+math.cos(2*math.pi*((i % self.wavelength)/self.wavelength - (p*self.cycles) % 1)))/2
                if self.end_color is None:
                    amount = self.minimum + (1-self.minimum)*wave
                else:
                    rgb = mix(self.end_color, self.color, self.minimum + (1-self.minimum)*wave)
            elif kind == "pulse":
                phase = (p*self.cycles) % 1
                amount = math.sin(math.pi * phase / self.duty_cycle)**2 if phase < self.duty_cycle else 0
            opacity = amount * (self.opacities[index] if kind == "melt" else self.intensity)
            if opacity > 0:
                yield group, slot, rgb, opacity
