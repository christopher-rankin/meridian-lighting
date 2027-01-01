# Logical device and pixel addresses

Meridian separates physical controllers, named devices, and logical zones.
Controllers identify SDK hardware. Devices name a physical endpoint and its
pixels; zones exclusively own physical lights for profile colors and sequences.
The [Keystone map](keystone-mapping.md) records the twenty requested default
endpoint names and their verification status. All names and aliases are data
in [engine.example.json](../config/engine.example.json), not Python constants.

## Device definitions

Add the optional `devices` object to a controllers/zones configuration.
This is an illustrative example only: the actual case-strip mapping is pending.

```json5
"devices": {
  "case-strip": {
    "address": "case.argb",
    "aliases": ["the-q-continuum-case.light-strip"],
    "enabled": true,
    "type": "argb",
    "effect": "direct",
    "mapping": {"controller": "aura-terminal", "sdk_zone": 0},
    "pixels": {"count": 30, "reverse": false}
  }
}
```

| Property | Meaning |
| --- | --- |
| Object key | Stable user-defined device ID. |
| `address` | Required primary address. |
| `aliases` | Optional alternate names for the same endpoint. |
| `enabled` | Boolean, defaults to true; false for pending or spare endpoints. |
| `type` | `argb`, `rgb`, or `led`; not inferred from the name. |
| `effect` | Required baseline effect, currently `direct`. |
| `mapping` | Required for active endpoints: controller alias, zero-based `sdk_zone`, optional ordered nonempty zero-based `leds` selection relative to that zone. Otherwise selects the entire SDK zone. |
| `pixels.count` | Required for active ARGB, equals selected LED count. Optional for pending ARGB if known. Omit pixels for other types. |
| `pixels.reverse` | Optional boolean reversing selected LED order. |
| `pixels.order` | Alternative to reverse: one-based permutation of selected LEDs; e.g. [2,1,4,3]. |
| `notes` | Optional inventory notes. |

Names are case-sensitive, dot-separated segments of letters, digits, hyphens,
and underscores. Primary names, aliases and generated names must be globally
unique. Rename the primary name or keep the old name as an alias; update
references when removing a name. For ARGB, the engine generates one-based pixel
suffixes with a minimum width of two digits.

| Address | Target |
| --- | --- |
| `case.argb` | Entire endpoint |
| `case.argb.01` | First logical pixel |
| `case.argb.02` | Second logical pixel |
| `the-q-continuum-case.light-strip.02` | Same second pixel via alias |
| `case.argb.100` | Hundredth pixel if present |

Singleton ARGB endpoints accept their primary name and .01. Analog RGB headers
and LED endpoints accept whole-address targeting only. Disabled entries reserve
known names, but cannot be resolved for rendering. They need no mapping. A
controller referenced only by a disabled endpoint need not be discovered.
Disabling an address does not turn off separately configured raw logical-zone
members (e.g. the existing DIMM groups). Remove the physical zone membership
as well if that hardware must not be written.

If the case strip occupies exactly the same SDK zone as an Aura endpoint,
move `case.argb` into that endpoint's aliases and remove the pending case
definition; do not claim a second copy of the physical lights. If it occupies
only part of a channel, split the physical map into disjoint endpoints.

## Zone membership by address

Raw controller, SDK-zone and LED members remain supported. A member can also
reference any active device or generated pixel address, including aliases:

```json5
"zones": {
  "case": {
    "effect": "direct",
    "members": [{"address": "the-q-continuum-case.light-strip"}]
  }
}
```

This selects the device in configured order. Never claim the same physical
LED in another zone; each active device must have all mapped lights covered by
sized logical zones. A named device can span several zones.

## Profiles and sequences

All existing profile files and sequence tracks still require a baseline RGB
value or track for every logical zone. Add an optional `targets` object of
more-specific direct overrides. This profile excerpt shows Wraith overrides
(other required zone colors omitted for brevity):

```json5
"wraith": [30, 62, 92],
"targets": {
  "wraith-logo.argb": {"effect": "direct", "color": "#FFD700"},
  "wraith-ring.argb": {"effect": "direct", "color": [0, 119, 255]},
  "wraith-ring.argb.08": {"effect": "direct", "color": "#FFD700"}
}
```

Target colors accept RGB triplets or #RRGGBB. In a sequence, an override can use
a constant color or a timed track with cosine keyframe interpolation:

```json5
"targets": {
  "wraith-ring.argb": {
    "effect": "direct",
    "track": [[0, "#000000"], [2, "#0077FF"]]
  },
  "wraith-ring.argb.08": {
    "effect": "direct",
    "track": [[0, "#000000"], [2, "#FFD700"]]
  }
}
```

Target tracks start at zero, increase strictly and stay inside the sequence
duration. Effective final target colors must match the final profile as well
as the baseline zone tracks; otherwise validation fails. A holding Melt may supply the terminal color instead; the composed final frame must match the profile. Profile fades
interpolate from the last rendered pixel colors, not just the zone color.
Keep Blackout target overrides absent or black.

Precedence is deterministic, independent of JSON key order (last layer wins):

1. Zone profile color or sequence keyframe background.
2. Active zone-level sparkle overlay.
3. Procedural effects in array order (later overlapping layers win according to opacity).
4. Whole-device direct color/keyframe.
5. Individual-pixel direct color/keyframe.

The engine composes the frame before writing to the SDK. Duplicate assignments
via a primary name and alias are rejected even when colors agree. Direct
target tracks, legacy sparkle and the [procedural effects library](procedural-effects.md)
are supported. To sparkle only a
named device, create a dedicated logical zone for it.

## Validation and migration

```bash
meridian-lighting addresses
meridian-lighting validate
```

Both commands run offline. The first lists names, generated pixels, enabled
states and stable IDs; the second validates names, aliases, counts, zone
ownership, effects, profiles, sequence targets and schedule. On connection,
the engine checks controller identity, actual SDK zone counts, optional exact
`zone_names`, SDK LED order and uniqueness on addressed controllers, and
Direct/per-LED mode capability before setting modes. SDK addresses do not
prove that physical LEDs are present; verify wiring, electrical capacity,
physical ordering and refresh rate on the target host.

Existing hardware/pixel_layouts configurations and controller/zone mappings
without a device catalog remain supported. Preserve baseline group names and
add verified addresses incrementally. Mapping/name changes require service
restart; profile and sequence edits do not. The legacy format must be migrated
to controllers/zones before adding the devices catalog.
