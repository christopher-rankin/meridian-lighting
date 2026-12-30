# Configuring controllers, lighting zones and effects

The engine consumes `config/engine.json`. Start from the commented [engine.example.json](../config/engine.example.json); keep your customized file out of Git. Configuration uses JSON5, so both line and block comments are supported. Keystone's original mapping is described in [keystone-mapping.md](keystone-mapping.md).

## Configuration model

- `controllers`: a nonempty object of unique, user-defined controller aliases. Each alias refers to one physical OpenRGB device through a `selector`: exact `name` and optional exact `serial` and/or SMBus `address`.
- `zone_lengths`: optional array of LED counts for **all** the controller's SDK zones, in SDK order. Required for selecting a specific SDK zone or individual LEDs and for targeting a sequence sparkle effect. Nonnegative integers; zero-length zones cannot be selected. The discovered layout must exactly match the configured one, including the total LED count.
- `zones`: a nonempty object of user-defined logical zone names. Every zone requires `effect` and a nonempty `members` array.
- `effect`: currently `"direct"` is the supported baseline effect. Each controller/SDK zone/LED assigned to that logical zone inherits this effect. Direct mode renders the zone's profile or track RGB value, including black; the hardware is placed in Direct mode. Timed `sparkle` effects are authored in sequence files and composed over the direct/keyframe background. A logical zone is the unit of effect assignment: create separate zones when lights need independent effects.
- `members`: one or more target objects. Every member names a `controller` alias and may specify either a whole SDK `zone` or particular `leds` in that SDK zone.

| Member example | Selected light(s) |
| --- | --- |
| `{ "controller": "terminal" }` | All LEDs exposed by the controller |
| `{ "controller": "terminal", "zone": 0 }` | All LEDs in SDK zone 0 |
| `{ "controller": "terminal", "zone": 0, "leds": [0, 2] }` | Only LEDs 0 and 2 relative to SDK zone 0 |

Indices are zero-based. Member order and the order of explicit LED indices determine pixel-render order; SDK zone order is used for whole-controller targets. Multiple controllers may belong to the same logical zone. Distinct non-overlapping subsets of one controller may belong to different logical zones. Explicit LEDs are written individually, which may be slower than a whole-zone or whole-controller update.

### Example: split a controller into independent zones

This is an illustrative **mapping excerpt**, not Keystone's physical assignment or an entire engine configuration. Keep the existing system, SDK, frame-rate and schedule sections.

```json5
"controllers": {
  "terminal": {
    "selector": { "name": "ASUS ROG AURA Terminal", "serial": "YOUR_SERIAL" },
    "zone_lengths": [30, 30, 30, 30, 30]
  }
},
"zones": {
  "ambient": {
    "effect": "direct",
    "members": [{ "controller": "terminal", "zone": 0 }]
  },
  "hull": {
    "effect": "direct",
    "members": [{ "controller": "terminal", "zone": 1 }]
  },
  "accent": {
    "effect": "direct",
    "members": [{ "controller": "terminal", "zone": 2, "leds": [0, 1] }]
  }
}
```

Unassigned SDK lights are not written by the engine. Changing the hardware controller's mode is device-wide, so this is not a guarantee that unassigned lights retain prior hardware effects. Assign all intended lights, including lights intended to remain off, if you want profiles such as Blackout to govern them.

## Validation and authoring

- At least one logical zone is required. A zone needs at least one valid light target and an explicit supported baseline effect.
- Every declared controller must be assigned to at least one logical zone. Remove controller declarations that are no longer used.
- A controller alias must resolve to exactly one discovered device; two aliases must not claim the same device.
- No light may be assigned more than once, even within a zone. Whole-controller members conflict with any other member on that controller; whole-SDK-zone members conflict with any other assignment to that SDK zone; individual selections must be disjoint.
- Empty SDK zones, invalid or duplicate LED indices, missing or unknown effects, and unmatched or overlapping controllers are rejected. Discovery checks physical SDK counts and available Direct mode before changing modes. Fine-grained targeting and pixel effects require per-LED Direct support.
- Profiles and sequence tracks must cover **exactly** the configured logical zone names. When adding, removing or renaming a logical zone, add/remove/rename the corresponding RGB values and tracks in every profile and sequence, and adjust/remove any sequence effect references. Each track must end at the final profile's color. A valid one-zone setup is supported; its profiles and sequences likewise contain one zone.
- To enable sparkle in a logical zone, provide a verified `zone_lengths` for every controller participating in it. The engine derives the sparkle layout from the selected targets (one segment per selected SDK zone or explicit LED list; whole-controller selections use each nonempty SDK zone). The engine splits pixel frames across members automatically. Static direct lighting works without a declared pixel layout when targeting entire controllers.
- All lights in a zone have the same profile color, sequence track and baseline effect. A timed sparkle overlay is optional; every light is still covered by its baseline effect.

Run `meridian-lighting validate` before applying the configuration. This command checks mapping, profiles, sequences, and schedule without accessing hardware. Devices, counts, and modes are verified when the engine subsequently connects to OpenRGB. Restart the service after changing the engine configuration, following the [deployment instructions](../README.md#updating-the-deployed-configuration). Independently verify the physical hardware.

## Migration from earlier configurations

The engine continues accepting the legacy `hardware` and optional `pixel_layouts` format (which implicitly used Direct mode). It translates these into whole-controller logical zones with an implicit legacy `direct` effect. The new format requires explicit effects and permits shared controllers and LED selections. Do not combine the two formats in the same file.

For migration, back up the active private configuration and copy the new example's structure. Transfer exact local selectors and known SDK counts, preserving your existing logical names, SDK settings, FPS, schedule, profiles, and sequences. The existing five Keystone names and sequence effects are unchanged in the template, so no profile or sequence changes are needed for that migration alone. Only after confirming the new setup should you split zones for the expanded case lighting.
