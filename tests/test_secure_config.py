import os
import subprocess
import sys
from pathlib import Path

import pytest

from services.device_identity import ensure_device_identity
from services.secure_config import (
    _decrypt_bootstrap,
    _migrate_legacy_env,
    _validate_config,
    create_bootstrap_file,
    dotenv_values,
    load_local_config,
    save_local_config,
)


def test_bootstrap_bundle_encrypts_settings_and_requires_the_passphrase(tmp_path: Path):
    bundle_path = tmp_path / "tagap-bootstrap.enc"
    supabase_url = "https://tagap-example.supabase.co"
    public_key = "sb_publishable_example_key"
    create_bootstrap_file(supabase_url, public_key, "a-strong-provisioning-phrase", bundle_path)

    encrypted_bundle = bundle_path.read_text(encoding="utf-8")
    assert supabase_url not in encrypted_bundle
    assert public_key not in encrypted_bundle
    assert _decrypt_bootstrap(bundle_path, "a-strong-provisioning-phrase") == {
        "supabase_url": supabase_url,
        "supabase_anon_key": public_key,
        "device_uid": "",
        "device_token": "",
        "machine_fingerprint": "",
    }
    with pytest.raises(ValueError, match="passphrase is incorrect"):
        _decrypt_bootstrap(bundle_path, "a-different-provisioning-phrase")


def test_services_package_does_not_cache_settings_before_secure_startup():
    script = (
        "import os, sys; "
        "import services; "
        "assert 'config' not in sys.modules; "
        "os.environ['TAGAP_SUPABASE_URL'] = 'https://tagap-example.supabase.co'; "
        "from config import settings; "
        "assert settings.SUPABASE_URL == 'https://tagap-example.supabase.co'"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


def test_bootstrap_rejects_service_role_credentials():
    with pytest.raises(ValueError, match="secret key is not allowed"):
        _validate_config({
            "supabase_url": "https://tagap-example.supabase.co",
            "supabase_anon_key": "sb_secret_do_not_use",
        })


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI is required")
def test_local_configuration_is_dpapi_protected_and_round_trips(tmp_path: Path):
    config_path = tmp_path / "tagap-secrets.dpapi"
    config = {
        "supabase_url": "https://tagap-example.supabase.co",
        "supabase_anon_key": "sb_publishable_example_key",
        "device_uid": "TAGAP-device-one",
        "device_token": "a" * 64,
        "machine_fingerprint": "machine-hash",
    }

    save_local_config(config, config_path)

    assert b"sb_publishable_example_key" not in config_path.read_bytes()
    assert load_local_config(config_path) == config


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI is required")
def test_legacy_env_secrets_are_moved_to_dpapi_and_cleared(tmp_path: Path):
    env_path = tmp_path / ".env"
    local_path = tmp_path / "tagap-secrets.dpapi"
    env_path.write_text(
        "\n".join([
            "TAGAP_SUPABASE_URL=https://tagap-example.supabase.co",
            "TAGAP_SUPABASE_ANON_KEY=sb_publishable_example_key",
            "TAGAP_DEVICE_UID=TAGAP-device-one",
            f"TAGAP_DEVICE_TOKEN={'a' * 64}",
            "TAGAP_MACHINE_FINGERPRINT=machine-hash",
        ]),
        encoding="utf-8",
    )

    migrated = _migrate_legacy_env(env_path, local_path)

    assert migrated is not None
    assert load_local_config(local_path) == migrated
    assert all(value == "" for value in dotenv_values(env_path).values())
    assert b"sb_publishable_example_key" not in local_path.read_bytes()


def test_protected_identity_is_created_once_and_rotated_for_a_new_machine():
    secure_values: dict[str, str] = {}
    first_uid, generated = ensure_device_identity(
        machine_identifier="machine-one",
        token_factory=lambda: "a" * 64,
        uid_factory=lambda: "TAGAP-device-one",
        secure_values=secure_values,
    )
    second_uid, generated_again = ensure_device_identity(
        machine_identifier="machine-one",
        token_factory=lambda: "b" * 64,
        uid_factory=lambda: "TAGAP-device-two",
        secure_values=secure_values,
    )

    assert (first_uid, generated) == ("TAGAP-device-one", True)
    assert (second_uid, generated_again) == ("TAGAP-device-one", False)
    assert secure_values["device_token"] == "a" * 64

    next_uid, rotated = ensure_device_identity(
        machine_identifier="machine-two",
        token_factory=lambda: "c" * 64,
        uid_factory=lambda: "TAGAP-device-two",
        secure_values=secure_values,
    )
    assert (next_uid, rotated) == ("TAGAP-device-two", True)
    assert secure_values["device_token"] == "c" * 64
