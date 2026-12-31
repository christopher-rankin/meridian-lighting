"""Hardware-independent procedural lighting effects for a shared sequence clock.

Effects emit ordered (group, index, RGB, opacity) samples. They never write to
the SDK, mutate the address map, or depend on previously rendered frames.
"""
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
             "seed", "hold", "closed", "entry_pixels"},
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
    best[entry] = 0
    queue = [(0, entry)]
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


def stagger_arrivals(arrivals, spread, fps, randomness):
    """Serialize the growing front without changing its total travel time.

    Sorting graph distances preserves causality: an adjacent predecessor always
    arrives first, and each device is completed before the next one starts.
    Reserve a frame interval (with slight scheduling headroom) between newly
    reached pixels when possible. If the sequence is too short, distribute
    arrivals evenly instead of bunching them into avoidable multi-pixel jumps.
    """
    if len(arrivals) == 1:
        return [0.0]
    order = sorted(range(len(arrivals)), key=lambda index: (arrivals[index], index))
    steps = len(order) - 1
    average = spread / steps
    minimum = min(average, max(1.05 / fps, average * 0.25))
    slack = max(0.0, spread - minimum * steps)
    span = arrivals[order[-1]]
    result = [0.0] * len(order)
    for rank, index in enumerate(order):
        # With randomness disabled, use exactly uniform arrival spacing.
        # Otherwise retain graph timing differences in the remaining budget.
        fraction = arrivals[index] / span if randomness else rank / steps
        result[index] = rank * minimum + fraction * slack
    result[order[-1]] = spread
    return result


class ProceduralEffect:
    def __init__(self, config, duration, layouts, book, *, fps=30):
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
        self.color = color(config.get("color"))
        self.intensity = number(config.get("intensity", 1), "effect intensity", 0, 1)
        self.locations, devices = resolve_targets(config, layouts, book)
        self.count = len(self.locations)
        self.reverse = config.get("reverse", False)
        if type(self.reverse) is not bool:
            raise ValueError("Effect reverse must be boolean")
        self.hold = False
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
            self._prepare_melt(config, devices, book, number(fps, "FPS", positive=True))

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
        self.edge_color = color(config["edge_color"]) if "edge_color" in config else self.color
        self.settle = number(config.get("settle", self.duration / 4), "melt settle", positive=True)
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
                    rgb = self.color
                elif age < 0:
                    continue
                else:
                    rgb = mix(self.edge_colors[index], self.color, smooth(age / self.settle))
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
            opacity = amount * self.intensity
            if opacity > 0:
                yield group, slot, rgb, opacity
