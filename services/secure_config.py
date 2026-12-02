"""Provision Supabase settings once and protect the local copy with Windows DPAPI."""

from __future__ import annotations

import argparse
import base64
import binascii
import ctypes
import getpass
import json
import os
import sys
import tempfile
from ctypes import wintypes
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from colorama import Fore, Style, just_fix_windows_console
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from dotenv import dotenv_values, set_key

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LOCAL_CONFIG_PATH = PROJECT_ROOT / "data" / "tagap-secrets.dpapi"
BOOTSTRAP_PATH = PROJECT_ROOT / "tagap-bootstrap.enc"
ENV_PATH = PROJECT_ROOT / ".env"
_BOOTSTRAP_AAD = b"TAGAP bootstrap v1"
_KDF_ITERATIONS = 600_000
_ENV_KEYS = {
    "TAGAP_SUPABASE_URL": "supabase_url",
    "TAGAP_SUPABASE_ANON_KEY": "supabase_anon_key",
    "TAGAP_DEVICE_UID": "device_uid",
    "TAGAP_DEVICE_TOKEN": "device_token",
    "TAGAP_MACHINE_FINGERPRINT": "machine_fingerprint",
}


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _validate_config(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ValueError("The credential bundle must be a JSON object.")

    config: dict[str, str] = {}
    for key in _ENV_KEYS.values():
        item = value.get(key, "")
        if not isinstance(item, str):
            raise ValueError(f"Invalid value for {key}.")
        config[key] = item.strip()

    url = config["supabase_url"]
    key = config["supabase_anon_key"]
    parsed_url = urlparse(url)
    if not parsed_url.hostname or parsed_url.scheme not in {"https", "http"}:
        raise ValueError("Supabase URL must be a valid HTTP or HTTPS URL.")
    if parsed_url.scheme != "https" and parsed_url.hostname not in {"localhost", "127.0.0.1"}:
        raise ValueError("Supabase URL must use HTTPS outside localhost.")
    if not key:
        raise ValueError("The Supabase public anon/publishable key is required.")
    if key.startswith("sb_secret_"):
        raise ValueError("A Supabase secret key is not allowed in kiosk configuration.")
    if key.count(".") == 2:
        try:
            claims = json.loads(base64.urlsafe_b64decode(key.split(".")[1] + "=="))
        except (ValueError, json.JSONDecodeError):
            claims = {}
        if isinstance(claims, dict) and claims.get("role") == "service_role":
            raise ValueError("A service-role key is not allowed in kiosk configuration.")
    return config


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    if len(passphrase) < 14:
        raise ValueError("Use a provisioning passphrase with at least 14 characters.")
    return PBKDF2HMAC(
        algorithm=SHA256(),
        length=32,
        salt=salt,
        iterations=_KDF_ITERATIONS,
    ).derive(passphrase.encode("utf-8"))


def create_bootstrap_file(
    supabase_url: str,
    public_key: str,
    passphrase: str,
    output_path: Path = BOOTSTRAP_PATH,
) -> None:
    config = _validate_config({
        "supabase_url": supabase_url,
        "supabase_anon_key": public_key,
    })
    salt = os.urandom(16)
    nonce = os.urandom(12)
    ciphertext = AESGCM(_derive_key(passphrase, salt)).encrypt(
        nonce,
        json.dumps(config, separators=(",", ":")).encode("utf-8"),
        _BOOTSTRAP_AAD,
    )
    payload = {
        "version": 1,
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
    }
    _write_atomic(output_path, json.dumps(payload, separators=(",", ":")).encode("utf-8"))


def _decrypt_bootstrap(path: Path, passphrase: str) -> dict[str, str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("The encrypted credential bundle is invalid.")
        if payload.get("version") != 1:
            raise ValueError("Unsupported credential bundle version.")
        salt = base64.b64decode(payload["salt"], validate=True)
        nonce = base64.b64decode(payload["nonce"], validate=True)
        ciphertext = base64.b64decode(payload["ciphertext"], validate=True)
        plaintext = AESGCM(_derive_key(passphrase, salt)).decrypt(
            nonce,
            ciphertext,
            _BOOTSTRAP_AAD,
        )
    except InvalidTag as exc:
        raise ValueError("The provisioning passphrase is incorrect or the bundle is damaged.") from exc
    except (AttributeError, binascii.Error, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("The encrypted credential bundle is invalid.") from exc

    try:
        return _validate_config(json.loads(plaintext.decode("utf-8")))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("The decrypted credential bundle is invalid.") from exc


def _dpapi_transform(data: bytes, *, protect: bool) -> bytes:
    if os.name != "nt":
        raise RuntimeError("TAGAP credential storage requires Windows DPAPI.")

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    input_buffer = ctypes.create_string_buffer(data, len(data))
    input_blob = _DataBlob(
        len(data),
        ctypes.cast(input_buffer, ctypes.POINTER(ctypes.c_ubyte)),
    )
    output_blob = _DataBlob()
    description = wintypes.LPWSTR()
    flags = 0x1  # CRYPTPROTECT_UI_FORBIDDEN

    if protect:
        transform = crypt32.CryptProtectData
        transform.argtypes = [
            ctypes.POINTER(_DataBlob),
            wintypes.LPCWSTR,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_DataBlob),
        ]
        succeeded = transform(
            ctypes.byref(input_blob),
            "TAGAP local configuration",
            None,
            None,
            None,
            flags,
            ctypes.byref(output_blob),
        )
    else:
        transform = crypt32.CryptUnprotectData
        transform.argtypes = [
            ctypes.POINTER(_DataBlob),
            ctypes.POINTER(wintypes.LPWSTR),
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_DataBlob),
        ]
        succeeded = transform(
            ctypes.byref(input_blob),
            ctypes.byref(description),
            None,
            None,
            None,
            flags,
            ctypes.byref(output_blob),
        )

    if not succeeded:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree(output_blob.pbData)
        if description:
            kernel32.LocalFree(description)


def _write_atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as temporary_file:
            temporary_file.write(content)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_name, path)
    except OSError:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def save_local_config(config: dict[str, str], path: Path = LOCAL_CONFIG_PATH) -> None:
    validated = _validate_config(config)
    protected = _dpapi_transform(
        json.dumps(validated, separators=(",", ":")).encode("utf-8"),
        protect=True,
    )
    _write_atomic(path, protected)


def load_local_config(path: Path = LOCAL_CONFIG_PATH) -> dict[str, str]:
    plaintext = _dpapi_transform(path.read_bytes(), protect=False)
    try:
        return _validate_config(json.loads(plaintext.decode("utf-8")))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("The local protected credential file is invalid.") from exc


def _migrate_legacy_env(
    env_path: Path = ENV_PATH,
    local_path: Path = LOCAL_CONFIG_PATH,
) -> dict[str, str] | None:
    if not env_path.exists():
        return None
    values = dotenv_values(env_path)
    if not values.get("TAGAP_SUPABASE_URL") or not values.get("TAGAP_SUPABASE_ANON_KEY"):
        return None

    config = _validate_config({
        "supabase_url": values.get("TAGAP_SUPABASE_URL"),
        "supabase_anon_key": values.get("TAGAP_SUPABASE_ANON_KEY"),
        "device_uid": values.get("TAGAP_DEVICE_UID") or "",
        "device_token": values.get("TAGAP_DEVICE_TOKEN") or "",
        "machine_fingerprint": values.get("TAGAP_MACHINE_FINGERPRINT") or "",
    })
    save_local_config(config, local_path)
    _clear_legacy_env_secrets(env_path)
    return config


def _clear_legacy_env_secrets(env_path: Path = ENV_PATH) -> None:
    if not env_path.exists():
        return
    values = dotenv_values(env_path)
    for key in _ENV_KEYS:
        if not values.get(key):
            continue
        result, _, _ = set_key(env_path, key, "", quote_mode="never")
        if not result:
            raise OSError(f"Could not remove {key} from the legacy .env file.")


def load_or_setup_config(
    *,
    local_path: Path = LOCAL_CONFIG_PATH,
    bootstrap_path: Path = BOOTSTRAP_PATH,
    prompt: bool = True,
) -> dict[str, str]:
    if local_path.exists():
        config = load_local_config(local_path)
        if local_path == LOCAL_CONFIG_PATH:
            _clear_legacy_env_secrets()
        return config

    if local_path == LOCAL_CONFIG_PATH and ENV_PATH.exists():
        legacy_config = _migrate_legacy_env()
        if legacy_config is not None:
            return legacy_config

    if not bootstrap_path.is_file():
        raise FileNotFoundError(
            f"Missing encrypted provisioning file: {bootstrap_path}. "
            "Create one with `python -m services.secure_config --create-bootstrap`."
        )
    if not prompt:
        raise RuntimeError("A provisioning passphrase is required for first-time setup.")

    passphrase = getpass.getpass("Enter the one-time TAGAP provisioning passphrase: ")
    config = _decrypt_bootstrap(bootstrap_path, passphrase)
    save_local_config(config, local_path)
    return config


def apply_config_to_environment(config: dict[str, str]) -> None:
    for environment_key, config_key in _ENV_KEYS.items():
        value = config.get(config_key, "")
        if value:
            os.environ[environment_key] = value
        else:
            os.environ.pop(environment_key, None)


def _create_bootstrap_interactively() -> int:
    supabase_url = input("Supabase project URL: ").strip()
    public_key = getpass.getpass("Supabase public anon/publishable key: ").strip()
    passphrase = getpass.getpass("Choose provisioning passphrase (14+ characters): ")
    confirmation = getpass.getpass("Confirm provisioning passphrase: ")
    if passphrase != confirmation:
        raise ValueError("Passphrases do not match.")
    create_bootstrap_file(supabase_url, public_key, passphrase)
    print(f"{Fore.GREEN}Encrypted provisioning file created: {BOOTSTRAP_PATH}{Style.RESET_ALL}")
    print("You may commit and push this encrypted file with the project.")
    print("Keep the provisioning passphrase out of source control and share it separately.")
    return 0


def main() -> int:
    just_fix_windows_console()
    parser = argparse.ArgumentParser(description="Provision TAGAP Supabase settings securely.")
    parser.add_argument("--create-bootstrap", action="store_true")
    args = parser.parse_args()
    try:
        if args.create_bootstrap:
            return _create_bootstrap_interactively()
        load_or_setup_config()
        print(f"{Fore.GREEN}Protected TAGAP configuration is ready.{Style.RESET_ALL}")
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"{Fore.RED}Credential setup failed: {exc}{Style.RESET_ALL}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
