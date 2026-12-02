from pathlib import Path

from dotenv import dotenv_values

from services.device_identity import ensure_device_identity


def test_identity_is_created_once_and_stays_stable_on_the_same_machine(tmp_path: Path):
    env_path = tmp_path / ".env"
    env_path.write_text(
        "# Existing project configuration\nTAGAP_SUPABASE_URL=https://example.supabase.co\n",
        encoding="utf-8",
    )
    token = "a" * 64
    uid = "TAGAP-device-one"

    first_uid, generated = ensure_device_identity(
        env_path,
        machine_identifier="machine-one",
        token_factory=lambda: token,
        uid_factory=lambda: uid,
    )
    second_uid, generated_again = ensure_device_identity(
        env_path,
        machine_identifier="machine-one",
        token_factory=lambda: "b" * 64,
        uid_factory=lambda: "TAGAP-device-two",
    )

    saved = dotenv_values(env_path)
    assert first_uid == second_uid == uid
    assert generated is True
    assert generated_again is False
    assert saved["TAGAP_DEVICE_TOKEN"] == token
    assert saved["TAGAP_MACHINE_FINGERPRINT"] != "machine-one"
    assert saved["TAGAP_SUPABASE_URL"] == "https://example.supabase.co"
    assert "# Existing project configuration" in env_path.read_text(encoding="utf-8")


def test_identity_rotates_when_the_machine_fingerprint_changes(tmp_path: Path):
    env_path = tmp_path / ".env"
    ensure_device_identity(
        env_path,
        machine_identifier="machine-one",
        token_factory=lambda: "a" * 64,
        uid_factory=lambda: "TAGAP-device-one",
    )

    uid, generated = ensure_device_identity(
        env_path,
        machine_identifier="machine-two",
        token_factory=lambda: "b" * 64,
        uid_factory=lambda: "TAGAP-device-two",
    )

    saved = dotenv_values(env_path)
    assert generated is True
    assert uid == "TAGAP-device-two"
    assert saved["TAGAP_DEVICE_TOKEN"] == "b" * 64
