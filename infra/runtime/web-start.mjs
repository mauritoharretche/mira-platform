import { spawn, spawnSync } from "node:child_process";
import { accessSync, constants, readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { tmpdir } from "node:os";
import { validateRuntime } from "./web-runtime.mjs";

try {
  validateRuntime(process.env, process.versions.node);
} catch {
  console.error("Invalid runtime configuration; startup refused.");
  process.exit(1);
}
if (process.argv.slice(2).join(" ") === "--runtime-preflight") {
  if (process.getuid() !== 10001 || process.getgid() !== 10001) throw new Error("Non-root runtime required");
  const files = ["/app/infra/runtime/web-start.mjs", "/app/infra/runtime/web-runtime.mjs", "/app/apps/web/server.js", "/app/apps/web/.next/BUILD_ID", "/app/apps/web/.next/server/app-paths-manifest.json"];
  for (const file of files) {
    const metadata = statSync(file);
    if (metadata.uid !== 0 || metadata.gid !== 0 || (metadata.mode & 0o777) !== 0o644) throw new Error("Public file permissions invalid");
    accessSync(file, constants.R_OK);
    try { accessSync(file, constants.W_OK); throw new Error("Source writable"); } catch (error) {
      if (error.message === "Source writable") throw error;
    }
    for (let directory = dirname(file); directory !== "/"; directory = dirname(directory)) {
      accessSync(directory, constants.X_OK);
      const parent = statSync(directory);
      if (parent.uid !== 0 || parent.gid !== 0 || (parent.mode & 0o777) !== 0o755) throw new Error("Public directory permissions invalid");
    }
  }
  const required = JSON.parse(readFileSync('/app/apps/web/.next/required-server-files.json', 'utf8'));
  if (required.config.env.MIRA_STOREFRONT_BUILD_DISABLED !== '1') throw new Error('Storefront deployment build not disabled');
  const routes = JSON.parse(readFileSync('/app/apps/web/.next/routes-manifest.json', 'utf8'));
  const rewrites = Array.isArray(routes.rewrites) ? routes.rewrites : Object.values(routes.rewrites).flat();
  if (rewrites.some(route => route.source.startsWith('/api/v1/storefront') || route.source.startsWith('/api/v1/operator'))) throw new Error('Commerce proxy in deployment build');
  accessSync(tmpdir(), constants.W_OK);
  accessSync("/app/apps/web/.next/static", constants.R_OK | constants.X_OK);
  const syntax = spawnSync(process.execPath, ["--check", "/app/apps/web/server.js"], { encoding: "utf8", timeout: 10000 });
  if (syntax.status !== 0) throw new Error("Standalone entrypoint check failed");
  const scan = (directory) => {
    for (const entry of readdirSync(directory, { withFileTypes: true })) {
      if ([".env", ".env.local", "private", ".git"].includes(entry.name)) throw new Error("Private source material found");
      if (entry.isDirectory()) scan(join(directory, entry.name));
    }
  };
  scan("/app");
  console.log("OPS01_RUNTIME_PREFLIGHT=" + JSON.stringify({ runtime: "frontend", uid: process.getuid(), gid: process.getgid(), node: process.versions.node, entrypoint_executed: true, standalone_syntax: true, source_writable: false, database_connections: 0, leases_acquired: 0, servers_started: 0, storefront_disabled: true, commerce_proxy_disabled: true }));
  process.exit(0);
}
const child = spawn(process.execPath, ["/app/apps/web/server.js"], { stdio: "inherit", env: process.env });
for (const signal of ["SIGTERM", "SIGINT"]) process.on(signal, () => child.kill(signal));
child.on("error", () => { console.error("Runtime process unavailable."); process.exitCode = 1; });
child.on("exit", (code, signal) => { process.exitCode = code ?? (signal ? 1 : 0); });
