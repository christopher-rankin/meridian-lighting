# Release notes

## Procedural lighting effects — draft

- Add eleven hardware-independent sequence effects: center-out, ends-in,
  chase, orbit, breathing, gradient, wave, scanner, propagation, pulse and Melt.
- Melt supports an exact start pixel, ordered ARGB devices, reproducible
  variable front speed and color, optional closed ring paths, and a temporary
  or holding overlay with final-profile validation. Stagger distinct pixel
  arrivals by at least one configured frame when the travel budget allows,
  while preserving the requested sequence duration if frames are skipped.
- Add multi-origin Melt with sequential, parallel and staggered device timing, relative speed, per-device palettes and settling, and collision-safe fronts. Include five themed demos for both the effect-library and Keystone SDK example sets.
- Add arbitrary multi-stage energy trails to Melt, with pixel-arrival or time-based decay, hold widths, four transition curves, and per-device overrides. Preserve the fixed deadline and exact final profile; update all five themed demos.
- Add opt-in Melt pixel isolation to prevent zone-wide pre-illumination
  and reject conflicting pixel layers. Preserve legacy composition and
  arrival/trail timing. Add a non-destructive eight-second Keystone
  staging scene helper and full-frame regression tests.
- Add routed Melt boundaries, pixel/coverage/settled handoff triggers, independent roots, branches and collision-safe convergence. Add configurable half-second completion flash with within-duration/extension timing, standalone demos and Keystone staging variants.
- Add optional Rapid Assimilation statement-bar staging variants: conventional motherboard RGB endpoints remain dark until the synchronized completion flash, without changing any Melt timings or palettes.
- Add a standalone effect-library example set and optional Keystone SDK demo.
- Preserve legacy sparkle, direct targets, existing sequences, configuration
  and schedule behavior. No physical mapping or production deployment changes.
- Hardware acceptance testing remains pending. See
  [procedural effects](procedural-effects.md).

## Configurable addressing update — December 31, 2026

- Add configurable controllers, logical zones, device names and aliases,
  one-based pixel addressing, ordered pixel maps, disabled endpoints,
  SDK capability validation, and deterministic address-level overrides.
- Preserve legacy hardware configuration support and the day/night schedule.
- Provide standalone Keystone and generic-strip example sets, including an
  optional Assimilated profile and sequence.
- Isolate baseline tests from installed custom scenes while retaining strict
  runtime validation of all installed profiles and sequences.

Verification: 25 passed and 1 skipped in the Python 3.12 review environment
(the skipped Unix socket test requires host socket access). All 25 tests
on the preceding revision passed under Python 3.14.4 on Keystone. The
operator demonstrated Blue Horizon, independent fan/ring and ring pixel
control, and Assimilated. The Wraith logo remains physically unresponsive
to tested color/off commands despite its SDK mapping. Six endpoints remain
disabled until their hardware assignments are verified. See
[Keystone mapping](keystone-mapping.md). Production daemon verification is
a separate deployment step.

## v0.1.3 — release candidate

First public-facing preparation of the independent Meridian Lighting Engine project.

- Preserve the original Blue Horizon and Dark Horizon animation data and steady-state profiles.
- Provide a sanitized configuration template, pinned dependencies, portable service templates and the CLI launcher.
- Reject malformed engine settings, unsupported schedule shapes, non-finite timing values, duplicate JSON5 keys and invalid effect limits.
- Validate action references and destination profiles before service startup.
- Reject malformed local command framing and invalid command arguments.
- Include offline unit tests, mocked SDK playback and a Unix socket integration test.

Verification: 10 passed and 1 skipped (Unix socket creation blocked in the review environment). Syntax checks, configuration validation and CLI discovery succeed with the pinned dependencies under Python 3.12. The original hardware behavior was observed on the prior v0.1.2 implementation. This candidate has not yet been installed on Keystone; no production service or hardware configuration was changed.

The repository subsequently adopted [GPLv3](../LICENSE).

## v0.1.2 — Keystone development baseline

Configuration-driven lighting engine running as a persistent systemd service on the reference host. Includes profiles, blue and red horizon sequences, per-zone sparkles, day/night scheduling, JSON5 support and paged CLI help.
