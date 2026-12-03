from io import StringIO

from rich.console import Console
from rich.text import Text

from services import terminal_launcher


def test_terminal_launcher_menu_exposes_the_real_actions():
    output = StringIO()
    Console(file=output, width=110).print(terminal_launcher.menu_panel())

    rendered = output.getvalue()
    for action in (
        "Launch T.A.G.A.P.",
        "System diagnostics",
        "Hardware status",
        "Configuration",
        "System logs",
        "Exit launcher",
    ):
        assert action in rendered


def test_terminal_launcher_routes_launch_choice_and_exits(monkeypatch):
    choices = iter(("1", "6"))
    launched = []
    monkeypatch.setattr(terminal_launcher, "logo_animation", lambda: None)
    monkeypatch.setattr(
        terminal_launcher,
        "prepare_secure_settings",
        lambda: ("TAGAP-test-device", False),
    )
    monkeypatch.setattr(terminal_launcher, "clear", lambda: None)
    monkeypatch.setattr(terminal_launcher, "header", lambda: Text("header"))
    monkeypatch.setattr(terminal_launcher, "status_panel", lambda: Text("status"))
    monkeypatch.setattr(terminal_launcher, "menu_panel", lambda: Text("menu"))
    monkeypatch.setattr(terminal_launcher.console, "print", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        terminal_launcher.Prompt,
        "ask",
        lambda *_args, **_kwargs: next(choices),
    )
    monkeypatch.setattr(
        terminal_launcher,
        "launch_application",
        lambda: launched.append("launch"),
    )

    assert terminal_launcher.main() == 0
    assert launched == ["launch"]


def test_terminal_launcher_logo_uses_demo_pixel_art_rendering():
    logo = terminal_launcher.logo_frame(terminal_launcher.LOGO_FRAMES - 1)
    lines = logo.plain.splitlines()

    assert len(lines) == terminal_launcher.LOGO_SIZE // 2
    assert all(len(line) == terminal_launcher.LOGO_SIZE for line in lines)
    assert all(character in " \n▀▄" for character in logo.plain)
    assert terminal_launcher.logo_pixel(19, 19, terminal_launcher.LOGO_FRAMES - 1) == (
        255,
        255,
        255,
    )
    assert terminal_launcher.logo_pixel(20, 28, terminal_launcher.LOGO_FRAMES - 1) == (
        176,
        48,
        72,
    )
