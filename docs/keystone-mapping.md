# Keystone controller and lighting zone map

Keystone is the Meridian Lighting Engine reference host. This document records the existing software configuration and SDK inventory captured on Keystone on December 30, 2026, before the case lighting expansion. The sanitized [engine configuration](../config/engine.example.json) implements the map below.

The working reference has seven OpenRGB controllers in five logical lighting zones. This map combines the repository reference selectors with the user-provided December 30 SDK diagnostic capture. The capture verifies SDK indices, names and configured counts, not physical cable routing, slot identity or connected-pixel counts. No live hardware commands were issued from the development workspace. Local serial numbers are intentionally excluded. The additional strips, disconnected bottom strip, and future warp core are not assigned to hardware yet. See [lighting-addresses.md](lighting-addresses.md) for the configurable addressing model.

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

The SDK names are Addressable RGB Header 1 through 5 in zero-based SDK order. Physical output/header correspondence, actual strip counts and orientation have not been verified in this revision. Do not assume that SDK indices correspond one-to-one with the Terminal's physical connectors. The factory case lighting's controller/header and the disconnected bottom strip's connection also remain to be traced. The motherboard remains one baseline logical zone, with individual named endpoint overrides available as described below.

## Observed SDK capabilities

| Controller | SDK zones | Configured addresses |
| --- | --- | ---: |
| AMD Wraith Prism | 0 Logo (1), 1 Fan (1), 2 Ring (15) | 17 |
| Each ENE DRAM (four total) | 0 DRAM or Unknown (5 each) | 20 total |
| ASUS ROG AURA Terminal | 0–4 Addressable RGB Header 1–5 (30 each) | 150 |
| ASUS TUF Gaming X570-Plus (Wi-Fi) | 0 Aura Mainboard (5), 1 Addressable RGB Header 1 (30) | 35 |

All seven reported Direct mode. Mode names do not prove per-LED color
capability or optical correctness; the engine checks Direct mode's color
capability on connection. Motherboard SDK zone 0 lists onboard LED 1–3,
then analog RGB Header 1 and 2. The analog headers themselves are not
pixel addressable.

## Controlled hardware checks — December 30, 2026

Keystone's seven controllers passed the candidate's SDK inventory and mode
checks during controlled playback. The operator observed Blue Horizon,
independent Wraith fan/ring colors, individual ring pixel motion, and the
Assimilated sequence successfully. This is partial physical qualification,
not certification of every mapped output.

The AMD logo is reported as SDK zone 0, one LED. Its physical illumination
did not change or extinguish in independent engine tests or direct OpenRGB
SDK color tests. The logical mapping remains the reported SDK mapping;
physical control of that logo is **unverified**. The cause is undetermined.
Do not assume it will obey a blackout or an individual color override.

The four numbered DIMM slots, sixth Aura SDK channel and case-strip
connection remain disabled pending identification. No new physical wiring
or orientation has been inferred from the animation tests.

## Default logical device addresses

All twenty requested endpoints are declared; 14 have verified SDK mappings,
six remain disabled pending physical verification. Active template
addresses do not imply a physical LED strip is connected.

| Default address | SDK mapping | Individual ARGB addresses / state |
| --- | --- | --- |
| `wraith-logo.argb` | CPU zone 0 | .01; SDK mapped, physical response unverified |
| `wraith-fan.argb` | CPU zone 1 | .01 |
| `wraith-ring.argb` | CPU zone 2 | .01–.15 |
| `dimm01.argb` | Slot-to-SMBus pending | 5 SDK LEDs; disabled |
| `dimm02.argb` | Slot-to-SMBus pending | 5 SDK LEDs; disabled |
| `dimm03.argb` | Slot-to-SMBus pending | 5 SDK LEDs; disabled |
| `dimm04.argb` | Slot-to-SMBus pending | 5 SDK LEDs; disabled |
| `aura00.argb` | Terminal zone 0 | .01–.30 |
| `aura01.argb` | Terminal zone 1 | .01–.30 |
| `aura02.argb` | Terminal zone 2 | .01–.30 |
| `aura03.argb` | Terminal zone 3 | .01–.30 |
| `aura04.argb` | Terminal zone 4 | .01–.30 |
| `aura05.argb` | No sixth SDK zone observed | Disabled |
| `case.argb` | Physical strip/channel pending | Disabled |
| `motherboard01.led` | Mainboard zone 0, local LED 0 | Whole LED |
| `motherboard02.led` | Mainboard zone 0, local LED 1 | Whole LED; alias `motherboard.02.led` |
| `motherboard03.led` | Mainboard zone 0, local LED 2 | Whole LED |
| `motherboard01.rgb` | Mainboard zone 0, local LED 3 | Whole RGB header |
| `motherboard02.rgb` | Mainboard zone 0, local LED 4 | Whole RGB header |
| `motherboard.argb.01` | Mainboard zone 1 | .01–.30 appended (e.g. `motherboard.argb.01.02`) |

SDK zone and local LED indices are zero-based; logical pixel suffixes are
one-based. The numbered DIMM endpoints have no guessed SMBus mappings.
The existing outer/inner pair selectors still work. Once physical slots
are identified, populate each controller mapping with its existing alias,
SDK zone 0 and five pixels, then enable it. If the case strip matches an
existing endpoint, make case.argb an alias instead of claiming identical
physical lights twice.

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
