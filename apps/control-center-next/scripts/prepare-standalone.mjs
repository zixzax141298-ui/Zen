import { access, cp, mkdir } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const appRoot = dirname(dirname(fileURLToPath(import.meta.url)));
const standaloneRoot = join(appRoot, ".next", "standalone");
const staticSource = join(appRoot, ".next", "static");
const staticTarget = join(standaloneRoot, ".next", "static");
const serverEntry = join(standaloneRoot, "server.js");

await access(serverEntry);
await access(staticSource);
await mkdir(dirname(staticTarget), { recursive: true });
await cp(staticSource, staticTarget, { recursive: true, force: true });

const publicSource = join(appRoot, "public");
try {
  await access(publicSource);
  await cp(publicSource, join(standaloneRoot, "public"), {
    recursive: true,
    force: true,
  });
} catch (error) {
  if (error?.code !== "ENOENT") throw error;
}

console.log("Standalone server, static assets, and optional public assets are ready.");
