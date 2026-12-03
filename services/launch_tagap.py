"""Load protected settings before importing the kiosk application."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

from colorama import Fore, Style, just_fix_windows_console

from services.device_identity import ensure_device_identity
from services.secure_config import (
    apply_config_to_environment,
    load_or_setup_config,
    save_local_config,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def prepare_secure_settings() -> tuple[str, bool]:
    secure_values = load_or_setup_config()
    device_uid, generated = ensure_device_identity(secure_values=secure_values)
    save_local_config(secure_values)
    apply_config_to_environment(secure_values)
    return device_uid, generated


def main() -> int:
    just_fix_windows_console()
    try:
        device_uid, generated = prepare_secure_settings()
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"{Fore.RED}Startup configuration failed: {exc}{Style.RESET_ALL}", file=sys.stderr)
        return 1

    identity_message = "Created a new device identity." if generated else "Reusing this machine's saved device identity."
    print(f"{Fore.GREEN}{identity_message}{Style.RESET_ALL}")
    print(f"{Fore.CYAN}TAGAP device: {device_uid}{Style.RESET_ALL}")

    from services.supabase_preflight import main as run_supabase_preflight

    run_supabase_preflight()
    runpy.run_path(str(PROJECT_ROOT / "main.py"), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
