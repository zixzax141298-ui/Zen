# ZENBOX Control Center — Final MVP foundation

Customer-facing control center for the ZEN controlled execution platform.

## Stack
- Next.js App Router, React, TypeScript strict mode
- Existing Tailwind CSS and Lucide React dependencies
- Sage & Sand design tokens with light/dark appearance
- English, Indonesian and Japanese interface preference
- Typed customer API DTOs and a same-origin, server-side read-only API proxy

## Run locally
```bash
cd apps/control-center-next
cp .env.example .env.local
npm ci
npm run dev
```

Open http://localhost:3000.

## Quality checks
```bash
npm run typecheck
npm run lint
npm run build
npm run test:governance
npm run test:security
```

## Integration boundary
The browser calls only the same-origin `/api/zen/v1/*` read-only proxy. The server proxy forwards an explicit allowlist of GET resources to `ZEN_API_BASE_URL`; the browser never receives the upstream origin, host runtime socket, Docker/KVM access, or server credentials.

The API DTOs in `src/lib/zen-api-contracts.ts` are proposed frontend integration contracts. Their existence does not mean the corresponding Control Plane endpoints are deployed. Configure `ZEN_API_BASE_URL` only after the backend contract is implemented and reviewed. The proxy fails closed when the variable is absent, rejects unlisted routes, requires HTTPS except localhost, forwards same-origin session cookies, disables caching, and strips known financial fields recursively from customer payloads.

## Truth and security boundaries
- No sandbox lifecycle mutation, shell execution, terminal session, login/logout, API-key mutation, policy enforcement, replay, snapshot restore, BYOC registration, or attestation is simulated.
- Runtime lifecycle state and assurance evidence are separate. Missing evidence remains `UNKNOWN`.
- Policy Preview is request-shape inspection only. It does not call a policy service or authorize execution.
- Evidence Passport does not claim cryptographic attestation unless an evidence service returns verifiable data.
- Fleet, execution, usage, observability, identity and evidence surfaces show empty/unavailable states when no backend data exists. No synthetic production telemetry is generated.
- Customer API DTOs intentionally exclude monetary fields. The server proxy also strips known financial fields recursively. Internal financial records must remain in a separate service and authorization boundary.
- Never expose secrets through `NEXT_PUBLIC_*` variables. Do not connect browser code directly to Docker, KVM, runsc, host sockets, or customer worker credentials.

## Routes
Overview, Fleet, Terminal, Executions, Templates, Snapshots, Security, BYOC, Observability, Access, Usage and Settings are preserved as the 12 customer navigation sections.

## Known integration work
The backend must implement and independently verify the proposed session, overview, sandbox, execution, evidence and usage endpoints. Mutating operations require separately reviewed contracts with authentication, tenant scoping, CSRF protection where applicable, idempotency, authorization, audit persistence and resource limits. This frontend does not claim those services are connected.
