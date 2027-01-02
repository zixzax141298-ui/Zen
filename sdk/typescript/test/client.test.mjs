import assert from "node:assert/strict";
import test from "node:test";

import { Zenbox, ZenboxAPIError } from "../dist/index.js";

test("createExecution sends bearer credentials and idempotency key", async () => {
  let captured;
  globalThis.fetch = async (url, options) => {
    captured = { url, options };
    return new Response(JSON.stringify({ execution_id: "exec-1" }), {
      status: 202,
      headers: { "Content-Type": "application/json", "X-Request-ID": "req-1" },
    });
  };

  const client = new Zenbox({
    apiKey: "zk_example_secret",
    baseUrl: "https://api.example.test",
  });
  const result = await client.createExecution({
    runtime: "python",
    runtime_version: "3.12",
    source: "print(1)",
    idempotency_key: "request-0001",
  });

  assert.equal(result.execution_id, "exec-1");
  assert.equal(captured.options.headers.Authorization, "Bearer zk_example_secret");
  assert.equal(captured.options.headers["Idempotency-Key"], "request-0001");
  assert.equal(captured.options.method, "POST");
  assert.equal(captured.url, "https://api.example.test/v1/executions");
});

test("getExecution safely encodes path identifiers", async () => {
  let capturedUrl;
  globalThis.fetch = async (url) => {
    capturedUrl = url;
    return new Response(JSON.stringify({ execution_id: "exec/1" }), { status: 200 });
  };

  const client = new Zenbox({ apiKey: "key", baseUrl: "https://api.example.test" });
  await client.getExecution("exec/1");
  assert.equal(capturedUrl, "https://api.example.test/v1/executions/exec%2F1");
});

test("API errors retain status, code, and request id", async () => {
  globalThis.fetch = async () =>
    new Response(JSON.stringify({ error: { code: "FORBIDDEN", message: "missing scope" } }), {
      status: 403,
      headers: { "X-Request-ID": "req-denied" },
    });

  const client = new Zenbox({ apiKey: "key", baseUrl: "https://api.example.test" });
  await assert.rejects(
    () => client.getExecution("exec-1"),
    (error) =>
      error instanceof ZenboxAPIError &&
      error.status === 403 &&
      error.code === "FORBIDDEN" &&
      error.requestId === "req-denied",
  );
});

test("insecure remote base URLs are rejected", () => {
  assert.throws(
    () => new Zenbox({ apiKey: "key", baseUrl: "http://api.example.test" }),
    TypeError,
  );
  assert.doesNotThrow(
    () => new Zenbox({ apiKey: "key", baseUrl: "http://127.0.0.1:8080" }),
  );
});
