# ZENBOX Developer API

**Version:** 0.1.0  
**Status:** Initial execution transport and SDKs; not production-ready.

## Current implementation

The first transport layer wraps the transport-independent
`zen_platform.gateway.Gateway`:

- `POST /v1/executions` — authenticate, validate, apply policy and admit an
  execution request. Requires `Authorization: Bearer <api-key>` and
  `Idempotency-Key`.
- `GET /v1/executions/{execution_id}` — tenant-scoped execution lookup.
- `POST /v1/executions/{execution_id}/cancel` — request cancellation.
- `POST /v1/api-keys` — create a scoped key for the authenticated agent.
- `GET /v1/api-keys` — list key metadata without plaintext secrets.
- `POST /v1/api-keys/{key_id}/rotate` — rotate an owned key.
- `DELETE /v1/api-keys/{key_id}` — revoke an owned key and rotated descendants.
- `GET /healthz` — process liveness only; it is not runtime readiness.

API-key lifecycle routes require the `api_keys:manage` scope and a durable
identity provider. New keys cannot exceed the caller's existing scopes. Key
plaintext is returned only at creation or rotation; only keyed digests are
stored. `SQLiteIdentityService` provides a durable, single-host identity
backend. It requires a service-owned private database directory and a stable
pepper supplied through a secret manager. The in-memory `IdentityService`
remains useful for isolated tests and must not be used for persistent customer
credentials.

The server adapter rejects duplicate JSON keys, requires JSON request bodies,
limits request size, rejects unsupported methods, does not accept API keys in
query strings, and returns `Cache-Control: no-store`.

The OpenAPI contract is in
[`openapi/zenbox-v1.yaml`](../../openapi/zenbox-v1.yaml). The dependency-free
Python SDK is packaged in `sdk/python`; the TypeScript SDK is in
`sdk/typescript`. The Python package also includes a minimal stdio MCP server
that exposes execution create/get/cancel only.

## SDK and API-key capabilities

Both SDKs expose execution create/get/cancel and API-key create/list/rotate/
revoke methods. API-key creation and rotation validate supported scopes and
lifetime bounds before sending requests. The TypeScript SDK bounds response
body reads to 2 MiB while streaming the body; the Python SDK reads no more than
2 MiB plus one byte to detect an oversized response.

API-key lifecycle semantics:

- A key is scoped to the tenant, project and agent recorded at issuance.
- A caller needs `api_keys:manage` to create, list, rotate or revoke keys.
- A caller cannot mint a key with scopes it does not possess.
- Key metadata listing never returns plaintext key material.
- Rotation creates a replacement key and records its lineage.
- Revoking a key also revokes its rotated descendants.
- API-key lifetime is limited to 30 days; rotation overlap is limited to 24
  hours.

## Local integration and deployment boundary

A deployment must construct the gateway with configured identity, policy, and
execution-service implementations, then expose the WSGI application through a
hardened WSGI server behind TLS. The SQLite identity backend persists API-key
state, but the policy engine and current execution-service examples are not a
complete production control plane. Production deployment still requires
durable policy/configuration, operational secret management, hardened server
configuration, audit integration and service lifecycle management.

The adapter does not itself provision a sandbox or prove that an admitted
execution has started. Its lifecycle and execution state are whatever the
injected execution service returns. The current API must not be interpreted as
proof of gVisor/Firecracker isolation.

Example Python SDK usage:

```python
import os
from zenbox import Zenbox, ZenboxAPIError

client = Zenbox(
    api_key=os.environ["ZENBOX_API_KEY"],
    base_url=os.environ["ZENBOX_API_BASE_URL"],
)

try:
    execution = client.create_execution(
        runtime="python",
        runtime_version="3.12",
        source="print('hello from ZENBOX')",
        idempotency_key="example-request-0001",
    )
    print(execution["execution_id"])
except ZenboxAPIError as error:
    print(error.status, error.code, error.request_id)
```

Use a secret manager or environment variable for API keys. Never commit real
credentials to source control or print them in logs.

## Not yet implemented

The following capabilities are deliberately absent from this version:

- Full organization/project membership and role-based access administration.
- Sandbox provisioning and complete sandbox lifecycle API.
- Execution output streaming and interactive terminal sessions.
- Filesystem read/write/list operations.
- Resource metrics, trusted usage metering, and evidence retrieval.
- Production execution-service wiring and BYOC worker dispatch.
- Production-ready MCP tools beyond execution create/get/cancel.

These are not hidden behind placeholder routes. They require explicit backend
contracts, tenant authorization, persistence, audit coverage and integration
tests before being exposed.

## Security and acceptance notes

- Tenant identity comes from the authenticated principal, never a caller-
  supplied tenant identifier.
- API keys are sent only in the Authorization header.
- SQLite identity persistence is single-host; it is not a distributed
  identity database or a substitute for a secrets-management system.
- All API calls must use HTTPS outside loopback development.
- Unit and CI tests do not prove host isolation. Runtime acceptance remains a
  separate requirement on the supported customer BYOC host.
