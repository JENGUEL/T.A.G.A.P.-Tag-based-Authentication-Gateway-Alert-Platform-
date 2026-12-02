from urllib.error import URLError

from config import settings
from services import supabase_preflight


def _configure_supabase(monkeypatch):
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(settings, "SUPABASE_ANON_KEY", "public-key")
    monkeypatch.setattr(settings, "TAGAP_DEVICE_UID", "TAGAP-ROOM-01")
    monkeypatch.setattr(settings, "TAGAP_DEVICE_TOKEN", "a" * 64)


def test_preflight_reports_function_reachability_without_printing_secrets(monkeypatch, capsys):
    _configure_supabase(monkeypatch)
    captured = {}

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def sender(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr(supabase_preflight, "urlopen", sender)

    assert supabase_preflight.main() == 0

    output = capsys.readouterr().out
    assert "[OK] tagap-sync function endpoint reachable (HTTP 200)" in output
    assert "authenticated sync and database RPCs" in output
    assert "public-key" not in output
    assert "a" * 64 not in output
    assert captured["request"].get_method() == "OPTIONS"
    assert captured["timeout"] == 5


def test_preflight_reports_offline_but_allows_startup(monkeypatch, capsys):
    _configure_supabase(monkeypatch)

    def sender(_request, timeout):
        raise URLError("offline")

    monkeypatch.setattr(supabase_preflight, "urlopen", sender)

    assert supabase_preflight.main() == 0

    output = capsys.readouterr().out
    assert "[OFFLINE] Could not reach tagap-sync endpoint: offline" in output
    assert "TAGAP will continue in offline-capable mode." in output
