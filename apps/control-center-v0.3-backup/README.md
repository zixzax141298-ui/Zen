# ZEN Control Center v0.3 — Operational Dashboard

Static, dependency-free frontend prototype for the ZEN AI Workspace Control Plane.

## Run locally

```bash
cd apps/control-center
python -m http.server 4173 --bind 127.0.0.1
```

Open `http://127.0.0.1:4173`.

## What's new in v0.3

- Refined responsive navigation and visual hierarchy.
- Operational overview with workspace, activity, and allocation panels.
- Searchable workspace inventory and interactive workspace detail.
- Terminal preview, demonstration file browser, output, and artifact tabs.
- Activity timeline, template catalog, security evidence view, resource accounting, and audit schema preview.
- Safer rendering for dynamic text using `textContent` / HTML escaping.
- No third-party JavaScript or CSS dependencies.

## Explicit limitations

This is a frontend-only local preview.

- No shell or arbitrary code execution.
- No actual workspace filesystem or artifact storage.
- No runtime, scheduler, control-plane API, or authentication.
- No isolation enforcement or security evidence source.
- No real resource telemetry, metering, or billing.
- All displayed workspaces, events, templates, and allocations are demonstration data.

`UNKNOWN` must not be interpreted as `PROVEN`. Do not use this preview as evidence of production readiness.
