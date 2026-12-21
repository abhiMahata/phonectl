# phonectl design

Low-level Android device monitor and manipulator: a "phone x-ray scanner".
Inventory everything the device exposes, present it as clean data, then act on
it (debloat, analyze, root-aware operations).

## Direction (decided)

- **Primary UI: local web console.** Data-dense, monospace, no build step.
- **Scope: observe + interact.** Read-only scan by default; mutations behind an
  explicit arm switch.
- **Dependencies: stdlib only.** `http.server` + SSE + inline HTML/JS. No
  frameworks, no bundler, no CSS framework. Fast and legible beats pretty.

## Principles

1. **Latency first.** One adb round trip per view where possible. Batch reads
   into a single `adb shell` call with section delimiters. Cache with TTL.
   Stream logs over SSE instead of dumping.
2. **Show the command.** Every action displays the exact adb command it will
   run before it runs.
3. **Reversible by default.** Prefer `pm disable-user` / `pm uninstall --user 0`
   (undo: `pm enable` / `cmd package install-existing`). Keep an audit log and
   package-state snapshots so any change can be diffed and rolled back.
4. **Least privilege.** Capability ladder: shell -> `adb root` -> `su`. Detect
   once, show the badge, only escalate when a read or action needs it.
5. **No hidden magic.** A raw `shell` escape hatch exists for everything the UI
   doesn't cover.

## Architecture

```
phonectl/
  __main__.py        entry point
  cli.py             argparse surface (existing commands + new ones)
  core/
    adb.py           AdbClient: device selection, run(), stream(), typed errors
    devices.py       device/transport enumeration
    shell.py         quoting, privilege bridge (shell | adb root | su -c)
  analyze/
    packages.py      pm list / cmd package dump, enabled state, sizes
    props.py         getprop inventory
    processes.py     ps -A, /proc sampling
    logs.py          logcat ring buffer + fan-out to SSE clients
    system.py        battery, thermal, meminfo, df, uptime
    network.py       ip, sockets, connectivity
    security.py      SELinux, verified boot, dm-verity, su/Magisk detection
  act/
    packages.py      disable, enable, uninstall-user0, clear, force-stop
    files.py         pull, push
    input.py         tap, swipe, text, key
    power.py         reboot modes, screen on/off
  ui/
    server.py        ThreadingHTTPServer, routes
    page.py          single inline HTML/CSS/JS template
  tests/
    fake_adb         shim binary producing fixture output
    fixtures/        captured device output
```

`core` owns all adb access. Analyzers produce plain JSON-able dicts. Actions are
explicit functions that return `{command, ok, stdout, stderr}`. The UI is a thin
shell over both. The CLI stays a first-class consumer of the same API.

## Scan report

One batched shell call per section, parsed into:

```json
{
  "timestamp": "2026-12-21T22:10:00",
  "device": {"serial": "...", "model": "...", "android": "15", "build": "..."},
  "capabilities": {"shell": true, "root": "su", "selinux": "Enforcing"},
  "packages": [{"name": "...", "system": true, "enabled": true,
                 "removed_for_user": false, "size_kb": 1234, "version": "..."}],
  "props": {"ro.product.model": "...", "...": "..."},
  "system": {"battery": {...}, "storage": {...}, "memory": {...}},
  "processes": [{"pid": 1, "user": "root", "name": "init", "rss_kb": 0}],
  "security": {"verified_boot": "green", "magisk": false, "su_binary": null}
}
```

Snapshots are saved under `logs/snapshots/<timestamp>.json`. Diffing two
snapshots is the "x-ray over time" feature: what changed after a debloat run,
what a new app installed, which package got disabled.

## Web console

Views (single page, tab-switched, no framework):

```
OVERVIEW   device identity, capabilities, battery, storage, security flags
PACKAGES   the debloat table: filter system/user/disabled/running, search,
           size column; row actions: disable | enable | uninstall-user0 |
           clear | force-stop; "plan" preview before execution
LOGS       live logcat via SSE: level filter, text filter, pause, ring buffer
PROCESSES  ps table, sortable, kill action
PROPS      searchable key/value table
FILES      browse /sdcard and app dirs, pull files
SHELL      raw command console (armed only)
AUDIT      every action run this session, with command + result
```

Wireframe (function over form):

```
┌ phonectl ─ Pixel 7 ─ 15 ─ shell:✓ root:su ─ 🔋87% ─ 128/256 GB ────────────┐
│ OVERVIEW  PACKAGES  LOGS  PROCESSES  PROPS  FILES  SHELL  AUDIT           │
├──────────────────────────────────────────────────────────────────────────┤
│ filter: [          ]  ☑system ☑user ☐disabled ☐running      [scan ⟳]     │
│ ──────────────────────────────────────────────────────────────────────── │
│ ☐ com.android.chrome         user    v138   98 MB   [disable][uninstall]  │
│ ☐ com.google.android.gms     system  v25.1  412 MB  [disable][stop]       │
│ ☐ com.miui.daemon            system  v3.2   12 MB   disabled  [enable]    │
│ …                                                                        │
│ 214 packages · 87 system · 19 disabled · scan 1.2 s (cached 60 s)         │
└──────────────────────────────────────────────────────────────────────────┘
```

Endpoints:

```
GET  /                     inline page
GET  /api/state            overview JSON
GET  /api/packages         package table (cached), ?refresh=1
GET  /api/logs             text/event-stream (live logcat, ring buffer replay)
GET  /api/processes        process table
POST /api/action           {action, package?, args?} -> shows/runs command
POST /api/shell            raw command (armed only)
POST /api/install          multipart APK
```

Latency budget:

- Overview warm: <= 300 ms (cached sections; one adb `devices` + one batched shell).
- Package table cold: one `cmd package dump` + `pm list`; cached 60 s, manual refresh.
- Log stream first line: <= 500 ms; SSE, single reader thread, fan-out queues.
- Actions: optimistic row state, exact command visible, result appended to audit.

Concurrency: `ThreadingHTTPServer`; one long-lived logcat process per device,
killed when the last SSE client disconnects; a per-device lock serializes
mutating commands.

## Safety model

- **Scan is read-only.** Mutations require the UI's arm switch (or `--yes` on CLI).
- **Plan preview.** Package actions build a plan: table of package -> exact
  command -> reversibility note. Execute from the plan, not ad hoc.
- **Snapshot before mutate.** Package state is captured automatically so the
  plan can be undone with one command (`restore`).
- **Audit log.** `logs/audit.jsonl`: timestamp, command, exit code, operator context.
- **Rescue notes.** Deliberately disabling the launcher/settings is allowed, but
  the confirm dialog says how to recover via adb.
- **Bind 127.0.0.1.** The console is a remote shell for the phone; LAN exposure
  requires `--host` plus a token.

## CLI surface

```
phonectl devices
phonectl info | battery | screenshot | logs
phonectl scan [--json]              # full x-ray report
phonectl packages [--system|--user|--disabled] [--json]
phonectl diff <snapshot-a> <snapshot-b>
phonectl disable PKG | enable PKG | uninstall-user PKG   [--yes]
phonectl shell "command"
phonectl web [--port 8765] [--host 127.0.0.1] [--device SERIAL]
```

## Milestones

- **M0 - core.** `AdbClient` with `--serial`, `get-state` precheck (fixes the
  60 s logcat hang), typed errors, fake-adb test shim. No UI.
- **M1 - analyze.** Packages, props, system, security sections + `scan --json`
  and snapshot save. CLI only.
- **M2 - web read-only.** Overview, packages table, live logs over SSE, process
  table. No mutations.
- **M3 - act.** Arm switch, plan preview, package actions, audit log, restore.
  Input controls (tap/swipe/text) and install.
- **M4 - depth.** Snapshot diff view, files browser, raw shell, root-aware
  reads, multi-device selector.

## Open questions

- Target devices: one personal phone, or a range of vendors? Affects dumpsys
  parsing (vendor output varies a lot).
- Root reality: `adb root` on userdebug, Magisk `su`, or both? Determines how
  much the privilege bridge needs.
- Do we want debloat presets (known-safe lists), or only user curation?
- Persistence: snapshots and audit in the repo's `logs/`, or under
  `~/.local/state/phonectl/`?
- Multi-device at once, or one device per session?
