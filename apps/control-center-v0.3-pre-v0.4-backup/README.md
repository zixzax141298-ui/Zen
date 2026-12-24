# ZEN Control Center v0.4 — Professional UI refresh

## Scope
A responsive, dependency-light static frontend refresh of the v0.3 preview. Existing pages and local demo interactions are retained:
- Overview, Workspaces, Workspace detail, Execution activity, Templates, Security center, Resources & cost, Audit trail.
- Workspace search and inspection.
- Local simulated terminal allowlist, demo file preview, output and artifacts tabs.
- Mobile navigation and responsive layouts.

## Important limitations
- This is a local frontend preview only.
- All workspace records, metrics, events, templates, and resource allocations are illustrative.
- The terminal does not execute shell commands or user code.
- No runtime, control-plane API, authentication, scheduler, persistence, telemetry, metering, or billing is connected.
- No isolation enforcement or security evidence source is connected. Security controls remain UNKNOWN.
- External Google Fonts are optional; system fallbacks are provided. For fully offline use, remove the @import in styles.css.

## Run locally
```bash
python -m http.server 4173 --bind 127.0.0.1 --directory .
```
Open http://127.0.0.1:4173

## Validation
Run `node --check app.js`. Validate HTML with Python's `html.parser`.
