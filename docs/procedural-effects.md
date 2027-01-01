# Procedural lighting effects

The engine generates effects in software using the same monotonic sequence
clock as the RGB keyframes. No controller-specific effect modes are required:
all hardware remains in Direct mode. Compose several effects into a sequence
without writing Python or enumerating individual pixel keyframes.

The [effect library](../examples/effect-library/) provides a complete
fictional two-device configuration, four resting profiles, and twelve
ready-to-validate sequence files. The [Keystone example](../examples/keystone/)
also includes an optional ring-to-Aura Melt demo; no changes to the
production hardware map or existing sequences are needed.

## Common fields

Add an object to a sequence's optional `effects` array. All eleven types below
use these common fields. Existing `sparkle` objects retain their original
schema; `direct` remains the baseline zone/device effect.

| Field | Meaning |
| --- | --- |
| `type` | Effect name from the catalog below. |
| `group` | A logical zone with a known pixel layout. Its configured member order defines the effect's pixel order. |
| `targets` | Alternative to group: a nonempty ordered list of enabled whole-device or individual pixel addresses; aliases work. Never list the same physical light twice. |
| `start` | Required start time in seconds relative to the sequence. Nonnegative. |
| `duration` | Required positive duration in seconds. Start + duration must fit within the sequence. |
| `color` | Required RGB triplet or hex `#RRGGBB`. For Melt this is the settled/trailing color. |
| `intensity` | Optional opacity, 0–1, default 1. The effect blends over the current background (or preceding layer). |
| `reverse` | Optional boolean for chase, orbit, scanner, gradient, propagation and wave; reverses the ordered pixels, not the hardware map. |

Use exactly one of `group` and `targets`, except the multi-origin Melt format, which uses `devices` instead. All group effects require known SDK
pixel lengths and usable per-LED Direct support. Addresses follow the
[logical address guide](lighting-addresses.md), including explicit pixel order
or reversal configured for each device. An effects target list is independent
of the sequence's top-level `targets` object (direct overrides).

All effects are active from start inclusive until start + duration exclusive.
They normally reveal the underlying layer again when their window ends.
Holding Melt is the exception. For smooth scene transitions, coordinate the
background keyframes and final profile with the effect's end. Fractional
cycle counts are allowed; a new cycle starts when the preceding one ends.

## Effect catalog

| Type | Behavior | Additional fields (optional unless marked required) |
| --- | --- | --- |
| `center-out` | Color expands from the central pixel(s) toward both ends; already covered pixels stay lit during the window. | `softness` 0–1 (default .15): fraction of the sweep spent blending the front. |
| `ends-in` | Both outer ends light and expand inward to the center. | `softness` as above. |
| `chase` | Moving head with a smoothly fading tail. Pixels left behind return to the underlying color; the head jumps back to the start each cycle. | `width` positive pixels (default 3), `cycles` positive (default 1), `reverse`. |
| `orbit` | Moving highlight on a circular logical path, wrapping smoothly from last to first. | `width` positive pixels (default 3), `cycles` positive (default 1), `reverse`. |
| `breathing` | Entire selection brightens and dims together with a smooth cosine envelope. | `cycles` (default 1), `minimum` 0–1 (default 0), the lowest relative opacity. |
| `gradient` | Static smooth spatial blend between two colors. | `end_color` required, `reverse`. |
| `wave` | Traveling sinusoidal brightness or two-color wave across the selection. | `cycles` (default 1), `wavelength` positive pixels (default selection length), `minimum` 0–1 (default 0), optional `end_color`, `reverse`. Without end_color, blends over background. |
| `scanner` | Highlight sweeps from one end to the other and returns. | `width` positive pixels (default 3), `cycles` (default 1, one round trip), `reverse`. |
| `propagation` | A single smooth advancing front fills the selection in order. | `softness` 0–1 (default .15), `reverse`. |
| `pulse` | All selected pixels flash together with a smooth rise and fall followed by a rest. | `cycles` (default 1), `duty_cycle` >0–1 (default .35), the lit fraction of each cycle. |
| `melt` | Seeded, irregular advancing color fronts; single or multiple origins and sequential, parallel or staggered devices. | See below. |

For sweeps, softness 0 gives a sharp step; positive softness blends the new
color into the existing frame. Chase width is the trailing distance; Orbit
and Scanner width is the radius of the highlight. These are logical pixels,
not dimensions in centimeters. For a circular path, Orbit wraps the selected
list; it does not assert that the actual hardware forms a circle.

Example (sequence effects excerpt):

```json5
"effects": [
  {
    "type": "center-out", "targets": ["first-strip"],
    "start": 0, "duration": 4, "color": "#33AADD", "softness": 0.2
  },
  {
    "type": "scanner", "targets": ["second-strip"],
    "start": 4, "duration": 6, "color": "#FF3311",
    "width": 3, "cycles": 2
  }
]
```

## Melt: persistent color propagation

Melt is not a chase. In its original sequential configuration, it starts at one exact address, grows outward through
adjacent pixels in that device, then begins the next named device only after
every pixel in the previous device has been reached. Pixels already covered
by the front remain illuminated. The leading edge can be brighter, darker
or a different hue, then eases into the configured trailing color. Different
edge travel times and shades make the front organic rather than a uniform
sweep. Randomness is seeded and reproducible at a given frame rate; the path is independent of skipped frames. The leading edge introduces one new pixel at a time rather than entire groups of equally distant pixels.

```json5
{
  "type": "melt",
  "targets": ["first-strip", "second-strip"],
  "start_pixel": "first-strip.04",
  "entry_pixels": ["second-strip.03"],
  "start": 0,
  "duration": 10,
  "color": "#006414",
  "edge_color": "#6BFF30",
  "settle": 2,
  "randomness": 0.8,
  "variation": 0.12,
  "seed": 47,
  "hold": true
}
```

| Field | Meaning |
| --- | --- |
| `targets` | Required ordered list of distinct **whole enabled ARGB devices**. No logical-group or single-pixel entries. Put the starting device first. |
| `start_pixel` | Required one-based padded individual pixel address on the first listed device, using its primary name or alias. It lights in the exact edge color at the start. |
| `entry_pixels` | Optional list specifying a single entry pixel on any subsequent device. Defaults to that device's logical pixel 01. |
| `closed` | Optional list of target whole-device addresses whose first and last pixels should be adjacent, e.g. a physically verified ring. The default is an open strip. |
| `color` | Required trailing color, exact once settled at full intensity. |
| `edge_color` | Leading-edge color, defaults to color. |
| `settle` | Seconds for each newly reached pixel to ease from edge to trail. Positive and less than duration; defaults to duration / 4. |
| `randomness` | 0–1, default .5. Zero makes new-pixel arrival intervals uniform. Higher values produce more unequal rates. |
| `variation` | 0–1, default 0. Random per-pixel leading-edge brightness variation (clamped RGB); the original seed stays exact and the settled trail is uniform. |
| `seed` | Integer random seed, default 0. Change it for another reproducible pattern. |
| `hold` | Boolean, default false. With false, the overlay ends at its scheduled end. With true, the trail stays through the rest of the sequence; the final profile must match the actual composed terminal colors. Holding requires intensity 1. |

The total travel time is normalized so the last pixel is reached at
duration minus settle; by the end all pixels have converged to color.

Each pixel has a distinct arrival time, even when two directions reach
equally distant pixels. When the travel budget permits, arrivals are separated
by at least one frame at the configured FPS (with limited scheduling
headroom and room for irregular timing). At 30 FPS, for example, spreading
through 45 pixels requires at least 44 / 30 = 1.47 seconds of travel time,
plus the settle period, for one new pixel per ideal frame. Allow substantially
more time for a slow, organic-looking effect.

Sequence duration takes priority over frame pacing: if the travel budget is
shorter than (pixel count - 1) / FPS, arrivals are spread uniformly across the
available time and a warning is logged during playback. Hardware or scheduler
delays can also cause several individually scheduled arrivals to become visible
in the same rendered frame. The engine does not extend the animation or
attempt to replay missed frames. Previously reached pixels can settle in
parallel while exactly one new pixel enters the front at each arrival.

A new device starts only after the previous one is fully covered, although
the previous device's last pixels may still be settling. Within each device,
Melt propagates in both directions from its entry pixel using logical pixel
order; explicit closed rings wrap across their seam. Cross-device ordering
is defined solely by the list, never inferred from physical proximity.

With hold true, choose a matching final profile to keep the assimilated
color after playback, until another profile, sequence, or scheduled
transition takes over. This is not a permanent override of the day/night
schedule. With hold false, the effect is temporary, and at its end the lower
layers become visible again. The two example sequences demonstrate both
behaviors. To retain color on only a subset of a logical zone, put direct
device/pixel colors in the **final profile**, not in the sequence's
top-level targets, which would mask the animation during playback.

### Multi-origin and multi-device Melt

Use the new `devices` array instead of the original `targets`, `start_pixel`,
`entry_pixels` and `closed` fields. The original format remains supported
unchanged, including its global sequential arrival spacing.

```json5
{
  "type": "melt",
  "propagation": "staggered",
  "start": 0,
  "duration": 16,
  "leading_color": "#58E82A",
  "trailing_color": "#004D05",
  "settle_duration": 2,
  "randomness": 0.5,
  "persist": true,
  "devices": [
    {
      "address": "wraith-ring.argb",
      "start_pixels": [3, 11],
      "closed_loop": true
    },
    {
      "address": "aura00.argb",
      "start_pixels": ["aura00.argb.05", "aura00.argb.24"],
      "delay": 2,
      "speed": 0.8,
      "randomness": 0.7
    }
  ]
}
```

| Propagation | Timing |
| --- | --- |
| `sequential` (default) | Process devices in list order; the next starts only after the previous is fully covered. Its delay adds a gap before that device. Earlier trailing pixels may still settle. |
| `parallel` | The first origin on each device starts together. Devices progress independently and may finish at different times. Delays must be zero; use staggered for delayed starts. |
| `staggered` | Each device begins at its own delay measured from effect start. Different devices may overlap. |
| `routed` | Follow explicit device handoffs; stop, chain, branch or converge without assuming hardware adjacency. |

Device objects require a unique enabled whole ARGB `address` (aliases are
accepted). The following fields override or supplement the effect defaults:

| Device field | Meaning |
| --- | --- |
| `start_pixel` / `start_pixels` | One origin or a nonempty list of distinct origins on this device. Use one-based integers or full padded pixel addresses. Default: pixel 1. Specify only one form. |
| `closed_loop` | Boolean; first and last logical pixels are neighbors. Only enable on an intentionally circular path. |
| `delay` | Nonnegative seconds; mode-specific as above. Default 0. |
| `speed` | Positive relative propagation speed, default 1. Higher values receive less travel time per pixel. Timings are normalized to the fixed effect duration and are limited by frame-spacing requirements. |
| `randomness`, `variation`, `seed` | Override the default front irregularity, leading-edge brightness variation and random seed. Default device seed is the global seed plus its zero-based list position. |
| `edge_color` / `leading_color` | Override the leading-edge RGB. |
| `color` / `trailing_color` | Override the settled RGB. |
| `settle` / `settle_duration` | Override the positive settling time in seconds. |
| `intensity` | Override overlay opacity (0–1). Holding Melt requires every device to have intensity 1. |

At effect level, `effect: "melt"` is accepted as an alias for `type: "melt"`;
`leading_color`, `trailing_color`, `settle_duration` and `persist` alias
`edge_color`, `color`, `settle` and `hold`. Do not specify both spellings
of a field. The default start is zero for the new format. A global trailing
color is required; the other defaults are identical to the legacy format.
Persistence is configured for the whole effect, not individual devices.

Multiple origins on one device create independent advancing fronts on the
same logical path. The first origin is introduced at the start, with other
origins introduced one pixel at a time in the supplied order, rather than
lighting all seeds in a single frame. Multi-source shortest paths compute
each pixel's earliest arrival only once; colliding fronts never restart its
settle transition. Within each device, subsequent arrivals are distinct and
paced by the configured frame rate when the device's travel budget permits.
Parallel and staggered devices may each introduce one new pixel in the same
frame. Sequential devices also serialize arrivals across device boundaries.

Sequential timing reserves the sum of delays and longest settling period
before allocating the remaining travel budget. Parallel and staggered timing
normalizes relative device speeds against their individual delay and settle
deadlines; every device completes by the effect end. Impossible delay/settle
combinations fail validation rather than silently dropping a device. A short
travel budget or skipped hardware frames may still reveal multiple pixels in
a frame: the fixed sequence duration always takes priority.

Five optional demonstration sequences in both the Keystone and effect-library
example sets exercise the modes and palettes:

| Filename | Mode | Final behavior |
| --- | --- | --- |
| `melt-assimilation.json` | Parallel, green, multiple origins | Hold |
| `melt-lava.json` | Staggered, amber/red | Temporary; returns to Day |
| `melt-glaciation.json` | Parallel, ice blue with per-device palette and settle overrides | Hold |
| `melt-reclamation.json` | Staggered, blue over an assimilated green background | Hold |
| `melt-liquid-gold.json` | Sequential, warm gold | Hold |

The Keystone demonstrations use the Wraith ring and selected Aura SDK
channels, not pending physical strip or DIMM names. Their physical visibility
and refresh rate still require on-device verification. Copy the matching
profiles with the sequences; see the [examples guide](../examples/README.md).

### Routed Melt: device boundaries and handoffs

Set `"propagation": "routed"` to opt into explicit propagation paths. The
legacy sequential, parallel and staggered modes are unchanged; route-specific
fields in those modes are rejected instead of silently ignored.

```json5
"devices": [
  {
    "address": "wraith-ring.argb",
    "start_pixels": [5, 11],
    "closed_loop": true,
    "root": true,
    "spread": "branch",
    "spread_to": ["aura00.argb", "aura01.argb"],
    "handoff": { "when": "pixel", "pixel": 15, "delay": 0.15 }
  },
  {
    "address": "aura00.argb",
    "start_pixel": 10,
    "spread": "stop"
  },
  {
    "address": "aura01.argb",
    "start_pixel": 21,
    "spread": "stop"
  }
]
```

| Device field | Meaning |
| --- | --- |
| `root` | Boolean. First listed device defaults to true, others false. A true root can start independently at its own `delay`. |
| `spread` | `stop` (default) ends the route at this device; `next` passes to the next listed device; `branch` starts two or more listed destinations. |
| `spread_to` | List of enabled whole-device names/aliases in this Melt. Required for branch, optional single destination for next, forbidden for stop. |
| `handoff.when` | `covered` (default) after all source pixels arrive; `settled` after the complete source settle window; `pixel` upon arrival at a designated source pixel. |
| `handoff.pixel` | Required only for pixel handoffs; one-based integer or source pixel address. |
| `handoff.delay` | Additional nonnegative seconds after the source trigger. Destination's own `delay` is then added once. |

Devices with no path from any root do not receive Melt samples, isolation
or completion flash. They continue to follow their normal zone/target tracks.
Explicit independent roots allow separate chains. A destination with multiple
incoming paths starts at its earliest trigger; later handoffs cannot restart
the device. Cycles, self-links, duplicate/unknown/disabled destinations,
invalid source pixels and impossible timing are rejected.

Routed timing scales relative travel times against the propagation deadline;
explicit delays and settle windows stay exact. Each device retains its own
multi-origin order, logical pixel orientation, palette and decay. Arrivals
within a device are individually paced whenever the time budget permits.
A handoff can overlap two devices, and different branches can introduce
pixels in the same frame. A short deadline may require denser arrivals.
No physical inter-device connections are inferred. Example:
`melt-routed-flash.json` in each demo kit.

### Completion energy flash

Melt can optionally append a synchronized energy pulse after its propagation
and settle window. It flashes only reached Melt pixels; a stopped or
unreachable device is not implicitly lit. The flash is disabled by default,
and it never resets individual arrival clocks or alters persistent colors.

```json5
"completion_flash": {
  "enabled": true,
  "color": "#58E82A", // omit to inherit each device's exact nominal leading color
  "rise": 0.10,
  "hold": 0.10,
  "fall": 0.30,
  "transition": "smooth",
  "repetitions": 1,
  "timing": "extend_duration"
}
```

| Field | Meaning / default |
| --- | --- |
| `enabled` | Boolean, false. |
| `color` | RGB or hex; omitted inherits the per-device leading color without random variation. |
| `rise` | Positive seconds, 0.10. |
| `hold` | Nonnegative seconds, 0.10. |
| `fall` | Positive seconds, 0.30. |
| `transition` | smooth (default), linear, exponential or immediate. |
| `repetitions` | Positive integer, 1. |
| `timing` | within_duration (default) or extend_duration. |

A cycle defaults to exactly 0.50 seconds. The total flash budget is
`(rise + hold + fall) * repetitions`. It starts from each pixel's settled
color, rises to the flash color, holds and returns to its settled color.
For `within_duration`, travel and settling fit into the authored effect
duration minus the flash budget; validation rejects impossible timing.
For `extend_duration`, the effect retains its authored propagation and
settle window and the flash extends its end. The engine reports and runs
the maximum of the authored sequence duration and any extended effect end;
other tracks hold their last keyframe after the authored deadline. Thus
an eight-second Melt ending at sequence end plays for 8.50 seconds.
A flash on an earlier effect may fit into an already longer sequence.
Holding Melt persists at its exact settled color after the flash; temporary
Melt releases its overlay at the end as usual. The normal opacity and
precedence rules apply (use isolation to reject conflicting overrides).
Actual hardware frame drops can shorten the visible peak; duration takes
priority.

### Multi-stage energy trails

A Melt can optionally specify an arbitrary nonempty `trail` array. The first
stage defines the initial leading-edge color, intermediate stages define a
series of decaying energy states, and the last stage supplies the exact final
settled color. Without a trail, the existing two-color cosine decay is
unchanged.

```json5
"trail": [
  {"color": "#D2FFA0", "pixels": 1},
  {"color": "#24C841", "pixels": 3, "hold": 2, "transition": "smooth"},
  {"color": "#004112", "pixels": 7, "transition": "smooth"}
]
```

This holds the bright leading color for one arrival interval, transitions to
the intermediate green across three intervals, holds that green for two more
intervals, and transitions to the final dark green across seven intervals.
The final color remains after the last stage if the effect is persistent.

| Stage field | Meaning |
| --- | --- |
| `color` | Required RGB triplet or hex color at the end of the stage. |
| `pixels` | Positive integer arrival-width, including a transition for all stages after the first. |
| `seconds` | Positive finite duration in seconds, alternative to pixels. |
| `hold` | Optional additional hold at the stage's target color, in the same units as its width. Nonnegative; integer for pixel trails. Default 0. |
| `transition` | `linear`, `smooth` (cosine ease, default after first), `exponential` (normalized fast initial change), or `immediate` (jump at start of stage, then hold). First stage always holds, with immediate as its only valid transition. |

All stages within one trail use the same unit; each device can use a
different unit. The following timed trail is an alternative:

```json5
"trail": [
  {"color": "#FFD05A", "seconds": 0.15},
  {"color": "#FF7518", "seconds": 0.45, "hold": 0.55, "transition": "smooth"},
  {"color": "#B52100", "seconds": 0.85, "transition": "exponential"}
]
```

**Pixel mode:** Widths measure subsequent individual arrivals on the same
device, rather than absolute physical distance or SDK updates. A continuous
arrival rank is interpolated between the precomputed arrival times, so
random rates and frame skipping do not change the planned decay. Parallel
devices maintain separate ranks. Multiple fronts on one device share its
rank; a pixel receives the color program only on its first arrival.
After the device's last arrival, virtual arrival progress continues for the
reserved `settle` time, enough for the final reached pixel to finish the
entire trail. This avoids frozen partially cooled pixels when fronts collide
or reach the end of a strip.

**Time mode:** Each new pixel follows the timeline of stage widths and holds
independently from its first arrival. The reserved settling budget is the
greater of the configured `settle` and the sum of the stage durations and
holds. The renderer shortens the propagation window instead of extending
the overall effect. A trail that cannot fit within the effect and device
delays is rejected. In either mode, the configured sequence duration
takes priority over frame pacing; missed frames are not replayed.

The global trail supplies default edge and final colors, so `color` and
`edge_color` are optional when it is present. If explicitly specified
alongside an explicit trail, their values must match its first and last
colors. A device can replace the entire trail with its own list (and use
either time or pixel units), or override the endpoints of an inherited trail
using its existing color fields; intermediate stages remain unchanged.
A one-stage trail is a constant color and cannot have different endpoints.
Leading-edge variation applies only to the initial stage of multi-stage
trails; intermediate and final colors are exact. A holding effect still
requires full intensity and a matching composed final profile. Temporary
effects reveal the underlying layers at their configured end.

All five themed demonstrations now use energy trails. Assimilation and
Reclamation demonstrate pixel-based stages; Lava, Liquid Gold and Glaciation
demonstrate timed stages, including different transition curves.
Glaciation also replaces one device's timed trail with a pixel-based
trail. Existing legacy Melt samples are unchanged.

## Composition and validation

From lowest to highest precedence:

1. Baseline zone RGB keyframe.
2. Legacy sparkle overlay, if active.
3. Procedural effects in the order listed (later overlapping samples blend
   over earlier samples).
4. Direct whole-device sequence target tracks.
5. Direct individual-pixel sequence target tracks.

### Isolated Melt: no premature zone-wide illumination

Set `"isolate": true` on a Melt effect to reserve its reachable physical pixel locations
from sequence time zero. Before their first arrival they retain their zone's
time-zero keyframe color (not the live hardware color). After arrival they
use that same fixed background for blending, and an opaque holding Melt
keeps its exact settled colors. Other pixels in the same zone still follow
the normal keyframes. A delayed device remains at its initial color until
its own arrivals; a temporary Melt releases its reservation at its end.

Isolation rejects any overlapping direct target, sparkle zone or other
procedural effect in the same sequence, including aliases mapping to the
same SDK LED. Use disjoint device/pixel tracks for independent transitions.
The restriction covers the entire sequence, even disjoint time windows.
This prevents accidental masking or relighting without changing the
existing precedence contract for non-isolated effects. The default is
`false` for backward compatibility. Multi-origin arrival times and energy
trail clocks are unchanged, including the fixed duration deadline.

An animated zone track can otherwise make not-yet-reached pixels briefly
appear assimilated before the real front arrives. This is distinct from
a pixel actually receiving a second arrival; the shortest-path scheduler
assigns exactly one arrival per pixel. If apparent repeats remain with
isolation, verify the physical strip length and SDK-to-physical pixel
mapping before changing the timing algorithm.

All samples for a frame are composed before hardware writes; direct
overrides retain their existing priority. Unknown fields, invalid timing
and colors, overlapping target addresses, unknown/disabled addresses and
unsized zones fail offline validation. Holding Melt's composed terminal
frame must match the final profile, including direct device/pixel colors.
For sequences without a holding effect, the existing terminal keyframe
and direct-target checks remain unchanged. Existing profile schemas,
schedules, sparkle behavior and legacy mappings are supported.

Run `meridian-lighting validate` in a staging checkout before hardware use.
The examples have fictitious or reference SDK maps; they do not verify
physical orientation, actual illuminated strip lengths, the Wraith logo,
or pending DIMM/case-strip assignments. No Hue/network lighting support
is included. Verify on real hardware before accepting or deploying.

### Keystone: repeat the eight-second staging test

From the existing **staging** checkout containing the locally tuned full
`rapid-assimilation` sequence and its associated profile and engine.json:

```sh
.venv/bin/python examples/keystone/staging/prepare_rapid_assimilation.py
.venv/bin/python -m unittest discover -s tests
.venv/bin/python src/engine.py validate
```

The helper validates all twelve configured Melt targets (including the
four enabled DIMM endpoints, Aura indices 00–04 and motherboard ARGB),
the eight-second duration and full dark-green final profile. It writes
`sequences/rapid-assimilation-continuous.json` without modifying the
original scene, profile, private mapping, or per-device origins and
speeds. Use `--variant flash` to create
`rapid-assimilation-flash.json` (eight-second original propagation plus
0.50-second pulse), or `--variant routed` to create
`rapid-assimilation-routed.json` (an eight-second logical chain/branch
demo plus the same pulse). The routed variant changes the propagation mode
and handoffs intentionally but keeps all local device origins, speeds and
palette values. Both take 8.50 seconds and retain the original final profile.

For a finishing statement with conventional (non-addressable) RGB bars,
append `--statement-bars` to either the flash or routed variant command.
This creates separate `rapid-assimilation-flash-statement` and
`rapid-assimilation-routed-statement` scenes. The two conventional
motherboard RGB endpoints stay black until the flash begins at 8.00s,
rise to the shared flash color by 8.10s, hold through 8.20s, then follow
the same smooth fall as the ARGB Melt to `#000800` at 8.50s.
The scene's authored duration includes the flash so its direct-target
keyframes can cover the full interval; Melt still propagates for eight
seconds. All other zone tracks and Melt targets remain unchanged.
The original demo files are preserved.
It refuses to overwrite a different existing file. The original
zone tracks are retained for the six non-Melt SDK positions, while the
Melt pixels are isolated. No physical DIMM ordering, strip length or
additional Aura channel is inferred or enabled.

### Routed-core staging variant

Use `--variant routed-core` (statement bars are automatically included)
to create the separate `rapid-assimilation-routed-core.json` scene.
The original routed statement is not modified. This version uses the same
origins, palette, trails, seeds, eight-second Melt and half-second flash,
but tunes relative speeds and early, one-based pixel handoffs. The ring
starts first, then DIMM 01 branches to the memory chain, fan and Aura
chain. Each handoff starts the destination before its source is fully
covered. Delays align the starts while the independent fronts continue.

The helper compiles the actual local scene and prints first arrival, last
arrival (coverage), and final settling deadline in seconds for each
device. On the 216-pixel reference fixture with a one-second settle tail:

| Device | Starts | Covered | Settled |
| --- | ---: | ---: | ---: |
| CPU ring | 0.00 | 6.80 | 7.80 |
| DIMM 01 | 0.80 | 6.25 | 7.25 |
| DIMM 02 | 1.30 | 6.45 | 7.45 |
| DIMM 03 | 1.80 | 6.65 | 7.65 |
| DIMM 04 | 2.25 | 7.00 | 8.00 |
| Fan | 1.45 | 1.45 | 2.45 |
| Aura 00 | 1.55 | 3.20 | 4.20 |
| Aura 01 | 2.20 | 3.80 | 4.80 |
| Aura 02 | 2.85 | 4.40 | 5.40 |
| Aura 03 | 3.50 | 5.00 | 6.00 |
| Aura 04 | 4.15 | 5.45 | 6.45 |
| Case/motherboard ARGB | 4.80 | 5.95 | 6.95 |

All five core devices must be covered and settled after every peripheral.
Incompatible local settle windows or missed deadlines are rejected instead
of changing the palette. The table is a compiled reference, not measured
hardware latency; local pixel counts and frame rate determine whether
individual arrivals can be rendered on separate frames. Fixed duration
retains priority. The RGB bars remain dark until 8.00s, and the common
flash peaks at 8.10s, holds to 8.20s, and settles at 8.50s.

```sh
.venv/bin/python examples/keystone/staging/prepare_rapid_assimilation.py --variant routed-core
.venv/bin/python src/engine.py validate
```

### Collective Spectrum staging variant

`--variant collective-spectrum` creates a separate
`sequences/rapid-assimilation-collective-spectrum.json` and matching
`profiles/rapid-assimilation-collective-spectrum.json`. It uses the exact
routed-core arrival schedule, device routes, random seeds, and eight-second
Melt plus half-second statement flash. Existing files are unchanged.

| Role | RGB hex |
| --- | --- |
| Collective Surge (flash) | `#D2E65C` |
| Assimilation Front | `#A4C832` |
| Nanoprobe Energy | `#698C20` |
| Residual Energy | `#30440C` |
| Collective Ambient | `#142006` |
| Assimilated (settled) | `#040800` |

The existing initial blue/black backgrounds, timing, and random leading-edge
variation are retained. Three-stage trails are expanded by splitting the
last decay (or the preceding stage if the last pixel stage is only one
pixel), retaining the original total pixel/time budget and holds. Existing
four-or-more-stage trails are recolored in place. Per-device trail and
color overrides are recolored too. Low-energy green zone/direct keyframes
use the ambient color when present; other green transitions use the new
front, intermediate, or residual color according to their original green
intensity. Non-green transition colors are retained. The separate final
profile sets every zone to the dark olive settled color. Both RGB bars stay
black until 8.00s and then use the new flash and rest colors. No hardware
mapping or renderer changes are made.

```sh
.venv/bin/python examples/keystone/staging/prepare_rapid_assimilation.py --variant collective-spectrum
.venv/bin/python src/engine.py validate
```

The same foreground test below can be used with
`rapid-assimilation-collective-spectrum`. Compare against
`rapid-assimilation-routed-core` without changing either profile.

For a hardware test, stop the production Meridian Lighting service
temporarily to avoid two writers, leave OpenRGB running, run the staging
engine in the foreground, and restore the service afterward:

```sh
(
  set -e
  trap 'sudo systemctl start meridian-lighting.service' EXIT
  sudo systemctl stop meridian-lighting.service
  .venv/bin/python src/engine.py test rapid-assimilation-continuous
  sleep 4
)
```

This is a staging test only, not an installation or deployment.
