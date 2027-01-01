# Zen Run Dashboard — design prototype

**Status:** DESIGN PROTOTYPE. Not implemented in Zen. Not connected to any runtime.

`index.html` is a single static file. Open it directly in a browser; nothing is installed or served.

## What it is
A visual proposal for how Zen could present program runs: status, steps used against the
runtime limit, and sandbox evidence. The layout follows the fields of the existing sandbox
result (`exit_code`, `timed_out`, `stop_verified`, `evidence_lines`) and the real step limit
(`MAX_RUNTIME_STEPS` = 50,000,000, `src/zen/limits.py`).

## What it is not
- **All runs, counts and evidence text are invented sample data.** The page says so in a banner.
- Zen does not store run history today, has no dashboard command and no server.
- It does not read, write or execute anything.

## Properties of the file
- No external fonts, scripts, images or network requests.
- A strict Content-Security-Policy (`default-src 'none'`; inline style and script only).
- Interface text is built with DOM text nodes, not HTML strings.
- Keyboard accessible (filters and run cards are buttons with `aria-pressed`); respects `prefers-reduced-motion`.

## Verification (OBSERVED, local, headless Chrome)
- Rendered at 1280 px and 390 px wide; the hero overlap seen at 390 px was fixed.
- Simulated clicks: filtering by status, selecting a run, and detail-panel updates behave as designed.
- NOT_TESTED: other browsers, screen readers, print.

## Making it real (needs separate Owner approval; not started)
1. Record each run as a JSON line to a local file (new behavior in the CLI).
2. Add a `zen dashboard` command using only the Python standard library, bound to `127.0.0.1`.
3. Replace the sample array in `index.html` with data read from that file.

Each step changes production code or the CLI contract and requires explicit approval.
