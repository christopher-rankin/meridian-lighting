# Keystone controller and lighting zone map

Keystone is the Meridian Lighting Engine reference host. This document records the existing **software configuration** before the case lighting expansion. The sanitized [engine configuration](../config/engine.example.json) implements the map below.

The working reference has seven OpenRGB controllers in five logical lighting zones. This map is based on the repository's existing reference configuration and documented observations; no fresh inventory or physical cable tracing was performed for this revision. Local serial numbers are intentionally excluded. The additional strips, disconnected bottom strip, and future warp core are not assigned to hardware yet.

## Controller inventory

| Controller alias | OpenRGB device name (exact selector) | Distinguishing selector | Logical zone | Target |
| --- | --- | --- | --- | --- |
| `cpu-cooler` | AMD Wraith Prism | Unique name | `wraith` | Whole cooler controller |
| `dimm-71` | ENE DRAM | SMBus address `0x71` | `outer_memory` | Whole DIMM |
| `dimm-72` | ENE DRAM | SMBus address `0x72` | `outer_memory` | Whole DIMM |
| `dimm-73` | ENE DRAM | SMBus address `0x73` | `inner_memory` | Whole DIMM |
| `dimm-70` | ENE DRAM | SMBus address `0x70` | `inner_memory` | Whole DIMM |
| `aura-terminal` | ASUS ROG AURA Terminal | Local serial (not published) | `ambient` | Whole controller; five configured SDK zones |
| `mainboard` | ASUS TUF GAMING X570-PLUS (WI-FI) | Local serial (not published) | `motherboard` | Whole motherboard lighting controller |

The two DIMM pairs reflect the existing logical outer/inner configuration; the exact slot location of each individual DIMM within its pair is not independently reverified here. SMBus address order is not assumed to be physical slot order.

## Logical zones and effects

A *logical zone* is a collection of one or more lights that share a profile/sequence track. An *SDK zone* is a hardware-addressable region of a physical OpenRGB controller. They are not necessarily one-to-one.

| Logical zone | Members | Required baseline effect | Day RGB | Night Watch RGB |
| --- | --- | --- | --- | --- |
| `wraith` | `cpu-cooler` | `direct` | `[30,62,92]` | `[8,0,0]` |
| `outer_memory` | `dimm-71`, `dimm-72` | `direct` | `[8,18,30]` | `[4,0,0]` |
| `inner_memory` | `dimm-73`, `dimm-70` | `direct` | `[0,0,28]` | `[2,0,0]` |
| `ambient` | `aura-terminal` | `direct`; timed sparkle overlays in both sequences | `[0,1,3]` | `[0,0,0]` |
| `motherboard` | `mainboard` | `direct` | `[0,0,0]` | `[0,0,0]` |

All five zones are black in the Blackout profile. Direct mode means the engine supplies colors in software; it does not mean the hardware must remain constantly lit. Static profiles hold one RGB value per zone, and sequence tracks interpolate colors over time. Blue Horizon and Dark Horizon layer a timed sparkle effect on the ambient zone.

## Aura Terminal SDK zone inventory

The existing configuration expects the Aura Terminal to report five zones, each with 30 SDK LED addresses (150 total). These are **configured logical addresses**, not a count of physically connected or illuminated LEDs.

| SDK zone index (zero-based, SDK order) | Configured LED count | Current logical assignment | Physical channel / attached light |
| --- | ---: | --- | --- |
| 0 | 30 | `ambient` | To be traced |
| 1 | 30 | `ambient` | To be traced |
| 2 | 30 | `ambient` | To be traced |
| 3 | 30 | `ambient` | To be traced |
| 4 | 30 | `ambient` | To be traced |

The SDK zone names, physical output/header correspondence, actual strip counts and orientation have not been verified in this revision. Do not assume that SDK indices correspond one-to-one with the Terminal's physical connectors. The factory case lighting's controller/header and the disconnected bottom strip's connection also remain to be traced. The motherboard is currently mapped as one controller; its individual SDK zones and LED counts have not been captured.

## Before adding or reassigning case lighting

1. Keep the current working private `config/engine.json`, profiles, sequences and OpenRGB configuration backed up. Do not commit host-specific serial numbers.
2. On Keystone with the existing OpenRGB SDK server already running, capture its current inventory:

   ```bash
   openrgb --nodetect --list-devices
   ```

   Record each device's exact name, identifying address/serial (keep serials private), SDK zone indices/names, and configured LED counts. This command uses the existing reference setup's automatic SDK connection rather than starting another local hardware scan.
3. Verify physical header compatibility, LED type, power/connector limits and cable routing with the relevant hardware specifications before connecting strips or changing configured counts. Do not infer capacity from the SDK LED count.
4. With exclusive lighting control and approved low-brightness test colors, identify one physical region at a time. Record the controller alias, SDK zone index, actual connected LED count and orientation. Mark unused/disconnected outputs explicitly. Do not select a physical strip based on an assumed index.
5. Update the private JSON configuration using the [zone configuration guide](zone-configuration.md). Assign each new light exactly once, keep an explicit effect per logical zone, and update profiles and sequence tracks if zone names change.
6. Validate offline, then conduct a controlled target-host test and check Day, Night Watch, Blackout, Blue Horizon and Dark Horizon. Keep the working deployment intact until those checks pass.

## Expansion worksheet

These are planned or not-yet-traced lights, **not active assignments**.

| Lighting element | Controller alias | SDK zone / LED range | Connected LED count | Physical location / orientation |
| --- | --- | --- | --- | --- |
| Existing factory case lighting | TBD | TBD | TBD | Factory case accents |
| Existing disconnected strip | TBD | TBD | TBD | Bottom |
| New strip 1 | TBD | TBD | TBD | TBD |
| New strip 2 | TBD | TBD | TBD | TBD |
| New strip 3 | TBD | TBD | TBD | TBD |
| New strip 4 | TBD | TBD | TBD | TBD |
| Future warp-core assembly | TBD | TBD | TBD | Planned |

Update this document and the private runtime mapping after physical verification. Until then the whole-controller reference assignments above are retained unchanged.
