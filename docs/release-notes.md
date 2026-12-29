# Release notes

## v0.1.3 — release candidate

First public-facing preparation of the independent Meridian Lighting Engine project.

- Preserve the original Blue Horizon and Dark Horizon animation data and steady-state profiles.
- Provide a sanitized configuration template, pinned dependencies, portable service templates and the CLI launcher.
- Reject malformed engine settings, unsupported schedule shapes, non-finite timing values, duplicate JSON5 keys and invalid effect limits.
- Validate action references and destination profiles before service startup.
- Reject malformed local command framing and invalid command arguments.
- Include offline unit tests, mocked SDK playback and a Unix socket integration test.

Verification: 10 passed and 1 skipped (Unix socket creation blocked in the review environment). Syntax checks, configuration validation and CLI discovery succeed with the pinned dependencies under Python 3.12. The original hardware behavior was observed on the prior v0.1.2 implementation. This candidate has not yet been installed on Keystone; no production service or hardware configuration was changed.

No software license has been declared for the personal repository.

## v0.1.2 — Keystone development baseline

Configuration-driven lighting engine running as a persistent systemd service on the reference host. Includes profiles, blue and red horizon sequences, per-zone sparkles, day/night scheduling, JSON5 support and paged CLI help.
