# ZENBOX TypeScript SDK

**Version:** 0.1.0  
**Status:** Initial execution endpoints only.

## Build

The SDK requires Node.js 20.9 or newer and TypeScript 5.7 or newer.

```bash
cd sdk/typescript
npm install --no-save typescript@5.7.2
npm run build
```

## Usage

```ts
import { Zenbox, ZenboxAPIError } from "@zenbox/sdk";

const zenbox = new Zenbox({
  apiKey: process.env.ZENBOX_API_KEY!,
  baseUrl: "https://api.zenbox.id",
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

Do not commit API keys or expose them in browser bundles. Use a server-side
secret manager and HTTPS. This SDK currently supports execution create, get,
and cancel only. It does not claim support for sandbox provisioning, terminal,
filesystem, metrics, evidence, or streaming.
