import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const execFileAsync = promisify(execFile);
const repositoryRoot = resolve(fileURLToPath(new URL(".", import.meta.url)), "..", "..");

async function git(args) {
  const { stdout } = await execFileAsync("git", args, {
    cwd: repositoryRoot,
    windowsHide: true,
    timeout: 30_000,
    maxBuffer: 1024 * 1024,
  });
  return stdout.trim();
}

export async function inspectUpdates() {
  await git(["fetch", "origin"]);
  const [branch, upstream, worktree] = await Promise.all([
    git(["branch", "--show-current"]),
    git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"]),
    git(["status", "--porcelain"]),
  ]);
  const [aheadText, behindText] = (await git([
    "rev-list",
    "--left-right",
    "--count",
    `HEAD...${upstream}`,
  ])).split(/\s+/);
  const ahead = Number(aheadText);
  const behind = Number(behindText);

  if (!Number.isInteger(ahead) || !Number.isInteger(behind)) {
    throw new Error("Git returned an invalid upstream comparison.");
  }

  return {
    branch,
    ahead,
    behind,
    clean: worktree.length === 0,
    updateAvailable: behind > 0,
    canUpdate: behind > 0 && ahead === 0 && worktree.length === 0,
  };
}

export async function applyUpdate() {
  const before = await inspectUpdates();
  if (!before.canUpdate) {
    throw new Error(
      before.clean
        ? "The branch is not a clean fast-forward update. No files were changed."
        : "Local changes are present. Commit or save them before updating.",
    );
  }

  await git(["pull", "--ff-only"]);
  return { ...(await inspectUpdates()), updated: true };
}
