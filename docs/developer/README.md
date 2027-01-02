# ZENBOX Developer API

**Version:** 0.1.0  
**Status:** Initial execution transport and Python SDK; not production-ready.

## Current implementation

The first transport layer wraps the existing transport-independent
`zen_platform.gateway.Gateway`:

- `POST /v1/executions` — authenticate, validate, apply policy and admit an
  execution request. Requires `Authorization: Bearer <api-key>` and
  `Idempotency-Key`.
- `GET /v1/executions/{execution_id}` — tenant-scoped execution lookup.
- `POST /v1/executions/{execution_id}/cancel` — request cancellation.
- `GET /healthz` — process liveness only; it is not runtime readiness.

The server adapter rejects duplicate JSON keys, requires JSON request bodies,
limits the request body, rejects unsupported methods, does not accept API keys
in query strings, and returns `Cache-Control: no-store`.

The OpenAPI contract is in [`openapi/zenbox-v1.yaml`](../../openapi/zenbox-v1.yaml).
The dependency-free Python client and MCP server are packaged separately in `sdk/python`.

## Local integration

A deployment must construct the gateway with configured identity, policy, and
execution-service implementations, then expose the WSGI application through a
hardened WSGI server behind TLS. The repository's current identity and policy
implementations are process-local prototypes; they lose state on restart.
Do not use ephemeral in-memory key state as production customer authentication.

The adapter does not itself provision a sandbox or prove that an admitted
execution has started. Its lifecycle and execution state are whatever the
injected execution service returns. The current API must not be interpreted as
proof of gVisor/Firecracker isolation.

Example client usage:

```python
from zenbox import Zenbox, ZenboxAPIError

client = Zenbox(
    api_key="YOUR_API_KEY",
    base_url="https://api.zenbox.id",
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

Use a secret manager or environment variable for the API key. Never commit
real credentials to source control or print them in logs.

## Not yet implemented

The following capabilities are deliberately absent from this version:

- Customer API key issuance, listing, rotation and revocation endpoints.
- Durable identity, tenant membership, project membership and RBAC persistence.
- Sandbox provisioning and complete sandbox lifecycle API.
- Execution output streaming and terminal sessions.
- Filesystem read/write/list operations.
- Resource metrics, trusted usage metering and evidence retrieval.
- Production execution-service wiring and BYOC worker dispatch.
- TypeScript SDK and MCP server.

These are not hidden behind placeholder routes. They require explicit backend
contracts, tenant authorization, persistence, audit coverage and integration
tests before being exposed.

## Security and acceptance notes

- Tenant identity comes from the authenticated principal, never a caller
  supplied tenant identifier.
- API keys are sent only in the Authorization header.
- The gateway's current key store is in-memory and must be replaced by a
  durable repository before production use.
- All API calls must be served over HTTPS outside loopback development.
- A passing unit or CI test is not evidence of host isolation. Runtime
  acceptance remains a separate requirement on the supported customer host.
