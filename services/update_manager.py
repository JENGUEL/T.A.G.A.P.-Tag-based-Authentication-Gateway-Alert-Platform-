"""Offer a non-destructive fast-forward update for local TAGAP checkouts."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from colorama import Fore, Style, just_fix_windows_console

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _git(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *arguments],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=45,
    )


def _show(color: str, message: str) -> None:
    print(f"{color}{message}{Style.RESET_ALL}")


def check_for_update() -> bool:
    just_fix_windows_console()
    _show(Fore.CYAN, "  +-- TAGAP source update check")

    fetch = _git("fetch", "origin")
    if fetch.returncode != 0:
        _show(Fore.YELLOW, "  | Git remote unavailable; continuing with the installed version.")
        _show(Fore.CYAN, "  +-- Update check complete")
        return False

    upstream = _git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
    if upstream.returncode != 0 or not upstream.stdout.strip():
        _show(Fore.YELLOW, "  | This branch has no Git upstream; skipping source update.")
        _show(Fore.CYAN, "  +-- Update check complete")
        return False

    counts = _git("rev-list", "--left-right", "--count", f"HEAD...{upstream.stdout.strip()}")
    if counts.returncode != 0:
        _show(Fore.YELLOW, "  | Could not compare this checkout with its Git upstream.")
        _show(Fore.CYAN, "  +-- Update check complete")
        return False

    try:
        ahead, behind = (int(value) for value in counts.stdout.split())
    except (ValueError, TypeError):
        _show(Fore.YELLOW, "  | Git returned an unreadable update status; continuing safely.")
        _show(Fore.CYAN, "  +-- Update check complete")
        return False

    if behind == 0:
        _show(Fore.GREEN, "  | TAGAP is up to date.")
        _show(Fore.CYAN, "  +-- Update check complete")
        return False

    status = _git("status", "--porcelain")
    if status.returncode != 0:
        _show(Fore.YELLOW, "  | Could not verify local changes; update skipped.")
        _show(Fore.CYAN, "  +-- Update check complete")
        return False

    _show(Fore.YELLOW, f"  | {behind} update(s) available.")
    if status.stdout.strip():
        _show(Fore.YELLOW, "  | Local edits are present; TAGAP will not overwrite them.")
        _show(Fore.CYAN, "  +-- Update skipped; continuing with the current version")
        return False
    if ahead > 0:
        _show(Fore.YELLOW, "  | Local and remote commits have diverged; fast-forward is unsafe.")
        _show(Fore.CYAN, "  +-- Update skipped; continuing with the current version")
        return False
    if not sys.stdin.isatty():
        _show(Fore.YELLOW, "  | No interactive terminal; update is available for a later run.")
        _show(Fore.CYAN, "  +-- Update check complete")
        return False

    try:
        answer = input(f"{Fore.WHITE}  | Install the update now? [y/N]: {Style.RESET_ALL}").strip().lower()
    except EOFError:
        answer = ""
    if answer not in {"y", "yes"}:
        _show(Fore.CYAN, "  +-- Update deferred; continuing with the current version")
        return False

    pull = _git("pull", "--ff-only")
    if pull.returncode != 0:
        _show(Fore.RED, "  | Git could not fast-forward this checkout; no forced overwrite was attempted.")
        _show(Fore.CYAN, "  +-- Update skipped; continuing with the current version")
        return False

    _show(Fore.GREEN, "  | Source update installed.")
    _show(Fore.CYAN, "  +-- Update complete")
    return True


def main() -> int:
    try:
        check_for_update()
    except (OSError, subprocess.TimeoutExpired) as exc:
        _show(Fore.YELLOW, f"  Git update check could not complete: {exc}")
        _show(Fore.CYAN, "  TAGAP will continue with the current version.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
