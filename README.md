# Meridian Lighting Engine

**Configuration-driven RGB lighting orchestration for Linux.**

Current release candidate: **v0.1.3**, with configurable controller, zone, device and pixel addressing.

Meridian Lighting Engine turns a server's RGB lighting into an intentional part of its identity. Instead of relying on static colors or the built-in effects of individual RGB controllers, it coordinates memory modules, cooling hardware, motherboard lighting and addressable LED strips on a shared animation timeline.

Originally developed for **Keystone**, the media server in the Meridian Systems environment, the project brings together Linux service administration, software engineering and creative lighting design. Its visual language draws inspiration from science-fiction spacecraft: controlled power-up sequences, deep blue operational lighting, a starfield emerging along a dark horizon, and a subdued red night watch.

The goal is to make lighting sequences **data, not code**. New sequences using the supported animation primitives can be created by defining colors, timing and effects in configuration files, without rewriting the engine.

## Contents

- [Features](#features)
- [Lighting sequences and profiles](#lighting-sequences-and-profiles)
- [Architecture](#architecture)
- [Keystone controller and zone map](docs/keystone-mapping.md)
- [Device names, aliases and pixel addressing](docs/lighting-addresses.md)
- [Repository structure](#repository-structure)
- [Installation](#installation)
- [Command-line reference](#command-line-reference)
- [Configuration and sequence authoring](#configuration-and-sequence-authoring)
- [Scheduling](#scheduling)
- [systemd deployment](#systemd-deployment)
- [Troubleshooting](#troubleshooting)
- [Validation and limitations](#validation-and-limitations)
- [Roadmap](#roadmap)

## Features

| Capability | Description |
| --- | --- |
| Configuration-driven animation | Define sequences, profiles and schedules in JSON5 documents. |
| Smooth transitions | Cosine-eased RGB interpolation between timed keyframes. |
| Configurable lighting addresses | User-defined device names, aliases and one-based ARGB pixel addresses; direct device and pixel overrides. |
| Configurable logical lighting zones | Assign entire controllers, individual SDK zones or selected LEDs to user-defined, non-overlapping logical zones. Each zone declares a baseline effect. |
| Addressable pixel effects | Twelve timed procedural effects (including sparkle), independently addressed pixels and ordered multi-device Melt propagation. |
| Reverse starfield | Use darker sparkles against an illuminated background, fading into darkness. |
| Persistent OpenRGB connection | Communicate with a local OpenRGB SDK server rather than repeatedly discovering hardware and launching the OpenRGB executable. |
| Hardware identity checks | Match controllers using names and, where appropriate, serial numbers or SMBus addresses instead of relying on discovery order alone. |
| Day/night automation | Select startup and transition behavior according to a configurable local-time schedule. |
| Linux service integration | Run as a persistent systemd-managed daemon with local command-line control and journal logging. |
| Development workflow | Validate configuration and run direct hardware tests before deploying a sequence. |
| Discoverable CLI | List available sequences and display help with dynamically discovered sequence/profile names; help is paged when an interactive terminal and `less` are available. |

## Lighting sequences and profiles

### Blue Horizon

A cinematic cold-start sequence that establishes the daytime operational profile.

1. Begin in darkness.
2. The CPU cooler illuminates to a brilliant ice-blue peak, then settles to its operational color.
3. The outer memory modules activate, followed by the inner modules, with overlapping animations.
4. LED strips sparkle like a field of stars against a black background.
5. The background gradually becomes a faint blue horizon; each sparkle returns to the evolving background rather than an unrelated color.
6. The established day profile remains illuminated.

### Dark Horizon

A transition into Night Watch.

1. Existing blue and cyan lighting smoothly transitions to red.
2. Memory illumination fades first; the cooler begins its fade halfway through the memory fade.
3. The ambient strips display a reverse starfield: dark, sparkling pixels against a red field that gradually fades to black.
4. The cooler and memory crossfade from darkness to a faint red glow.
5. The ambient strips and motherboard remain dark throughout Night Watch.

Both sequences have a 16-second baseline duration. Timing and color values can be tuned independently in their configuration files.

### Steady-state profiles

| Profile | Cooler | Outer memory | Inner memory | Ambient strips | Motherboard |
| --- | --- | --- | --- | --- | --- |
| `day` | Muted ice blue | Subdued blue | Deep blue | Faint blue | Off |
| `night-watch` | Faint red | Dim red | Very dim red | Off | Off |
| `blackout` | Off | Off | Off | Off | Off |

A profile specifies the resting colors. A sequence defines the animated journey to a final profile.

## Architecture

The engine separates command handling, configuration, scheduling, animation and hardware communication into logical responsibilities. In the current implementation these responsibilities reside in the Python engine, rather than separate microservices.

```mermaid
flowchart TD
    Operator["Operator / terminal"] --> CLI["meridian-lighting CLI"]
    CLI -->|"Local JSON command"| Socket["Unix domain socket"]
    Socket --> Engine["Lighting engine daemon"]

    Config["config/engine.json"] --> Engine
    Profiles["profiles/*.json"] --> Engine
    Sequences["sequences/*.json"] --> Engine

    Clock["Local system clock"] --> Scheduler["Day/night scheduler"]
    Scheduler --> Engine

    Engine --> Timeline["Shared keyframe timeline"]
    Timeline --> Renderer["Frame renderer"]
    Effects["Pixel effects: procedural library"] --> Renderer
    Engine --> Effects
    Renderer --> Mapping["Validated hardware groups and zones"]
    Mapping --> SDK["OpenRGB Python SDK client"]
    SDK -->|"TCP localhost:6742"| RGB["OpenRGB SDK server"]

    RGB --> Cooler["CPU cooler"]
    RGB --> Memory["Outer and inner DIMMs"]
    RGB --> Strips["Addressable LED strips"]
    RGB --> Board["Motherboard lighting"]

    Systemd["systemd"] -.->|"Manages"| Engine
    Systemd -.->|"Manages"| RGB
    Engine --> Journal["systemd journal"]
```

**Rendering model:** the engine evaluates each track against a shared monotonic clock. Colors are interpolated between keyframes, procedural effects are composited onto the current background, and changed colors are sent to OpenRGB. The configured 30 FPS is a target, not a guarantee of physical controller refresh rate. Overdue frames may be skipped so that the timeline does not accumulate drift.

### Command execution sequence

```mermaid
sequenceDiagram
    actor Operator
    participant CLI as meridian-lighting CLI
    participant Daemon as Lighting daemon
    participant Files as Sequence and profile files
    participant RGB as OpenRGB SDK server
    participant LEDs as RGB controllers
    Operator->>CLI: play dark-horizon
    CLI->>Daemon: Local socket request
    Daemon->>Files: Load sequence and final profile
    Files-->>Daemon: Timeline and target colors
    loop Until animation duration completes
        Daemon->>Daemon: Evaluate keyframes and procedural effects
        Daemon->>RGB: Send changed colors
        RGB->>LEDs: Update lighting
    end
    Daemon->>RGB: Establish final profile
    Daemon-->>CLI: Command result
    CLI-->>Operator: Report completion
```

The command interface is local to the host. OpenRGB is bound to loopback, and the daemon accepts commands over a restricted Unix socket. No HTTP API or remote control service is provided.

### Reference hardware

The original Keystone installation has seven RGB controllers:

- One AMD Wraith Prism cooler.
- Four ENE-controlled RGB DIMMs, logically grouped into outer and inner pairs.
- One ASUS ROG Aura Terminal with five configured 30-pixel zones (150 logical LED addresses).
- One ASUS TUF Gaming X570-Plus (Wi-Fi) motherboard lighting controller.

Configured LED addresses may include disconnected strips. The number of physically illuminated pixels depends on connected hardware. See the [Keystone controller and lighting zone map](docs/keystone-mapping.md) for controller aliases, SMBus selectors, logical-zone membership, effects, configured SDK zones and the pending physical-strip inventory. Hardware selectors and zone definitions must be customized for another host.

## Repository structure

```text
meridian-lighting/
├── README.md
├── config/
│   └── engine.example.json  # Sanitized hardware and schedule template
├── profiles/
│   ├── blackout.json
│   ├── day.json
│   └── night-watch.json
├── sequences/
│   ├── blue-horizon.json
│   └── dark-horizon.json
├── src/
│   ├── engine.py           # CLI, daemon, scheduler, renderer and hardware interface
│   └── addressing.py       # Configurable device and pixel address resolver
├── requirements.txt        # Pinned Python dependencies
├── .gitignore              # Excludes runtime data and host-specific configuration
├── systemd/                # Service templates and CLI launcher
├── examples/               # Standalone configuration, profile and sequence samples
├── tests/                  # Automated offline and integration tests
└── docs/                   # Keystone mapping, address/zone guides and release notes
```

Copy `config/engine.example.json` to `config/engine.json` and customize the hardware selectors before use. The active file is intentionally ignored by Git; no private host configuration is included. The service deployment can be kept separate from the development checkout. Do not commit virtual environments, host-specific serial numbers, credentials, runtime sockets or logs.

See [example configuration sets](examples/) for complete Keystone, generic-strip and procedural-effect library samples, including optional demonstration sequences. The examples are isolated from the runtime defaults and can be validated offline.

## Installation

### Requirements

- Linux with Python 3 and virtual-environment support.
- OpenRGB with SDK server support and working access to the relevant USB HID and/or SMBus RGB hardware.
- A local service account with narrowly scoped device permissions.
- systemd for the demonstrated persistent deployment.
- Optional: `less` for interactive help paging.

The reference installation uses Ubuntu Server, Python 3.14, OpenRGB 1.1 and the following Python packages:

| Dependency | Reference version |
| --- | --- |
| `openrgb-python` | `0.3.8` |
| `json5` | `0.12.1` |

Other versions and hardware combinations have not been independently qualified.

### Development setup

From the project directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n config/engine.example.json config/engine.json
# Edit config/engine.json for your own hardware before playback.
python -m py_compile src/engine.py
python src/engine.py validate
python src/engine.py list
```

The virtual environment keeps project dependencies separate from the system Python. Run `deactivate` to leave it. The engine's installed command uses the deployment virtual environment directly; activating it in the terminal is not necessary for normal service operation.

### OpenRGB preparation

Ensure OpenRGB detects the intended devices under the account used to run its service. Configure permissions for the relevant devices through the appropriate udev rules and groups; avoid broad permissions on every I2C bus or running the lighting stack as root simply to solve an access problem.

With no other OpenRGB instance running, a reference SDK server invocation is:

```bash
openrgb --noautoconnect --server --server-host 127.0.0.1 --server-port 6742
```

For an already-running SDK server, inspect its listener and discover devices without a separate local hardware scan:

```bash
ss -ltnp | grep ':6742'
openrgb --nodetect --list-devices
```

The latter uses the reference OpenRGB installation's automatic local SDK connection. Do not start additional direct hardware clients while the server is active. The reference implementation encountered duplicate device lists when the CLI combined local detection with SDK discovery; disabling local detection resolved that problem.

## Command-line reference

### Help and usage

The following is a command reference for the implemented CLI. Run `meridian-lighting --help` for the full, dynamically generated terminal help (including examples and service-management commands).

```text
Usage: meridian-lighting [command] [argument]

Commands:
  status                  Display the running engine's status
  list                    List available lighting sequences
  addresses               List configured device and pixel addresses
  play <sequence>          Ask the daemon to play a sequence
  profile <name>           Fade to a steady-state lighting profile
  validate                Validate profiles, sequences and schedule configuration
  test <sequence>          Run a direct hardware sequence test
  serve                   Start the lighting daemon
  help                    Display command-line help
  -h, --help              Display command-line help

No arguments: display help.

Baseline sequences:
  blue-horizon            Blue Horizon
  dark-horizon            Dark Horizon

Baseline profiles:
  day                     Daytime operational lighting
  night-watch             Subdued nighttime lighting
  blackout                All configured lighting off
```

Help discovers the configured names and uses `less -F -R -X` when stdout is an interactive terminal and the pager is available; otherwise it writes directly to stdout.

### Day-to-day operations

```bash
meridian-lighting --help
meridian-lighting status
meridian-lighting list
meridian-lighting play ls
meridian-lighting play blue-horizon
meridian-lighting play dark-horizon
meridian-lighting profile day
meridian-lighting profile night-watch
meridian-lighting profile blackout
meridian-lighting validate
```

| Command | Operating behavior |
| --- | --- |
| `status` | Reports engine-tracked state, including current and scheduled profiles and controller information. It is not independent physical LED readback. |
| `list`, `play ls`, `play --list` | Lists sequence configuration names, titles and durations without starting playback or contacting the daemon. The names `ls` and `--list` are reserved for the play listing shortcuts. |
| `play` | Uses the running daemon to execute a named sequence and establish its final profile. |
| `profile` | Uses the daemon to fade to a named profile (default fade: 2.5 seconds). |
| `addresses` | Lists configured primary names, aliases, pixels and enabled states without accessing hardware. |
| `validate` | Checks configuration consistency; does not demonstrate physical hardware operation. |
| `test` | Connects directly to the SDK server for an animation test; stop the lighting daemon first. |
| `serve` | Runs the daemon, ordinarily under systemd so its runtime directory and service lifecycle are managed. |

Commands can be serialized behind an active animation, and a long-running request can exceed the client's 120-second response timeout. A manual profile change does not permanently change the configured schedule.

### Test a development sequence

Use the service for regular playback. To test a sequence from the development checkout without competing with the running daemon, stop **only** the lighting engine, leave OpenRGB running, then restart the engine after testing.

```bash
python src/engine.py validate
sudo systemctl stop meridian-lighting.service
python src/engine.py test blue-horizon
sudo systemctl start meridian-lighting.service
```

If a test fails or is interrupted, still restart the lighting service so the scheduled profile can be restored. The direct test must run with the same relevant local permissions as the daemon.

## Configuration and sequence authoring

Files retain the `.json` extension but are parsed as JSON5. This permits:

- Inline and single-line comments using `//`.
- Block comments using `/* ... */`.
- Trailing commas.

A shell-style `#` comment is not supported. The local command protocol remains standard JSON; JSON5 applies to the configuration files.

### Engine configuration

The commented [config/engine.example.json](config/engine.example.json) is a sanitized reference template. Copy it to `config/engine.json` and replace the serial placeholders and device selectors with your local inventory.

The configuration separates physical `controllers` from logical `zones`. Each zone requires an explicit baseline `effect` (currently `"direct"`) and at least one light/controller member. Members can address whole controllers, individual SDK zones, or selected LEDs in an SDK zone. Multiple logical zones can share a controller only when their selected LEDs do not overlap. Every declared controller must belong to at least one zone unless reserved by a disabled endpoint. Optional `devices` definitions add configurable primary addresses, aliases, ARGB pixel counts and ordering. The [lighting address guide](docs/lighting-addresses.md) explains address-based zone membership and direct target precedence.

The [zone configuration guide](docs/zone-configuration.md) explains the schema, effect handling, validation, adding/removing zones, and migration from the legacy `hardware` / `pixel_layouts` configuration. The [Keystone mapping](docs/keystone-mapping.md) records the specific reference assignments and distinguishes configured SDK addresses from verified physical strips.

### Profile configuration

A profile assigns every configured logical lighting zone an RGB triplet. Each configured zone must appear exactly once; update profiles and sequence tracks when adding/removing zone names. Each channel is an integer from 0 to 255. Black is `[0, 0, 0]`.

Example baseline `profiles/day.json`:

```json5
{
  "wraith":       [30, 62, 92], // #1E3E5C
  "outer_memory": [8, 18, 30],  // #08121E
  "inner_memory": [0, 0, 28],   // #00001C
  "ambient":      [0, 1, 3],    // #000103
  "motherboard":  [0, 0, 0],
}
```

Example baseline `profiles/night-watch.json`:

```json5
{
  "wraith":       [8, 0, 0],
  "outer_memory": [4, 0, 0],
  "inner_memory": [2, 0, 0],
  "ambient":      [0, 0, 0],
  "motherboard":  [0, 0, 0],
}
```

### Sequence configuration

The following complete example, `sequences/horizon-demo.json`, illustrates a new 8-second sequence using the current `day` profile above. It is an authoring example, not a third built-in sequence or a replacement for Blue Horizon.

```json5
{
  "title": "Horizon Demo",
  "description": "Overlapping power-up and a sparkling blue horizon.",
  "duration": 8.0,
  "final_profile": "day",

  "tracks": {
    "wraith": [
      [0.0, [0, 0, 0]],
      [0.5, [0, 0, 0]],       // Initial blackout hold
      [3.0, [216, 240, 255]], // Peak
      [3.5, [30, 62, 92]],    // Operational color
    ],
    "outer_memory": [
      [0.0, [0, 0, 0]],
      [1.75, [0, 0, 0]],
      [2.75, [128, 196, 255]],
      [3.75, [8, 18, 30]],
    ],
    "inner_memory": [
      [0.0, [0, 0, 0]],
      [2.5, [0, 0, 0]],
      [3.5, [80, 128, 180]],
      [4.5, [0, 0, 28]],
    ],
    "ambient": [
      [0.0, [0, 0, 0]],
      [5.0, [0, 0, 0]],
      [7.0, [0, 1, 3]],      // A two-second background fade
    ],
    "motherboard": [
      [0.0, [0, 0, 0]],
    ],
  },

  "effects": [
    {
      "type": "sparkle",
      "group": "ambient",
      "start": 3.5,
      "duration": 4.0,
      "color": [216, 240, 255],
      "intensity": 0.85,
      "duration_min": 0.10,
      "duration_max": 0.25,
      "interval_min": 0.06,
      "interval_max": 0.15,
      "max_per_zone": 5,
    },
  ],
}
```

#### How to read a track

Each keyframe is `[seconds_from_sequence_start, [red, green, blue]]`.

| Keyframe | Meaning |
| --- | --- |
| `[0.0, [0, 0, 0]]` | Begin in darkness. |
| `[0.5, [0, 0, 0]]` | Hold darkness until 0.5 seconds. |
| `[3.0, [216, 240, 255]]` | Reach peak color at 3 seconds, interpolating from the previous keyframe. |
| `[3.5, [30, 62, 92]]` | Settle to the operational color by 3.5 seconds. |

Repeated color keyframes can be intentional: removing the second black keyframe above would cause the rise to begin immediately instead of preserving the half-second blackout.

Tracks share the same time origin. To overlap the outer memory rise with the cooler's rise or settle, adjust the outer memory timestamps without changing the cooler's duration.

The renderer holds the last keyframe until the sequence finishes. Every configured group must be represented, keyframes must start at zero and increase strictly, timestamps must be finite and within the duration, and the terminal colors must agree with the final profile (for a holding Melt, the composed terminal frame must match). When changing a profile, review all sequences that target it.

#### Sparkle effect

| Field | Meaning |
| --- | --- |
| `group` | Target logical lighting zone with configured SDK LED counts. |
| `start`, `duration` | Active window on the shared timeline, in seconds. |
| `color` | Sparkle target RGB; black creates a reverse starfield on a lit background. |
| `intensity` | Blend strength, on a scale of 0 to 1. |
| `duration_min`, `duration_max` | Range of individual sparkle lifetimes, in seconds. |
| `interval_min`, `interval_max` | Range of randomized sparkle spawn-attempt intervals, in seconds. |
| `max_per_zone` | Limit on simultaneous sparkles in a configured zone. |

Sparkles have a smooth rise and fall, with randomized placement and strength. They blend against the **current** track color; as a horizon brightens or darkens, fading stars return to that evolving background. Zone sizes define the independent regions over which sparkle activity is managed.

For a reverse starfield, use the same effect type with `"color": [0, 0, 0]` and an animated non-black background.

#### Procedural effect library

The sequence `effects` array also supports center-out, ends-in, chase, orbit,
breathing, gradient, wave, scanner, propagation, pulse and **melt**. Effects
can target sized logical zones or ordered lists of named devices/pixels.
Melt supports one or more origins per device, sequential, parallel or staggered propagation, per-device speeds and palettes, and collision-safe fronts that settle from leading-edge to trailing color. Optional multi-stage energy trails add pixel- or time-based decay, intermediate holds and configurable transition curves. It can hold the result into a matching final profile. Set `isolate: true` to keep unreached pixels at their starting zone color and reject competing pixel layers, without changing the timing of the other lights.

Routed Melt supports explicit device boundaries, handoffs and branching; an optional completion flash can reserve time within the effect or extend it (default flash length: 0.50 seconds).

See the [procedural effects reference](docs/procedural-effects.md) for all
parameters, precedence, and sample configurations in
[examples/effect-library](examples/effect-library/).

### Add another sequence

1. Copy a known-good sequence to a new file in `sequences/`.
2. Change the title, description, duration, keyframes and effects.
3. Ensure its final colors match the selected final profile.
4. Validate, then test with exclusive access to the hardware.
5. Deploy the new configuration file to the runtime copy during an idle period.
6. Use `meridian-lighting list` and `meridian-lighting play horizon-demo` to discover and invoke it.

If using the example above, the filename stem is the command name. No Python changes are required for a new arrangement of the existing effect primitives. Adding an entirely new effect algorithm does require code changes.

## Scheduling

The daemon evaluates the host's local time; no external cron job is required for the configured day/night transitions.

| Event | Default behavior |
| --- | --- |
| Fresh boot during the day (08:00–21:59) | Play Blue Horizon and establish `day`. |
| Fresh boot during Night Watch (22:00–07:59) | Apply `night-watch` directly, without the bright startup show. |
| 22:00 | Play Dark Horizon and establish `night-watch`. |
| 08:00 | Fade to `day` using a 2.5-second profile transition. |
| Service restart within the same boot | Restore the appropriate scheduled profile without replaying the startup show, provided the runtime boot marker is retained. |

The nighttime window crosses midnight. Schedule evaluation follows the system timezone, so confirm the host's clock and timezone with `timedatectl`. Start times use 24-hour `HH:MM` format; the day start must precede the night start on the same calendar day.

Manual commands can temporarily override the operating profile until the next scheduling boundary or service restart. If the destination profile is already established, the engine may skip its scheduled transition. Scheduled events are evaluated by the service loop: their actual start time can be affected by ongoing operations and scheduling delays.

The daytime startup was verified on Keystone. Dark Horizon was tested manually; the unattended 22:00 and 08:00 boundary transitions still need an end-to-end observation. **First Light**, a dedicated morning sequence, is planned rather than implemented.

## systemd deployment

The reference deployment keeps development files separate from the live service. The following is a generic deployment example using `/opt/meridian-lighting`, not a copy of Keystone's private directory layout. Adapt paths, ownership and account names for your environment.

### 1. Prepare the runtime copy

From the project root, after validating the development configuration:

```bash
SERVICE_USER=YOUR_SERVICE_USER
SERVICE_GROUP=YOUR_SERVICE_GROUP

sudo install -d -o "$SERVICE_USER" -g "$SERVICE_GROUP" /opt/meridian-lighting
sudo install -d /opt/meridian-lighting/config
sudo cp config/engine.example.json /opt/meridian-lighting/config/engine.example.json
sudo cp config/engine.json /opt/meridian-lighting/config/engine.json
sudo cp -r profiles sequences src /opt/meridian-lighting/
sudo cp requirements.txt /opt/meridian-lighting/
sudo chown -R "$SERVICE_USER:$SERVICE_GROUP" /opt/meridian-lighting

sudo -H -u "$SERVICE_USER" python3 -m venv /opt/meridian-lighting/.venv
sudo -H -u "$SERVICE_USER" /opt/meridian-lighting/.venv/bin/python \
  -m pip install -r /opt/meridian-lighting/requirements.txt

sudo -H -u "$SERVICE_USER" /opt/meridian-lighting/.venv/bin/python \
  /opt/meridian-lighting/src/engine.py validate
```

Replace the account and group placeholders before executing. The deployment assumes the source files already exist locally; it does not assume the repository is published or that a one-step installer is available.

### 2. Configure the OpenRGB service

The lighting engine depends on a persistent OpenRGB SDK service named `openrgb.service`. An illustrative unit follows. Adapt its executable path to the local OpenRGB installation and ensure its service account has access to the required devices.

```ini
# /etc/systemd/system/openrgb.service
[Unit]
Description=OpenRGB SDK Server
After=systemd-modules-load.service

[Service]
Type=simple
User=YOUR_SERVICE_USER
Group=YOUR_SERVICE_GROUP
ExecStart=/usr/local/bin/openrgb --noautoconnect --server --server-host 127.0.0.1 --server-port 6742
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

A copy of this template is provided in `systemd/openrgb.service.example`. Use the existing tested OpenRGB unit if one is already deployed. Do not run multiple SDK servers against the same hardware.

### 3. Configure the lighting service

```ini
# /etc/systemd/system/meridian-lighting.service
[Unit]
Description=Meridian Systems - Lighting Engine
Requires=openrgb.service
After=openrgb.service
PartOf=openrgb.service

[Service]
Type=simple
User=YOUR_SERVICE_USER
Group=YOUR_SERVICE_GROUP
WorkingDirectory=/opt/meridian-lighting
ExecStart=/opt/meridian-lighting/.venv/bin/python /opt/meridian-lighting/src/engine.py serve
Restart=on-failure
RestartSec=5
RuntimeDirectory=meridian-lighting
RuntimeDirectoryMode=0700
RuntimeDirectoryPreserve=yes
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
```

A copy of the unit is provided in `systemd/meridian-lighting.service.example`. The engine retries connection during startup, while systemd can restart failed processes. The runtime directory contains the local control socket and supports remembering whether the startup sequence has already run in the current boot. The socket and directory are restricted to the daemon's service account (and privileged administrators).

The reference engine uses an exclusive cooperating-process lock to avoid running a direct test alongside the daemon. This does not prevent unrelated applications from issuing OpenRGB updates.

If migrating from an older lighting timer or script, disable the old automation before starting the new stack so two lighting controllers do not compete. Retain the previous files for rollback.

### 4. Install the CLI launcher

Install the provided `systemd/meridian-lighting` launcher to `/usr/local/bin/meridian-lighting`, or create it with the following content:

```bash
#!/bin/bash
exec /opt/meridian-lighting/.venv/bin/python /opt/meridian-lighting/src/engine.py "$@"
```

Set it executable and start the services:

```bash
sudo chmod 0755 /usr/local/bin/meridian-lighting
sudo systemctl daemon-reload
sudo systemctl enable --now openrgb.service
sudo systemctl enable --now meridian-lighting.service

systemctl status meridian-lighting.service --no-pager
meridian-lighting status
meridian-lighting list
```

Run the CLI as the account authorized to connect to the local control socket. In particular, installing the launcher globally does not grant global access to the lighting daemon.

### Updating the deployed configuration

Validate changes in the development tree before copying them to the runtime directory. Maintain a known-good backup, and avoid replacing a set of interdependent profiles and sequences while an animation or scheduled transition is running.

A new sequence can be added to the runtime sequence directory and discovered through `list`. Validate the runtime copy after deployment. Restart the lighting service when changing engine configuration or source code:

```bash
meridian-lighting validate
sudo systemctl restart meridian-lighting.service
meridian-lighting status
```

The restart restores the scheduled profile under the normal same-boot behavior. Verify the logs before considering an update successful.

## Troubleshooting

### Diagnostic commands

```bash
systemctl status openrgb.service --no-pager
systemctl status meridian-lighting.service --no-pager
sudo journalctl -b -u meridian-lighting.service -n 100 --no-pager
sudo journalctl -b -u openrgb.service -n 100 --no-pager
ss -ltnp | grep ':6742'
meridian-lighting validate
meridian-lighting status
timedatectl
```

| Symptom | Check |
| --- | --- |
| CLI cannot connect to the daemon | Check service state, the local socket, service account permissions and journal logs. |
| SDK connection fails | Confirm OpenRGB is running and listening on the configured loopback address and port. |
| Memory modules are missing | Check I2C/SMBus access under the OpenRGB service account. USB HID access alone is not sufficient for ENE DRAM controllers. |
| Duplicate devices during discovery | Avoid combining a local scan with SDK discovery; on the reference installation, use `openrgb --nodetect --list-devices` with the server active. |
| Unexpected inventory or pixel count | Review selector names, serials, SMBus addresses and configured zone lengths against the actual hardware. |
| JSON5 validation fails | Inspect comment syntax, keyframes, required groups, RGB bounds, effect parameters, schedule references and final profile consistency. |
| Direct test reports an existing engine | Stop the lighting daemon before the test. Leave OpenRGB running and restart the daemon afterward. |
| Colors appear incorrect despite a successful command | Check controller modes, device mapping and the perceived brightness of RGB values. SDK success is not an optical measurement. |
| Night Watch does not start | Check the local clock, configured schedule, current profile and journal around the expected boundary. |
| Help does not page | Ensure `less` is installed and stdout is an interactive terminal. Short help may fit on one screen without interactive paging. |
| Lights change unexpectedly | Look for old lighting timers, other OpenRGB clients or manual overrides. |

If reverting to legacy automation, first stop and disable the new lighting daemon, then arrange exclusive hardware control before re-enabling the older mechanism. A legacy script that directly probes devices may also require stopping the OpenRGB SDK server.

## Validation and limitations

### Observed on the reference installation

- All seven controllers were discovered consistently through the persistent SDK server after local duplicate discovery was disabled.
- RGB control and individual memory LED addressing were demonstrated.
- Smooth grouped power-up animations and independent ambient strip sparkling were visually tested.
- Profile, sequence and schedule configuration validation passed.
- Blue Horizon completed its 16-second startup run under systemd, established the day profile, and left the local command interface ready.
- Dark Horizon was manually exercised as a working starting point for further visual tuning.
- JSON5 configuration support was installed and exercised.

### Automated tests

With the Python dependencies installed, run from the repository root:

```bash
python -m unittest discover -s tests -v
```

This suite exercises engine configuration, JSON5 parsing (including duplicate-key rejection), logical zone/effect validation, overlap rejection, independent SDK zone/LED targeting, multi-controller pixel dispatch, legacy map compatibility, device aliases, padded pixel addresses, disabled endpoints, ordering, capability checks and composited target overrides, invalid sequence parameters, keyframe interpolation, daylight boundaries, sparkle and procedural rendering, ordered Melt propagation and final-profile persistence, device matching, mocked SDK playback and local command handling. Baseline tests use the sanitized configuration and fixed scene fixtures under `tests/fixtures/baseline`, separate from operator-installed profiles and sequences. The example kits are also validated independently. Run `meridian-lighting validate` to check the actual installed scenes against the private configuration. The Unix-socket integration test skips only when socket creation is prohibited by the execution environment.

Expanded addressing verification: **25 passed, 1 skipped** under Python 3.12 with the pinned dependencies, including the scene-isolation regression. The preceding 25-test revision also passed all tests (including the Unix socket test) on Keystone under Python 3.14.4. Controlled hardware tests demonstrated Blue Horizon, independent Wraith fan/ring and ring pixels, and Assimilated. The Wraith logo did not respond to color or off commands; see [Keystone mapping](docs/keystone-mapping.md) for pending physical qualification.

### Current limitations

- Hardware compatibility is demonstrated on one Linux host; universal OpenRGB hardware compatibility is not claimed.
- Actual controller refresh rates, update latency and visual uniformity vary by hardware. RGB interpolation is not calibrated photometric brightness or hue correction.
- The engine supports keyframe transitions and the documented procedural effect library. Arbitrary new effect algorithms require engine changes; timed procedural effects are authored in sequences, not continuous profiles.
- Pixel effects require verified configured SDK zone lengths for all members and per-LED Direct support. Frames can span multiple mapped controllers, SDK zones and individual LED selections. Physical qualification is partial; individual LED writes may be slower than whole-zone writes.
- Status reports software-tracked lighting state, rather than independently observing every LED.
- The local socket is not a network-facing or multi-user API. Concurrent animations are coordinated through the daemon, not independently layered by multiple command clients.
- Automatic recovery after arbitrary SDK disconnects, long-term stability, unattended schedule boundaries and portability to other hosts require additional verification.
- A starter automated test suite is included; a hardware compatibility matrix, broader coverage and a packaged installer are not yet established.

## Roadmap

The following are future directions, not claims of released functionality:

| Item | Intent |
| --- | --- |
| **First Light** | Create a dedicated morning transition from Night Watch into the daytime profile, using the configuration-driven engine. |
| Expanded ambient lighting | Add more physical strips and validate their controller zones. |
| Warp-core lighting | Experiment with a small, individually animated LED assembly as a new visual element. |
| Additional sequences and profiles | Develop more cinematic transitions while keeping reusable timing and palette data outside the Python source. |
| Automated verification | Expand the existing test suite, qualify real socket integration on Linux, and document hardware acceptance testing. |
| Deployment refinement | Improve reproducible installation, configuration templates, recovery procedures and release documentation. |

## Project philosophy

Meridian Lighting Engine is an independent personal engineering project that treats infrastructure as an opportunity for creative expression. Its purpose is not just to illuminate a computer, but to give an otherwise ordinary server a distinctive sense of character through purposeful, reproducible lighting choreography.

The project relies on OpenRGB and the OpenRGB Python SDK for hardware communication, JSON5 for readable configuration, and systemd for Linux service management.

## License

This project is licensed under the [GNU General Public License, version 3](LICENSE).

### Keystone Collective Dread release (expanded layout)

The accepted 9.5-second scene uses six-pixel chunks, an early two-pixel
completion flash and a final color of `#030400`. Generate it from Keystone's
private, accepted `rapid-assimilation-collective-spectrum` baseline using
`examples/keystone/staging/promote_collective_dread.py prepare <candidate>`.
This preserves existing scenes and creates `collective-dread` as a sequence and
profile. Do not commit private configuration. Use the adjacent
`deploy_collective_dread.sh` with the exact merged commit SHA on Keystone.
It backs up production, validates the candidate, requires electrical-load
confirmation, checks advertised SDK resize bounds, and has separate acceptance,
rollback and cleanup actions.

The opt-in `resize_on_start` map names full logical ARGB endpoints and their
original lengths; the configured endpoint lengths are the desired lengths.
The engine reconciles only these zones at startup, failing closed for unexpected
inventory, unsupported SDK ranges or non-Direct mode. The
`max_output_component` setting (8–255, default 255) preserves colors whose
maximum channel is 8 or less and compresses higher colors using the tested
hue-preserving curve. Managed resizing requires a maximum of 38 or lower.
This global limit applies to existing scenes too; electrical capacity is not
established by SDK limits or by a software cap. Keep the cap until physical
strip/header/splitter load is independently verified.
