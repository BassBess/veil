import { spawnSync } from "node:child_process";
import { isAbsolute } from "node:path";
import { fileURLToPath } from "node:url";

const repo = new URL("../../../", import.meta.url);
const relativePython = process.platform === "win32"
  ? "engines/python/.venv/Scripts/python.exe"
  : "engines/python/.venv/bin/python";
const override = process.env.VEIL_DEV_PYTHON;
const python = override && isAbsolute(override)
  ? override
  : fileURLToPath(new URL(relativePython, repo));
const script = fileURLToPath(new URL("scripts/setup/tracer-runtime.py", repo));

const result = spawnSync(python, [script], { cwd: fileURLToPath(repo), stdio: "inherit" });
if (result.error) {
  console.error("Run the Veil Python setup before starting the desktop.");
}
process.exitCode = result.status ?? 1;
