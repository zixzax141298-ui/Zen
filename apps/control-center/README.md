# ZEN Sandbox Control Center v0.7.0

## Operations Terminal redesign

A brutalist dark-purple control-center interface for the ZEN sandbox product direction. This is a frontend-only local preview and does not provision or control real sandboxes.

## Included areas
- Command overview and platform readiness gates (G0–G5)
- Sandbox fleet with local create, pause/resume, snapshot metadata and stop state
- Allowlisted local preview terminal (no shell, subprocess, network or user-code execution)
- Execution trace table and CSV export
- Runtime template catalog and local snapshot inventory
- Security evidence matrix with UNKNOWN states until backed by independent evidence
- BYOC architecture concept and security contract
- Synthetic logs and CPU/memory charts
- API/access concept, usage/billing preview and settings
- Responsive layout, mobile navigation and reduced-motion support

## Run locally
From this directory:
```bash
python -m http.server 4173 --bind 127.0.0.1
```
Open http://127.0.0.1:4173

## Security and truth boundaries
- No runtime API, authentication, API-key service, persistence, metering, billing or BYOC connector is connected.
- Terminal commands are an explicit allowlist of read-only preview commands. Nothing is executed by a shell.
- Fleet lifecycle actions mutate browser memory only. They do not create, pause, snapshot, restore or stop a VM.
- Metrics and logs are synthetic UI samples, not host telemetry.
- Security controls remain UNKNOWN; no production assurance claim is made.
- No external JavaScript dependency or remote API call is required. Fonts are optional; system fallbacks are used if unavailable.

## Validation
- Source-level JavaScript syntax / HTML structure / selector checks: pending CI and local validation.
- Browser visual regression and Android device test: NOT TESTED.
