import { createHash } from "node:crypto";
import { readFile, writeFile } from "node:fs/promises";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { resolve } from "node:path";

const managementRoot = resolve(fileURLToPath(new URL(".", import.meta.url)), "..");
const packagePath = resolve(managementRoot, "package.json");
const lockPath = resolve(managementRoot, "package-lock.json");
const markerPath = resolve(managementRoot, ".dependencies-installed");

const packageContents = await readFile(packagePath);
const lockContents = await readFile(lockPath);
const expectedHash = createHash("sha256")
  .update(packageContents)
  .update(lockContents)
  .digest("hex");

let installedHash = "";
try {
  installedHash = (await readFile(markerPath, "utf8")).trim();
} catch (error) {
  if (error?.code !== "ENOENT") throw error;
}

if (installedHash === expectedHash) {
  console.log("Management dependencies are current.");
  process.exit(0);
}

console.log("Installing management dependencies from the lockfile...");
const npm = process.platform === "win32" ? "npm.cmd" : "npm";
const install = spawnSync(npm, ["ci"], {
  cwd: managementRoot,
  stdio: "inherit",
  shell: process.platform === "win32",
});
if (install.error) throw install.error;
if (install.status !== 0) process.exit(install.status ?? 1);
await writeFile(markerPath, expectedHash, "utf8");
