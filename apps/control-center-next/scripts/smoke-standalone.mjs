import { spawn } from "node:child_process";
import { setTimeout as delay } from "node:timers/promises";
import { once } from "node:events";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const appRoot = dirname(dirname(fileURLToPath(import.meta.url)));
const standaloneRoot = join(appRoot, ".next", "standalone");
const port = Number(process.env.ZENBOX_SMOKE_PORT ?? 3187);
if (!Number.isInteger(port) || port < 1024 || port > 65535) {
  throw new Error("ZENBOX_SMOKE_PORT must be a valid unprivileged TCP port");
}

const server = spawn(process.execPath, ["server.js"], {
  cwd: standaloneRoot,
  env: { ...process.env, HOSTNAME: "127.0.0.1", PORT: String(port) },
  stdio: ["ignore", "pipe", "pipe"],
});
let serverOutput = "";
server.stdout.setEncoding("utf8").on("data", (chunk) => {
  serverOutput = (serverOutput + chunk).slice(-4000);
});
server.stderr.setEncoding("utf8").on("data", (chunk) => {
  serverOutput = (serverOutput + chunk).slice(-4000);
});

const origin = `http://127.0.0.1:${port}`;
try {
  let overviewResponse;
  for (let attempt = 0; attempt < 60; attempt += 1) {
    if (server.exitCode !== null) {
      throw new Error(`standalone server exited early: ${serverOutput}`);
    }
    try {
      overviewResponse = await fetch(`${origin}/overview`, {
        signal: AbortSignal.timeout(1500),
      });
      if (overviewResponse.status === 200) break;
    } catch {
      // The server may still be starting.
    }
    await delay(250);
  }
  if (!overviewResponse || overviewResponse.status !== 200) {
    throw new Error(`standalone /overview did not return HTTP 200: ${serverOutput}`);
  }

  const html = await overviewResponse.text();
  const assetPaths = new Set();
  const assetPattern = new RegExp(
    '(?:src|href)="([^"]*/_next/static/[^"]+\\\\.(?:css|js)(?:\\\\?[^"]*)?)"',
    "g",
  );
  for (const match of html.matchAll(assetPattern)) assetPaths.add(match[1]);
  const assets = [...assetPaths];
  if (!assets.some((asset) => asset.includes(".css"))) {
    throw new Error("standalone HTML did not reference a CSS asset");
  }
  if (!assets.some((asset) => asset.includes(".js"))) {
    throw new Error("standalone HTML did not reference a JavaScript asset");
  }

  for (const route of [
    "/overview",
    "/fleet",
    "/terminal",
    "/executions",
    "/templates",
    "/snapshots",
    "/security",
    "/byoc",
    "/observability",
    "/access",
    "/billing",
    "/settings",
  ]) {
    const response = await fetch(`${origin}${route}`, {
      signal: AbortSignal.timeout(5000),
    });
    if (response.status !== 200) {
      throw new Error(`route ${route} returned HTTP ${response.status}`);
    }
  }

  for (const asset of assets) {
    const response = await fetch(new URL(asset, origin), {
      signal: AbortSignal.timeout(5000),
    });
    if (response.status !== 200) {
      throw new Error(`static asset ${asset} returned HTTP ${response.status}`);
    }
  }

  console.log(
    `Standalone smoke PASS: 12 routes, ${assets.length} CSS/JS assets returned HTTP 200.`,
  );
} finally {
  if (server.exitCode === null) {
    server.kill("SIGTERM");
    await Promise.race([once(server, "exit"), delay(3000)]);
    if (server.exitCode === null) server.kill("SIGKILL");
  }
}
