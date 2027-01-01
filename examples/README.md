# Meridian Lighting example configurations

These are self-contained example sets, deliberately separate from the default
configuration and installed profiles/sequences. They are not activated automatically.

| Folder | Purpose |
| --- | --- |
| [keystone](keystone/) | Sanitized reference hardware map, existing baseline profiles and sequences, and an additional green Assimilated profile/sequence demonstrating coordinated device and pixel keyframes, an alias, and sparkle. |
| [effect-library](effect-library/) | Fictional two-controller kit with one sample for every new procedural effect plus temporary and persistent Melt demonstrations. |
| [generic-strip](generic-strip/) | Fictional two-zone controller example demonstrating configurable naming, individual pixels, aliases, reversed order, a disabled endpoint, whole-device overrides, and a center-out pixel sequence. |

Each set uses the same layout: `config/engine.example.json`, `profiles/`
and `sequences/`. Runtime engine configuration remains private and is never
committed. Do not copy these examples over a working installation without
backing it up and verifying hardware identifiers, SDK zone sizes, wiring,
physical pixel order, and electrical limits.

## Validate examples offline

From the repository root, after installing the pinned requirements:

```bash
python -m unittest discover -s tests -p test_examples.py -v
```

This validates every profile, sequence, address and schedule in all example
sets without connecting to OpenRGB or changing the active configuration.

## Keystone example

The reference config intentionally retains the pending DIMM slot names,
Aura channel 5 and physical case-strip endpoint as disabled. The existing raw
DIMM groups still operate. Local serials remain placeholders. The sample
introduces the alias `cpu.ring` for `wraith-ring.argb` and demonstrates
`cpu.ring.01` through `cpu.ring.15` without guessing physical orientation.

The 24-second `assimilated` sequence starts from black, lights the first
motherboard SDK LED, animates the ring in logical pixel order, lights both
memory groups, and spreads illumination from the center of Aura SDK channel
0. It settles into a subdued green `assimilated` profile. Aura channel 0
is not assumed to be the factory case strip. This original example retains its explicit center-out keyframes for compatibility. The optional `melt-demo` profile and sequence demonstrate procedural Melt from the Wraith ring to Aura SDK channel 0, without claiming a physical strip identity. Room/Hue lighting is
not supported by this release. The normal day/night schedule is unchanged.

## Generic-strip example

The fictitious controller has eight ARGB pixels and one separately controlled
LED. Replace its selector and verify SDK zone sizes before any hardware use.
The names `case.argb` and `the-q-continuum-case.light-strip` identify the same
endpoint, and their pixel suffixes work identically. The strip is reversed;
logical .01 resolves to the last physical SDK pixel. The spare endpoint is
disabled, with no guessed wiring. The six-second `pixel-sweep` sequence
illustrates center-out keyframes and a gold pixel 02 override atop a blue
device color. Day and Night Watch use steady profiles; the sample sequence
is not scheduled automatically.

## Procedural effect library

The two hypothetical controllers expose 8 and 5 ARGB pixels. The second
device uses reversed logical pixel order. Twelve sequences illustrate
center-out, ends-in, chase, orbit, breathing, gradient, wave, scanner,
propagation, pulse, and both Melt persistence options. Melt starts at
`first-strip.04`, fills that device, then starts at `second-strip.03`.
The holding example settles into the green Assimilated profile; the
temporary one returns to Day. See the [effect reference](../docs/procedural-effects.md).
These scenes are not scheduled or installed automatically.

## Adapting a sample

Work in a separate development or staging checkout. Choose one set, copy its
engine template to that checkout's `config/engine.json`, and copy the matching
profiles and sequences into their respective runtime directories (remove
incompatible files from the staging copy only). Customize identifiers, counts,
and pending endpoints; then run `meridian-lighting validate` before any
controlled hardware test. Do not use fictitious mappings on a real controller.

See [lighting addresses](../docs/lighting-addresses.md) and
[zone configuration](../docs/zone-configuration.md) for the full schema.

## Multi-origin Melt demonstrations

Both the Keystone and effect-library kits include `melt-assimilation`,
`melt-lava`, `melt-glaciation`, `melt-reclamation` and `melt-liquid-gold`.
Four include matching holding profiles; Lava returns to the existing Day
profile. No demo is scheduled automatically. See the
[procedural effects guide](../docs/procedural-effects.md#multi-origin-and-multi-device-melt)
for timing, per-device parameters and persistence. The Keystone samples use
the known SDK ring and Aura 00/01 addresses; a connected physical strip on
either channel is not assumed.

Both kits also contain `melt-routed-flash`, which demonstrates explicit handoffs and a half-second completion flash without changing the original demos.

All five themed demos now include multi-stage energy trails. Glaciation mixes
time and pixel-based trails on separate devices; Lava demonstrates timed
exponential cooling, and Reclamation uses a pixel-width decay.

### Keystone Rapid Assimilation staging variant

The `keystone/staging/prepare_rapid_assimilation.py` helper creates an
isolated copy of an existing locally tuned eight-second full-system scene.
Use `--variant flash` for the original propagation followed by a 0.50s flash,
or `--variant routed` for explicit device chains/branches followed by the
same flash. The new variants each run for 8.50 seconds.
Add `--statement-bars` to either to generate a separate scene with the
two conventional motherboard RGB headers dark until the completion flash,
then synchronized with its peak and fade.
It needs the staging checkout's actual mapping and scene; it deliberately
does not enable pending hardware in the sanitized example. See the
[procedural effects guide](../docs/procedural-effects.md#keystone-repeat-the-eight-second-staging-test).
