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

test("API key lifecycle uses tenant-authorized API endpoints", async () => {
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options });
    return new Response(JSON.stringify({ key_id: "0123456789abcdef", revoked: true }), {
      status: 200,
    });
  };

  const client = new Zenbox({ apiKey: "manager-key", baseUrl: "https://api.example.test" });
  await client.listApiKeys();
  await client.createApiKey({ scopes: ["executions:read"], ttl_seconds: 600 });
  await client.rotateApiKey("0123456789abcdef", { ttl_seconds: 600 });
  await client.revokeApiKey("0123456789abcdef");

  assert.equal(calls[0].options.method, "GET");
  assert.equal(calls[0].url, "https://api.example.test/v1/api-keys");
  assert.equal(calls[1].options.method, "POST");
  assert.equal(calls[2].url, "https://api.example.test/v1/api-keys/0123456789abcdef/rotate");
  assert.equal(calls[3].options.method, "DELETE");
});


test("response body is rejected before buffering beyond the SDK limit", async () => {
  globalThis.fetch = async () =>
    new Response("x".repeat(2 * 1024 * 1024 + 1), { status: 200 });

  const client = new Zenbox({ apiKey: "key", baseUrl: "https://api.example.test" });
  await assert.rejects(
    () => client.getExecution("exec-1"),
    (error) =>
      error instanceof Error &&
      error.name === "ZenboxTransportError" &&
      error.message.includes("size limit"),
  );
});

test("API key inputs reject duplicate scopes and invalid lifetimes locally", () => {
  const client = new Zenbox({ apiKey: "manager-key", baseUrl: "https://api.example.test" });
  assert.throws(
    () => client.createApiKey({ scopes: ["executions:read", "executions:read"], ttl_seconds: 600 }),
    TypeError,
  );
  assert.throws(
    () => client.createApiKey({ scopes: ["executions:read"], ttl_seconds: Number.POSITIVE_INFINITY }),
    TypeError,
  );
  assert.throws(
    () => client.rotateApiKey("0123456789abcdef", { ttl_seconds: 600, overlap_seconds: -1 }),
    TypeError,
  );
});


test("API key validation enforces supported scopes and server lifetime ceilings", () => {
  const client = new Zenbox({ apiKey: "manager-key", baseUrl: "https://api.example.test" });
  assert.throws(
    () => client.createApiKey({ scopes: ["platform:admin"], ttl_seconds: 600 }),
    TypeError,
  );
  assert.throws(
    () => client.createApiKey({ scopes: ["executions:read"], ttl_seconds: 30 * 24 * 60 * 60 + 1 }),
    TypeError,
  );
  assert.throws(
    () => client.rotateApiKey("0123456789abcdef", { ttl_seconds: 30 * 24 * 60 * 60 + 1 }),
    TypeError,
  );
  assert.throws(
    () => client.rotateApiKey("0123456789abcdef", { ttl_seconds: 600, overlap_seconds: 24 * 60 * 60 + 1 }),
    TypeError,
  );
});
