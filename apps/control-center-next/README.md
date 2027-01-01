# ZEN Control Center — Next.js migration

Next.js App Router implementation of the ZEN control plane. The previous static implementation remains untouched in apps/control-center as the v0.7 baseline.

## Stack
- Next.js App Router, React, TypeScript strict mode
- Tailwind CSS with shadcn/ui-compatible primitives and Radix UI
- Lucide React, Recharts, xterm.js
- Local fixtures isolated from service contracts

## Run locally
    cd apps/control-center-next
    cp .env.example .env.local
    npm install
    npm run dev

Open http://localhost:3000.

## Quality checks
    npm run typecheck
    npm run lint
    npm run build

## Truth and security boundaries
- The application starts in DEMO mode. Fleet, traces, charts, logs and billing samples are illustrative fixtures.
- Terminal supports a small allowlist of local read-only preview commands. It does not spawn a shell or execute user code.
- No sandbox lifecycle API, authentication, API-key service, billing ledger, telemetry collector, BYOC connector or runtime attestation endpoint is connected.
- Security controls remain UNKNOWN until independently verifiable evidence is connected.
- Never expose secrets through NEXT_PUBLIC_ variables.
- Existing HTML/CSS/JS dashboard is preserved separately; this migration does not delete it.

## Structure
- src/app: App Router entry points and global styling
- src/components: control-plane shell, tables, terminal and charts
- src/components/ui: shadcn/ui-style primitives
- src/lib: navigation, demo fixtures and class utilities
- src/types: section and record contracts

Integrate authenticated service adapters only after backend API contracts are approved. Keep DEMO and LIVE data sources explicit; never infer PROVEN from missing data.