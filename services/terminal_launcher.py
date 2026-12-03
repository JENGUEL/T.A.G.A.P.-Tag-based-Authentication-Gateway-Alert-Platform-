"""Interactive Rich control center for the TAGAP kiosk launcher."""

from __future__ import annotations

import logging
import math
import subprocess
import sys
import time
from datetime import datetime
from typing import Callable

from rich import box
from rich.align import Align
from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.prompt import Prompt
from rich.style import Style
from rich.table import Table
from rich.text import Text

from services.launch_tagap import PROJECT_ROOT, prepare_secure_settings

console = Console()
BLUE, CYAN, GREEN = "bright_blue", "bright_cyan", "bright_green"
YELLOW, RED, MUTED = "bright_yellow", "bright_red", "grey62"
logger = logging.getLogger(__name__)

LOGO_RED = (176, 48, 72)
HALO_LOW = (92, 40, 56)
HALO_HIGH = (150, 72, 92)
WHITE = (255, 255, 255)
LOGO_SIZE = 40
LOGO_FRAMES = 44


def clear() -> None:
    console.clear()


def pause() -> None:
    try:
        console.input("\n[grey62]Press ENTER to return to the main menu...[/]")
    except EOFError:
        pass


def _mix(first: tuple[int, int, int], second: tuple[int, int, int], amount: float) -> tuple[int, int, int]:
    amount = max(0.0, min(1.0, amount))
    return tuple(
        int(first[index] + (second[index] - first[index]) * amount)
        for index in range(3)
    )


def _rgb(color: tuple[int, int, int]) -> str:
    return f"rgb({color[0]},{color[1]},{color[2]})"


def _ease_out(amount: float) -> float:
    return 1 - (1 - amount) ** 3


def _ease_back(amount: float) -> float:
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (amount - 1) ** 3 + c1 * (amount - 1) ** 2


def _progress(frame: int, start: int, end: int) -> float:
    return max(0.0, min(1.0, (frame - start) / (end - start)))


def logo_pixel(x: int, y: int, frame: int) -> tuple[int, int, int] | None:
    center = (LOGO_SIZE - 1) / 2
    dx, dy = x - center, y - center
    color = None

    halo_progress = _ease_out(_progress(frame, 0, 10))
    pulse = 0.5 + 0.5 * math.sin((frame - 28) * 0.45) if frame >= 28 else 0
    if math.hypot(dx, dy) <= 19.5 * halo_progress:
        color = _mix(HALO_LOW, HALO_HIGH, halo_progress * 0.5 + pulse * 0.5)

    scale = _ease_back(_progress(frame, 6, 19))
    if scale > 0.02:
        size, radius = 13 * scale, 5.5 * scale
        qx, qy = abs(dx) - (size - radius), abs(dy) - (size - radius)
        distance = math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - radius
        if distance <= 0:
            color = LOGO_RED

            if frame >= 28:
                sweep = -26 + (frame - 28) * 5
                if abs((dx + dy) - sweep) < 3:
                    color = _mix(LOGO_RED, WHITE, 0.35)

            reveal_y = -8 + 16 * _progress(frame, 17, 27)
            tx, ty = dx / scale, dy / scale
            in_bar = -7 <= tx <= 7 and -8 <= ty <= -4
            in_stem = -2 <= tx <= 2 and -8 <= ty <= 8
            if (in_bar or in_stem) and ty <= reveal_y:
                color = WHITE
    return color


def logo_frame(frame: int) -> Text:
    result = Text(no_wrap=True)
    for row in range(0, LOGO_SIZE, 2):
        for x in range(LOGO_SIZE):
            top = logo_pixel(x, row, frame)
            bottom = logo_pixel(x, row + 1, frame)
            if top is None and bottom is None:
                result.append(" ")
            elif bottom is None:
                result.append("▀", style=Style(color=_rgb(top)))
            elif top is None:
                result.append("▄", style=Style(color=_rgb(bottom)))
            else:
                result.append("▀", style=Style(color=_rgb(top), bgcolor=_rgb(bottom)))
        if row + 2 < LOGO_SIZE:
            result.append("\n")
    return result


def logo_animation() -> None:
    clear()
    console.print(
        Align.center(
            Text("T.A.G.A.P.  //  TERMINAL INITIALIZATION", style=f"bold {CYAN}")
        )
    )
    with Live(
        Align.center(logo_frame(0)),
        console=console,
        refresh_per_second=30,
        transient=not console.is_terminal,
    ) as live:
        for frame in range(LOGO_FRAMES):
            live.update(Align.center(logo_frame(frame)))
            if console.is_terminal:
                time.sleep(0.04)

    clear()
    console.print()
    console.print(Align.center(logo_frame(LOGO_FRAMES - 1)))
    console.print(
        Align.center(
            Panel(
                Align.center(
                    Text.assemble(
                        ("T.A.G.A.P.", f"bold {CYAN}"),
                        ("\n\nTECHNOLOGY-ASSISTED GUIDANCE AND ALERT PLATFORM", f"bold {MUTED}"),
                        ("\nCLASSROOM EMERGENCY RESPONSE SYSTEM", BLUE),
                    )
                ),
                border_style=BLUE,
                box=box.DOUBLE,
                padding=(1, 5),
            )
        )
    )
    console.print(Align.center(Text("St. Mary's Academy of Palo, Leyte, Inc.", style=MUTED)))
    console.print(
        Align.center(
            Text("Built with care by Miguel Mamerto O. Dinglasa", style="grey50")
        )
    )
    if console.is_terminal:
        time.sleep(0.7)


def header() -> Panel:
    return Panel(
        Align.center(
            Text.assemble(
                ("T.A.G.A.P.", f"bold {CYAN}"),
                ("  /  TERMINAL CONTROL CENTER\n", "bold white"),
                ("TECHNOLOGY-ASSISTED GUIDANCE AND ALERT PLATFORM", MUTED),
            )
        ),
        border_style=BLUE,
        box=box.DOUBLE,
        padding=(1, 2),
    )


def _status_rows() -> list[tuple[str, str, str]]:
    from config import settings
    from services.boot_service import get_system_status

    rows = [
        ("Application", f"[{GREEN}]READY[/]", "Kiosk launcher is running"),
        (
            "Python runtime",
            f"[{GREEN}]AVAILABLE[/]",
            f"Python {sys.version_info.major}.{sys.version_info.minor}",
        ),
    ]

    try:
        system_status = get_system_status()
        database = system_status["database"]
        database_detail = str(database["detail"])
        if database["connected"]:
            database_state, database_color = "HEALTHY", GREEN
        elif "no such table" in database_detail.casefold():
            database_state, database_color = "NOT INITIALIZED", YELLOW
        else:
            database_state, database_color = "ERROR", RED
        rows.append((
            "Database",
            f"[{database_color}]{database_state}[/]",
            database_detail,
        ))
        for key, label in (("rfid", "RFID reader"), ("gsm", "GSM modem")):
            device = system_status[key]
            state = str(device["state"])
            color = YELLOW if state == "SIMULATED" else GREEN if device["connected"] else RED
            rows.append((label, f"[{color}]{state}[/]", str(device["detail"])))
    except Exception as exc:
        logger.exception("Could not read the kiosk system status")
        rows.append(("Local services", f"[{RED}]ERROR[/]", str(exc)))

    rows.append((
        "Supabase sync",
        f"[{GREEN}]CONFIGURED[/]" if settings.device_sync_enabled else f"[{YELLOW}]OFFLINE MODE[/]",
        "Network and authenticated sync checked by startup worker"
        if settings.device_sync_enabled
        else "No protected Supabase device credentials loaded",
    ))
    return rows


def status_panel() -> Panel:
    table = Table(box=box.SIMPLE, expand=True, header_style=f"bold {CYAN}")
    table.add_column("COMPONENT")
    table.add_column("STATUS")
    table.add_column("DETAIL", style=MUTED)
    for component, status, detail in _status_rows():
        table.add_row(component, status, detail)
    return Panel(table, title="[bold white]SYSTEM OVERVIEW[/]", border_style="grey30")


def menu_panel() -> Panel:
    table = Table(box=box.SIMPLE, expand=True, show_header=False, padding=(0, 1))
    table.add_column("KEY", style=f"bold {CYAN}", width=7, justify="center")
    table.add_column("ACTION", style="bold white")
    table.add_column("DESCRIPTION", style=MUTED)
    for key, action, description in (
        ("1", "Launch T.A.G.A.P.", "Open the kiosk application"),
        ("2", "System diagnostics", "Run real preflight and connectivity checks"),
        ("3", "Hardware status", "Inspect RFID and GSM connectivity"),
        ("4", "Configuration", "View non-secret launcher settings"),
        ("5", "System logs", "Read recent local TAGAP events"),
        ("6", "Exit launcher", "Close the terminal control center"),
    ):
        table.add_row(f"[{key}]", action, description)
    return Panel(table, title="[bold white]MAIN MENU[/]", border_style=BLUE)


def _show_rows(title: str, rows: list[tuple[str, str, str]]) -> None:
    table = Table(box=box.ROUNDED, border_style=BLUE, expand=True)
    table.add_column("CHECK", style="bold white")
    table.add_column("RESULT")
    table.add_column("DETAIL", style=MUTED)
    for name, result, detail in rows:
        table.add_row(name, result, detail)
    console.print(Panel(table, title=f"[bold white]{title}[/]", border_style=BLUE))


def diagnostics() -> None:
    from core.logger import setup_logger
    from services.boot_service import run_preflight_checks
    from services import reset_services
    from services.supabase_preflight import main as check_supabase

    setup_logger()
    clear()
    console.print(Panel(
        "[bold white]REAL SYSTEM DIAGNOSTICS[/]\n"
        "[grey62]Runs the actual TAGAP preflight for the current hardware/simulation settings, "
        "checks Supabase endpoint reachability, and sends no SMS.[/]",
        border_style=BLUE,
    ))
    def report_progress(message: str) -> None:
        console.print(f"  [{CYAN}]…[/] {message}")

    errors: list[str] = []
    try:
        errors = run_preflight_checks(
            progress_callback=report_progress,
        )
    except Exception as exc:
        logger.exception("System diagnostics could not complete")
        errors.append(f"Diagnostics stopped unexpectedly: {exc}")
    finally:
        reset_services()

    rows = [
        (
            "Application preflight",
            f"[{GREEN}]PASSED[/]" if not errors else f"[{RED}]ISSUES[/]",
            "Database/source/hardware checks passed"
            if not errors
            else "; ".join(errors),
        ),
    ]
    _show_rows("PREFLIGHT RESULTS", rows)
    console.print("\n[bold bright_cyan]SUPABASE ENDPOINT CHECK[/]")
    check_supabase()
    pause()


def hardware_status() -> None:
    clear()
    rows = _status_rows()
    hardware_rows = [row for row in rows if row[0] in {"RFID reader", "GSM modem"}]
    _show_rows("HARDWARE STATUS", hardware_rows)
    console.print(
        f"\n[{MUTED}]Hardware status reports verified connection state; "
        "it does not send SMS or open new serial connections.[/]"
    )
    pause()


def configuration() -> None:
    from config import settings
    from services.secure_config import LOCAL_CONFIG_PATH

    clear()
    table = Table(title="LAUNCHER CONFIGURATION", box=box.ROUNDED, border_style=BLUE)
    table.add_column("SETTING", style="bold white")
    table.add_column("VALUE", style=CYAN)
    table.add_row("Mode", "SIMULATION" if settings.USE_MOCK_RFID or settings.USE_MOCK_SMS else "HARDWARE")
    table.add_row("Application", settings.APP_NAME)
    table.add_row("UI framework", "Flet")
    table.add_row("Database", str(settings.db_path))
    table.add_row("RFID", f"{'SIMULATED' if settings.USE_MOCK_RFID else settings.RFID_PORT} @ {settings.RFID_BAUDRATE}")
    table.add_row("GSM", f"{'SIMULATED' if settings.USE_MOCK_SMS else settings.GSM_PORT} @ {settings.GSM_BAUDRATE}")
    table.add_row("Supabase", "Configured" if settings.device_sync_enabled else "Offline mode")
    table.add_row("Protected local settings", "Available" if LOCAL_CONFIG_PATH.is_file() else "Not created")
    table.add_row("Source updates", "Optional clean fast-forward via Git")
    table.add_row("Current time", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    console.print(table)
    console.print(f"\n[{MUTED}]Credentials and device tokens are never displayed here.[/]")
    pause()


def logs() -> None:
    from config import settings

    clear()
    log_path = settings.log_path
    console.print(Panel("[bold white]RECENT SYSTEM LOGS[/]", border_style=BLUE))
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-15:]
    except FileNotFoundError:
        lines = []
    except OSError as exc:
        logger.exception("Could not read the TAGAP log file")
        console.print(Panel(f"[bright_red]Could not read log file:[/] {exc}", border_style=RED))
        pause()
        return

    if not lines:
        console.print(f"[{MUTED}]No local log entries are available yet.[/]")
    else:
        for line in lines:
            console.print(Text(line, style=MUTED))
    console.print(f"\n[{MUTED}]Log file: {log_path}[/]")
    pause()


def launch_application() -> None:
    clear()
    console.print(Panel("[bold white]LAUNCHING T.A.G.A.P. KIOSK[/]", border_style=BLUE))
    try:
        result = subprocess.run(
            [sys.executable, "-m", "services.launch_tagap"],
            cwd=PROJECT_ROOT,
            check=False,
        )
    except OSError as exc:
        logger.exception("Could not start the TAGAP kiosk application")
        console.print(Panel(f"[bright_red]Could not launch TAGAP:[/] {exc}", border_style=RED))
        pause()
        return
    if result.returncode:
        console.print(Panel(
            f"[bright_red]TAGAP exited with code {result.returncode}.[/]\n"
            "Review the startup output above.",
            border_style=RED,
        ))
    else:
        console.print(Panel("[bright_green]TAGAP kiosk closed normally.[/]", border_style=GREEN))
    pause()


def main() -> int:
    logo_animation()
    try:
        device_uid, generated = prepare_secure_settings()
    except (OSError, RuntimeError, ValueError) as exc:
        console.print(Panel(f"[bright_red]Startup configuration failed:[/] {exc}", border_style=RED))
        return 1

    identity_state = "New device identity created" if generated else "Saved device identity loaded"
    console.print(f"[{GREEN}]{identity_state}[/]  [{CYAN}]{device_uid}[/]")

    actions: dict[str, Callable[[], None]] = {
        "1": launch_application,
        "2": diagnostics,
        "3": hardware_status,
        "4": configuration,
        "5": logs,
    }

    while True:
        clear()
        console.print(header())
        console.print()
        console.print(status_panel())
        console.print()
        console.print(menu_panel())
        console.print()
        try:
            choice = Prompt.ask(
                f"[bold {CYAN}]SELECT OPTION[/]",
                choices=["1", "2", "3", "4", "5", "6"],
                default="1",
                show_choices=False,
            )
        except EOFError:
            choice = "6"

        if choice == "6":
            clear()
            console.print(Align.center(Panel(
                "[bold bright_cyan]T.A.G.A.P.[/]\n\n"
                "[grey62]Terminal session closed. Thank you.[/]",
                border_style=BLUE,
                box=box.DOUBLE,
                padding=(1, 5),
            )))
            return 0
        actions[choice]()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        console.print("\n[bright_yellow]Launcher interrupted by user.[/]")
        raise SystemExit(130)
