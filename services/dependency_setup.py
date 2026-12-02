"""Install kiosk dependencies only when the pinned requirements change."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS_PATH = PROJECT_ROOT / "requirements.txt"
MARKER_PATH = PROJECT_ROOT / ".venv" / ".requirements-installed"


def _requirements_hash() -> str:
    return hashlib.sha256(REQUIREMENTS_PATH.read_bytes()).hexdigest()


def main() -> int:
    expected_hash = _requirements_hash()
    if MARKER_PATH.is_file() and MARKER_PATH.read_text(encoding="ascii").strip() == expected_hash:
        print("Python dependencies are current.")
        return 0

    print("Installing pinned Python dependencies...")
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-r", str(REQUIREMENTS_PATH)],
        cwd=PROJECT_ROOT,
        check=True,
    )
    MARKER_PATH.write_text(expected_hash, encoding="ascii")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
