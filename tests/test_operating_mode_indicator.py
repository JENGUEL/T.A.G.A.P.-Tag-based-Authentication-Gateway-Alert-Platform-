import flet as ft
import pytest

from config import settings
from ui.screens.standby import build_standby_screen


class FakePage:
    width = 837
    height = 800

    def run_task(self, _handler, *_args):
        return None


def _walk(control):
    yield control
    for child in getattr(control, "controls", []) or []:
        yield from _walk(child)
    content = getattr(control, "content", None)
    if content is not None:
        yield from _walk(content)


@pytest.mark.parametrize(
    (
        "mock_rfid",
        "mock_sms",
        "developer_mode",
        "reader_connected",
        "sms_connected",
        "expected_label",
        "expected_color",
    ),
    [
        (True, True, False, False, False, "SIMULATION MODE", "#D9A05B"),
        (False, False, False, False, False, "READER OFFLINE", "#BA384B"),
        (False, False, False, True, False, "DEGRADED MODE", "#D9A05B"),
        (False, False, False, True, True, "REAL HARDWARE", "#397E68"),
        (True, True, True, True, True, "DEVELOPER MODE", "#3976D8"),
        (True, False, False, False, True, "MIXED MODE", "#D9A05B"),
    ],
)
def test_standby_indicator_distinguishes_operating_modes(
    monkeypatch,
    mock_rfid,
    mock_sms,
    developer_mode,
    reader_connected,
    sms_connected,
    expected_label,
    expected_color,
):
    monkeypatch.setattr(settings, "USE_MOCK_RFID", mock_rfid)
    monkeypatch.setattr(settings, "USE_MOCK_SMS", mock_sms)
    controls = []

    build_standby_screen(
        FakePage(),
        lambda _uid: None,
        developer_mode=developer_mode,
        rfid_connected=reader_connected,
        sms_connected=sms_connected,
        on_mode_controls=lambda text, dot, icon: controls.extend([text, dot, icon]),
    )

    assert controls[0].value == expected_label
    assert controls[0].color == expected_color
    assert controls[1].bgcolor == expected_color


def test_standby_shows_an_admin_pin_action():
    calls = []

    view, _, _ = build_standby_screen(
        FakePage(),
        lambda _uid: None,
        on_admin_pin=lambda: calls.append(True),
    )
    button = next(
        control
        for control in _walk(view)
        if isinstance(control, ft.TextButton) and control.content == "Admin PIN"
    )

    button.on_click(None)

    assert calls == [True]


def test_supabase_and_viewer_status_are_compact_tooltipped_dots():
    controls = []

    build_standby_screen(
        FakePage(),
        lambda _uid: None,
        sync_status="connected",
        management_viewing=True,
        on_sync_status_controls=lambda *items: controls.extend(items),
    )

    cloud_dot, viewer_dot, status_container = controls
    assert cloud_dot.tooltip == "Supabase connected"
    assert viewer_dot.tooltip == "Management is viewing"
    assert len(status_container.content.controls) == 2
    assert status_container.content.controls == [cloud_dot, viewer_dot]
