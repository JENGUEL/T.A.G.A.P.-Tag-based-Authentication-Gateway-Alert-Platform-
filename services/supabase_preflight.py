import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from colorama import Fore, Style, just_fix_windows_console

from config import settings


def _status(label: str, message: str) -> None:
    colors = {
        "OK": Fore.GREEN,
        "MISSING": Fore.RED,
        "SKIP": Fore.YELLOW,
        "FAIL": Fore.RED,
        "OFFLINE": Fore.YELLOW,
        "INFO": Fore.CYAN,
    }
    color = colors.get(label, Fore.WHITE) if sys.stdout.isatty() else ""
    reset = Style.RESET_ALL if color else ""
    print(f"{color}[{label}]{reset} {message}")


def main() -> int:
    just_fix_windows_console()
    print()
    print("=== Supabase startup check ===")

    required_settings = {
        "Project URL": settings.SUPABASE_URL,
        "Public API key": settings.SUPABASE_ANON_KEY,
        "Device ID": settings.TAGAP_DEVICE_UID,
        "Device token": settings.TAGAP_DEVICE_TOKEN,
    }
    for label, value in required_settings.items():
        _status("OK" if value else "MISSING", f"{label} configuration")

    if not settings.SUPABASE_URL or not settings.SUPABASE_ANON_KEY:
        _status("SKIP", "tagap-sync function check (Supabase URL or API key is missing)")
        print("       TAGAP will continue in offline-capable mode.")
        return 0

    parsed_url = urlsplit(settings.SUPABASE_URL)
    if parsed_url.scheme not in {"https", "http"} or not parsed_url.netloc:
        _status("FAIL", "Project URL is not a valid HTTP(S) URL")
        print("       TAGAP will continue in offline-capable mode.")
        return 0

    endpoint = f"{settings.SUPABASE_URL.rstrip('/')}/functions/v1/tagap-sync"
    request = Request(
        endpoint,
        headers={
            "apikey": settings.SUPABASE_ANON_KEY,
            "Origin": "http://localhost",
            "Access-Control-Request-Method": "POST",
        },
        method="OPTIONS",
    )
    try:
        with urlopen(request, timeout=5) as response:
            status_code = response.status
        if 200 <= status_code < 300:
            _status("OK", f"tagap-sync function endpoint reachable (HTTP {status_code})")
        else:
            _status("FAIL", f"tagap-sync function returned HTTP {status_code}")
    except HTTPError as exc:
        _status("FAIL", f"tagap-sync endpoint responded with HTTP {exc.code}")
    except (URLError, TimeoutError, OSError) as exc:
        reason = exc.reason if isinstance(exc, URLError) else exc
        _status("OFFLINE", f"Could not reach tagap-sync endpoint: {reason}")

    print("[INFO] This checks endpoint reachability only; authenticated sync and database RPCs")
    print("       are checked by the sync worker after startup.")
    print("       TAGAP will continue in offline-capable mode.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
