import { createInterface } from "node:readline/promises";
import { stdin, stdout } from "node:process";
import { applyUpdate, inspectUpdates } from "./git-updater.mjs";

const colorsEnabled = stdout.isTTY && !process.env.NO_COLOR;
const color = (code, value) => colorsEnabled ? `\u001b[${code}m${value}\u001b[0m` : value;

async function main() {
  console.log(color("36", "=== T.A.G.A.P. MANAGEMENT SOURCE CHECK ==="));
  let status;
  try {
    status = await inspectUpdates();
  } catch {
    console.log(color("33", "[WARN] Git remote could not be checked; management will continue."));
    return;
  }

  if (!status.updateAvailable) {
    console.log(color("32", `[OK] ${status.branch} is up to date.`));
    return;
  }
  console.log(color("33", `[UPDATE] ${status.behind} commit(s) are available on ${status.branch}.`));
  if (!status.clean) {
    console.log(color("33", "[SKIP] Local edits are present; no files will be overwritten."));
    return;
  }
  if (!status.canUpdate) {
    console.log(color("33", "[SKIP] The branch has diverged; a fast-forward is not possible."));
    return;
  }
  if (!stdin.isTTY) {
    console.log(color("33", "[SKIP] No interactive terminal; update can be applied from management."));
    return;
  }

  const prompt = createInterface({ input: stdin, output: stdout });
  let answer = "";
  try {
    answer = (await prompt.question("Install this update now? [y/N]: ")).trim().toLowerCase();
  } finally {
    prompt.close();
  }
  if (answer !== "y" && answer !== "yes") {
    console.log(color("36", "[INFO] Update deferred; starting the installed version."));
    return;
  }

  try {
    await applyUpdate();
    console.log(color("32", "[OK] Update applied. Dependencies will be refreshed before startup."));
  } catch {
    console.log(color("31", "[ERROR] Fast-forward update failed; no forced overwrite was attempted."));
  }
}

await main();
