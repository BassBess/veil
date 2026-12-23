import { existsSync, readFileSync } from "node:fs";

const desktop = new URL("../../apps/desktop/", import.meta.url);
const lock = JSON.parse(readFileSync(new URL("package-lock.json", desktop), "utf8"));
const mismatches = [];
for (const [location, expected] of Object.entries(lock.packages)) {
  if (!location) continue;
  const manifest = new URL(location + "/package.json", desktop);
  if (expected.optional && !existsSync(manifest)) continue;
  const installed = existsSync(manifest) ? JSON.parse(readFileSync(manifest, "utf8")).version : "missing";
  if (installed !== expected.version) {
    mismatches.push(`${location}: locked ${expected.version}, installed ${installed}`);
  }
}
if (mismatches.length) {
  console.error(mismatches.join("\n"));
  console.error("Run npm ci in apps/desktop before packaging Veil.");
  process.exitCode = 1;
}
