import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { after, before, test } from "node:test";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { Zenbox, ZenboxAPIError } from "../dist/index.js";

const testDirectory = dirname(fileURLToPath(import.meta.url));
const repositoryRoot = resolve(testDirectory, "../../..");
let serverProcess;
let liveConfig;

before(async () => {
  const script = resolve(testDirectory, "fixtures/live_api_server.py");
  const sourcePath = resolve(repositoryRoot, "src");
  const pythonPath = [sourcePath, process.env.PYTHONPATH]
    .filter(Boolean)
    .join(process.platform === "win32" ? ";" : ":");
  serverProcess = spawn("python3", [script], {
    cwd: repositoryRoot,
    env: { ...process.env, PYTHONPATH: pythonPath },
    stdio: ["ignore", "pipe", "pipe"],
  });

  let stderr = "";
  serverProcess.stderr.setEncoding("utf8");
  serverProcess.stderr.on("data", (chunk) => {
    stderr += chunk;
  });

  const ready = new Promise((resolveReady, rejectReady) => {
    let output = "";
    serverProcess.stdout.setEncoding("utf8");
    serverProcess.stdout.on("data", (chunk) => {
      output += chunk;
      const newline = output.indexOf("\n");
      if (newline >= 0) {
        try {
          resolveReady(JSON.parse(output.slice(0, newline)));
        } catch (error) {
          rejectReady(error);
        }
      }
    });
    serverProcess.once("error", rejectReady);
    serverProcess.once("exit", (code) => {
      rejectReady(new Error(`Live API fixture exited with ${code}: ${stderr}`));
    });
  });

  let timeout;
  try {
    liveConfig = await Promise.race([
      ready,
      new Promise((_, reject) => {
        timeout = setTimeout(
          () => reject(new Error(`Live API fixture startup timed out: ${stderr}`)),
          15_000,
        );
      }),
    ]);
  } finally {
    clearTimeout(timeout);
  }
});

after(async () => {
  if (serverProcess && serverProcess.exitCode === null) {
    serverProcess.kill("SIGTERM");
    await Promise.race([
      once(serverProcess, "exit"),
      new Promise((resolveWait) => setTimeout(resolveWait, 5_000)),
    ]);
  }
});

test("TypeScript SDK uses the live WSGI execution API over HTTP", async () => {
  const client = new Zenbox({
    apiKey: liveConfig.api_key,
    baseUrl: liveConfig.base_url,
  });
  const input = {
    runtime: "python",
    runtime_version: "3.12",
    source: "print('transport integration')",
    idempotency_key: "ts-live-api-0001",
  };

  const created = await client.createExecution(input);
  const replayed = await client.createExecution(input);
  assert.equal(replayed.execution_id, created.execution_id);

  const fetched = await client.getExecution(created.execution_id);
  assert.equal(fetched.execution_id, created.execution_id);

  const cancelled = await client.cancelExecution(created.execution_id);
  assert.equal(cancelled.execution_id, created.execution_id);
});

test("TypeScript SDK exercises durable API-key lifecycle over live HTTP", async () => {
  const manager = new Zenbox({
    apiKey: liveConfig.api_key,
    baseUrl: liveConfig.base_url,
  });

  const created = await manager.createApiKey({
    scopes: ["executions:read"],
    ttl_seconds: 600,
  });
  assert.ok(created.api_key.startsWith(`zk_${created.key_id}_`));

  const inventory = await manager.listApiKeys();
  const metadata = inventory.items.find((item) => item.key_id === created.key_id);
  assert.ok(metadata);
  assert.deepEqual(metadata.scopes, ["executions:read"]);
  assert.equal("api_key" in metadata, false);

  const rotated = await manager.rotateApiKey(created.key_id, {
    ttl_seconds: 600,
    overlap_seconds: 10,
  });
  assert.notEqual(rotated.key_id, created.key_id);
  assert.notEqual(rotated.api_key, created.api_key);

  await manager.revokeApiKey(created.key_id);
  for (const credential of [created.api_key, rotated.api_key]) {
    const scopedClient = new Zenbox({
      apiKey: credential,
      baseUrl: liveConfig.base_url,
    });
    await assert.rejects(
      () => scopedClient.getExecution("exec-not-found"),
      (error) =>
        error instanceof ZenboxAPIError &&
        error.status === 401 &&
        error.code === "UNAUTHORIZED",
    );
  }
});
