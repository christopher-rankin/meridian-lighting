"""Configuration-only lighting address space; no SDK or hardware calls."""
from dataclasses import dataclass
import re


def valid_address(value):
    return isinstance(value, str) and re.fullmatch(
        r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*", value
    ) is not None


def physical_keys(member, controllers):
    """Ordered physical coordinates of a validated zone member, if sized."""
    controller = member["controller"]
    lengths = controllers[controller].get("zone_lengths")
    if lengths is None:
        return None
    if "zone" not in member:
        return tuple((controller, z, i) for z, n in enumerate(lengths) for i in range(n))
    z = member["zone"]
    return tuple((controller, z, i) for i in member.get("leds", range(lengths[z])))


@dataclass(frozen=True)
class Address:
    device: str
    pixel: int | None
    enabled: bool
    keys: tuple
    member: dict | None

    @property
    def specificity(self):
        return 0 if self.pixel is None else 1

    @property
    def identity(self):
        return self.device, self.pixel


class AddressBook:
    """Resolve exact primary/alias names and generated one-based pixel names."""

    def __init__(self, definitions, controllers):
        if not isinstance(definitions, dict):
            raise ValueError("devices must be an object")
        self.definitions = definitions
        self.addresses = {}
        self.locations = {}
        self.active = []
        self.pending_controllers = set()
        claims = {}
        for ident, definition in definitions.items():
            if not valid_address(ident) or not isinstance(definition, dict):
                raise ValueError(f"Invalid device ID: {ident}")
            if set(definition) - {"address", "aliases", "enabled", "type", "mapping", "pixels", "effect", "notes"}:
                raise ValueError(f"Unknown device field: {ident}")
            enabled = definition.get("enabled", True)
            if type(enabled) is not bool:
                raise ValueError(f"Invalid enabled flag: {ident}")
            kind = definition.get("type")
            if kind not in ("argb", "rgb", "led"):
                raise ValueError(f"Invalid device type: {ident}")
            if definition.get("effect") != "direct":
                raise ValueError(f"Device {ident} requires effect 'direct'")
            names = definition.get("aliases", [])
            if not isinstance(names, list):
                raise ValueError(f"Invalid aliases: {ident}")
            names = [definition.get("address"), *names]
            if not all(valid_address(name) for name in names) or len(set(names)) != len(names):
                raise ValueError(f"Invalid or duplicate device address/alias: {ident}")

            mapping = definition.get("mapping")
            member = None
            keys = ()
            pixels = definition.get("pixels", {})
            if not isinstance(pixels, dict) or set(pixels) - {"count", "reverse", "order"}:
                raise ValueError(f"Invalid pixel configuration: {ident}")
            if kind != "argb" and "pixels" in definition:
                raise ValueError(f"Non-addressable device cannot define pixels: {ident}")
            count = pixels.get("count")
            if "count" in pixels and (type(count) is not int or count < 1):
                raise ValueError(f"Invalid pixel count: {ident}")
            reverse = pixels.get("reverse", False)
            if type(reverse) is not bool or ("order" in pixels and "reverse" in pixels):
                raise ValueError(f"Specify a boolean reverse OR an order: {ident}")
            order = pixels.get("order")
            if "order" in pixels and (
                count is None or not isinstance(order, list) or
                any(type(i) is not int for i in order) or
                sorted(order) != list(range(1, count + 1))
            ):
                raise ValueError(f"Pixel order must be a one-based permutation: {ident}")
            if enabled and kind == "argb" and count is None:
                raise ValueError(f"Active ARGB device requires a pixel count: {ident}")

            if mapping is not None:
                if not isinstance(mapping, dict) or set(mapping) - {"controller", "sdk_zone", "leds"}:
                    raise ValueError(f"Invalid device mapping: {ident}")
                controller = mapping.get("controller")
                if not isinstance(controller, str) or controller not in controllers:
                    raise ValueError(f"Unknown device controller: {ident}")
                if not enabled:
                    self.pending_controllers.add(controller)
                else:
                    layout = controllers[controller].get("zone_lengths")
                    zone = mapping.get("sdk_zone")
                    if layout is None or type(zone) is not int or not 0 <= zone < len(layout) or not layout[zone]:
                        raise ValueError(f"Active device requires a nonempty sized SDK zone: {ident}")
                    selected = mapping.get("leds", list(range(layout[zone])))
                    if (not isinstance(selected, list) or not selected or
                        any(type(i) is not int or not 0 <= i < layout[zone] for i in selected)
                        or len(set(selected)) != len(selected)):
                        raise ValueError(f"Invalid device LED selection: {ident}")
                    if kind == "argb" and len(selected) != count:
                        raise ValueError(f"Device pixel count does not match mapping: {ident}")
                    if order is not None:
                        selected = [selected[i - 1] for i in order]
                    elif reverse:
                        selected = list(reversed(selected))
                    member = {"controller": controller, "zone": zone}
                    if selected != list(range(layout[zone])):
                        member["leds"] = selected
                    keys = physical_keys(member, controllers)
                    for key in keys:
                        if key in claims:
                            raise ValueError(f"Overlapping device mappings: {ident} and {claims[key]}; use an alias")
                        claims[key] = ident
            elif enabled:
                raise ValueError(f"Active device requires verified mapping: {ident}")

            whole = Address(ident, None, enabled, keys, member)
            if enabled:
                self.active.append(whole)
            for name in names:
                self._register(name, whole)
                # Reserve known disabled pixel names too. No guesses for unknown counts.
                if kind == "argb" and count is not None:
                    for n in range(1, count + 1):
                        pixel_keys = keys[n-1:n] if enabled else ()
                        pixel_member = None
                        if enabled:
                            c, z, i = pixel_keys[0]
                            pixel_member = {"controller": c, "zone": z, "leds": [i]}
                        self._register(f"{name}.{n:02d}", Address(
                            ident, n, enabled, pixel_keys, pixel_member
                        ))

    def _register(self, name, address):
        if name in self.addresses:
            raise ValueError(f"Duplicate address or generated pixel name: {name}")
        self.addresses[name] = address

    def resolve(self, name):
        if not isinstance(name, str) or name not in self.addresses:
            raise ValueError(f"Unknown lighting address: {name}")
        value = self.addresses[name]
        if not value.enabled:
            raise ValueError(f"Disabled lighting address: {name}")
        return value

    def bind(self, zones, controllers, layouts):
        """Link physical coordinates to their exclusive logical-zone frame offsets."""
        locations = {}
        for name, zone in zones.items():
            if name not in layouts:
                continue
            offset = 0
            for member in zone["members"]:
                for key in physical_keys(member, controllers):
                    locations[key] = (name, offset)
                    offset += 1
        for address in self.active:
            missing = [key for key in address.keys if key not in locations]
            if missing:
                raise ValueError(f"Active device {address.device} requires a sized logical zone for every mapped light")
        self.locations = locations

    def patches(self, values):
        """Device-wide overrides first, individual pixel overrides last."""
        patches = {}
        for address, color in sorted(values, key=lambda item: item[0].specificity):
            for key in address.keys:
                group, index = self.locations[key]
                patches.setdefault(group, {})[index] = color
        return patches
