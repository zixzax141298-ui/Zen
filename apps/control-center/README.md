# ZEN Control Center v0.6.0 — Visual Upgrade Preview

## Product direction
A distinct ZEN developer-infrastructure command center: dark graphite surfaces, controlled lime accent, execution-fabric hero, dense operational cards, and explicit evidence states.

## Included
- 9 product areas and all 4 workspace tools retained.
- Overview command hero and ZEN execution-fabric visual identity.
- Responsive desktop/tablet/mobile styling and reduced-motion support.
- Existing search/filter, simulated terminal allowlist, file preview, demo state controls, CSV exports, and hash navigation retained.

## Run locally
```bash
python -m http.server 4173 --bind 127.0.0.1
```
Open http://127.0.0.1:4173

## Truth and security boundaries
Frontend-only local preview. No shell or user-code execution, runtime API, authentication, API key, persistence, metering, billing, scheduler, telemetry, or verified host controls. Demo values are illustrative; security evidence remains UNKNOWN.

## Validation performed
- Node syntax check: PASS
- HTML parse: PASS
- Duplicate IDs: 0
- JavaScript ID selectors missing in HTML: 0
- Page sections: 9/9
- Workspace tools: 4/4
- Browser automation / visual regression / Android device test: NOT TESTED

## Hardening (v0.6.0)
- `index.html` memuat Content-Security-Policy `<meta>` (tanpa jaringan: `default-src 'none'`, `connect-src 'none'`). OBSERVED: halaman tetap ter-render dan berfungsi di headless Chrome.
- Label versi UI diselaraskan ke 0.6.0.
- `@import url('')` kosong dihapus dari `styles.css`.
- Keterbatasan: CSP via `<meta>` tidak mencakup `frame-ancestors`; gunakan header HTTP bila di-host. Browser lain, screen reader, dan Android: NOT TESTED.
