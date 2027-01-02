# ZENBOX TypeScript SDK

**Version:** 0.1.0  
**Status:** Initial execution and API-key lifecycle endpoints.

## Build

The SDK requires Node.js 20.9 or newer and TypeScript 5.7 or newer.

```bash
cd sdk/typescript
npm install --no-save typescript@5.7.2
npm run build
npm test
```

## Usage

```ts
import { Zenbox, ZenboxAPIError } from "@zenbox/sdk";

const zenbox = new Zenbox({
  apiKey: process.env.ZENBOX_API_KEY!,
  baseUrl: process.env.ZENBOX_API_BASE_URL ?? "https://api.zenbox.id",
});

try {
  const execution = await zenbox.createExecution({
    runtime: "python",
    runtime_version: "3.12",
    source: "print('hello from ZENBOX')",
    idempotency_key: "example-request-0001",
  });

  console.log(execution.execution_id);
} catch (error) {
  if (error instanceof ZenboxAPIError) {
    console.error(error.status, error.code, error.requestId);
  } else {
    throw error;
  }
}
```

## API-key lifecycle

The SDK exposes `listApiKeys()`, `createApiKey()`, `rotateApiKey()`, and
`revokeApiKey()`. These operations require the caller's API key to carry the
`api_keys:manage` scope. A caller can create replacement keys only with scopes
it already possesses. Plaintext key material is returned only by create or
rotate and must be stored securely; list responses contain metadata only.
Revoking a key also revokes its rotated descendants.

```ts
const created = await zenbox.createApiKey({
  scopes: ["executions:read"],
  ttl_seconds: 60 * 60,
});

// Store created.api_key in a secret manager. Do not log or commit it.
const keys = await zenbox.listApiKeys();
const replacement = await zenbox.rotateApiKey(created.key_id, {
  ttl_seconds: 60 * 60,
  overlap_seconds: 30,
});
await zenbox.revokeApiKey(created.key_id);
```

## Security and current scope

Do not commit API keys or expose them in browser bundles. Use a server-side
secret manager and HTTPS. The SDK currently supports API-key create, list,
rotate and revoke, plus execution create, get and cancel. The server must be
configured with the durable identity provider for API-key lifecycle routes.

Sandbox provisioning, terminal, filesystem, metrics, evidence retrieval, and
streaming are not exposed because their server endpoints are not implemented.
The SDK's response-size limit bounds response-body buffering; it does not
replace server-side response limits.
