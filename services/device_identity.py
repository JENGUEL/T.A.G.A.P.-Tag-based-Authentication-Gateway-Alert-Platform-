"""Create a stable per-machine identity in DPAPI storage or a legacy .env file."""

from __future__ import annotations

import hashlib
import os
import platform
import re
import secrets
import sys
import uuid
from pathlib import Path
from typing import Callable, MutableMapping

from dotenv import dotenv_values, set_key

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TOKEN_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def _machine_identifier() -> str:
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Cryptography",
            ) as key:
                machine_guid, _ = winreg.QueryValueEx(key, "MachineGuid")
            if isinstance(machine_guid, str) and machine_guid.strip():
                return machine_guid.strip()
        except OSError:
            pass

    for machine_id_path in (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id")):
        try:
            machine_id = machine_id_path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if machine_id:
            return machine_id

    return f"{platform.node()}:{uuid.getnode():012x}"


def ensure_device_identity(
    env_path: Path | str | None = None,
    *,
    machine_identifier: str | None = None,
    token_factory: Callable[[], str] = lambda: secrets.token_hex(32),
    uid_factory: Callable[[], str] = lambda: f"TAGAP-{uuid.uuid4()}",
    secure_values: MutableMapping[str, str] | None = None,
) -> tuple[str, bool]:
    current_fingerprint = hashlib.sha256(
        (machine_identifier or _machine_identifier()).encode("utf-8")
    ).hexdigest()

    if secure_values is not None:
        saved_fingerprint = secure_values.get("machine_fingerprint", "")
        saved_uid = secure_values.get("device_uid", "")
        saved_token = secure_values.get("device_token", "")
        device_uid, device_token, generated = _identity_values(
            saved_fingerprint,
            saved_uid,
            saved_token,
            current_fingerprint,
            token_factory,
            uid_factory,
        )
        if generated:
            secure_values["device_uid"] = device_uid
            secure_values["device_token"] = device_token
        secure_values["machine_fingerprint"] = current_fingerprint
        return device_uid, generated

    path = Path(env_path) if env_path is not None else PROJECT_ROOT / ".env"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=True)
    values = dotenv_values(path)
    saved_fingerprint = values.get("TAGAP_MACHINE_FINGERPRINT") or ""
    saved_uid = values.get("TAGAP_DEVICE_UID") or ""
    saved_token = values.get("TAGAP_DEVICE_TOKEN") or ""

    device_uid, device_token, generated = _identity_values(
        saved_fingerprint,
        saved_uid,
        saved_token,
        current_fingerprint,
        token_factory,
        uid_factory,
    )
    if generated:
        _set_env_value(path, "TAGAP_DEVICE_UID", device_uid)
        _set_env_value(path, "TAGAP_DEVICE_TOKEN", device_token)

    _set_env_value(path, "TAGAP_MACHINE_FINGERPRINT", current_fingerprint)
    return device_uid, generated


def _identity_values(
    saved_fingerprint: str,
    saved_uid: str,
    saved_token: str,
    current_fingerprint: str,
    token_factory: Callable[[], str],
    uid_factory: Callable[[], str],
) -> tuple[str, str, bool]:
    identity_is_valid = bool(
        saved_uid.strip()
        and len(saved_uid) <= 128
        and TOKEN_PATTERN.fullmatch(saved_token) is not None
    )
    machine_changed = bool(saved_fingerprint and saved_fingerprint != current_fingerprint)
    generated = not identity_is_valid or machine_changed
    device_uid = uid_factory() if generated else saved_uid.strip()
    device_token = token_factory() if generated else saved_token
    if not device_uid.strip() or len(device_uid) > 128:
        raise ValueError("The generated TAGAP device UID is invalid.")
    if TOKEN_PATTERN.fullmatch(device_token) is None:
        raise ValueError("The generated TAGAP device token is invalid.")
    return device_uid, device_token, generated


def _set_env_value(path: Path, key: str, value: str) -> None:
    success, _, _ = set_key(path, key, value, quote_mode="never")
    if not success:
        raise OSError(f"Could not persist {key} in {path}.")


def main() -> int:
    try:
        _, generated = ensure_device_identity()
    except (OSError, ValueError) as exc:
        print(f"TAGAP device identity setup failed: {exc}", file=sys.stderr)
        return 1

    if generated:
        print("Created a unique local TAGAP identity.")
    else:
        print("Reusing this machine's saved TAGAP identity.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
