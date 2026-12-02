import asyncio

import flet as ft
import pytest

from ui import router as router_module


@pytest.fixture(autouse=True)
def isolate_admin_pin_storage(monkeypatch):
    monkeypatch.setattr(router_module.AdminPinRepository, "has_pin", lambda *_args: False)
    monkeypatch.setattr(router_module.AdminPinRepository, "verify_pin", lambda *_args: False)
    monkeypatch.setattr(router_module.AdminPinRepository, "save_pin", lambda *_args: None)


class FakePage:
    def __init__(self):
        self.views = []
        self.dialog = None
        self.pop_dialog_calls = 0

    def show_dialog(self, dialog):
        self.dialog = dialog

    def pop_dialog(self):
        self.pop_dialog_calls += 1

    def update(self):
        return None


def _walk(control):
    yield control
    for child in getattr(control, "controls", []) or []:
        yield from _walk(child)
    for child in getattr(control, "actions", []) or []:
        yield from _walk(child)
    content = getattr(control, "content", None)
    if content is not None:
        yield from _walk(content)


def _enter_admin_pin(dialog, pin):
    keys = {
        control.data.rsplit("-", 1)[-1]: control
        for control in _walk(dialog)
        if isinstance(getattr(control, "data", None), str)
        and control.data.startswith("admin-pin-digit-")
    }
    for digit in pin:
        keys[digit].on_click(None)
    dialog.actions[1].on_click(None)


@pytest.fixture
def audio_calls(monkeypatch):
    calls = {"beep": 0, "error": 0}
    monkeypatch.setattr(
        router_module.AudioService,
        "beep",
        lambda: calls.__setitem__("beep", calls["beep"] + 1),
    )
    monkeypatch.setattr(
        router_module.AudioService,
        "error",
        lambda: calls.__setitem__("error", calls["error"] + 1),
    )
    return calls


def test_reader_monitor_routes_to_settings_when_admin_card_is_missing(monkeypatch):
    router = object.__new__(router_module.AppRouter)
    router.page = FakePage()
    router.room_id = 1
    opened = []
    router.show_admin = opened.append
    monkeypatch.setattr(
        router_module.CardRepository,
        "has_active_admin_card",
        lambda _: False,
    )
    monkeypatch.setattr(router_module.Toast, "show", lambda *_args, **_kwargs: None)

    router.show_reader_monitor()

    assert opened == ["Settings"]
    assert router.page.dialog is None


def test_reader_monitor_requires_a_registered_admin_card_scan(monkeypatch, audio_calls):
    router = object.__new__(router_module.AppRouter)
    router.page = FakePage()
    router.room_id = 1
    router.in_admin_mode = False
    router.current_alert = None
    router.reader_monitor_auth_pending = False
    router.reader_monitor_auth_dialog = None
    router.reader_monitor_auth_status = None
    opened = []
    router.show_admin = opened.append
    monkeypatch.setattr(
        router_module.CardRepository,
        "has_active_admin_card",
        lambda _: True,
    )
    monkeypatch.setattr(
        router_module.CardRepository,
        "is_active_admin_uid",
        lambda _room_id, uid: uid == "ADMIN-UID",
    )
    monkeypatch.setattr(
        router_module.AlertService,
        "record_operational_event",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(router_module.Toast, "show", lambda *_args, **_kwargs: None)

    router.show_reader_monitor()
    assert router.reader_monitor_auth_pending is True
    router.handle_card_scan("NON-ADMIN-UID")
    assert opened == []
    router.handle_card_scan("ADMIN-UID")

    assert opened == ["Reader Monitor"]
    assert router.reader_monitor_auth_pending is False
    assert router.page.pop_dialog_calls == 1
    assert audio_calls == {"beep": 2, "error": 1}


def test_admin_pin_opens_admin_page_with_the_configured_pin(monkeypatch):
    router = object.__new__(router_module.AppRouter)
    router.page = FakePage()
    router.in_admin_mode = False
    router.admin_authorized = False
    router.admin_pin_failed_attempts = 0
    router.admin_pin_locked_until = 0.0
    opened = []
    router.show_admin = opened.append
    monkeypatch.setattr(router_module.settings, "ADMIN_DEFAULT_PIN", "0601")

    router.show_admin_pin_dialog()
    dialog = router.page.dialog
    _enter_admin_pin(dialog, "0601")

    assert opened == ["Room Device"]
    assert router.admin_authorized is True
    assert router.page.pop_dialog_calls == 1


def test_admin_pin_setup_rejects_the_development_default(monkeypatch):
    router = object.__new__(router_module.AppRouter)
    router.page = FakePage()
    router.in_admin_mode = False
    router.admin_authorized = False
    router.admin_pin_failed_attempts = 0
    router.admin_pin_locked_until = 0.0
    opened = []
    router.show_admin = opened.append
    monkeypatch.setattr(router_module.settings, "ADMIN_DEFAULT_PIN", "1234")
    monkeypatch.setattr(router_module, "dotenv_values", lambda _path: {})

    router.show_admin_pin_dialog()
    dialog = router.page.dialog
    _enter_admin_pin(dialog, "1234")

    assert opened == []
    assert router.admin_authorized is False
    pin_error = next(
        control
        for control in _walk(dialog)
        if getattr(control, "data", None) == "admin-pin-error"
    )
    assert "private 4-digit PIN" in pin_error.value


def test_admin_pin_can_be_set_from_the_access_prompt(monkeypatch):
    router = object.__new__(router_module.AppRouter)
    router.page = FakePage()
    router.in_admin_mode = False
    router.admin_authorized = False
    router.admin_pin_failed_attempts = 0
    router.admin_pin_locked_until = 0.0
    opened = []
    saved = []
    router.show_admin = opened.append
    monkeypatch.setattr(router_module.settings, "ADMIN_DEFAULT_PIN", "1234")
    monkeypatch.setattr(router_module, "dotenv_values", lambda _path: {})
    monkeypatch.setattr(
        router_module.AdminPinRepository,
        "save_pin",
        lambda pin: saved.append(pin),
    )

    router.show_admin_pin_dialog()
    dialog = router.page.dialog
    _enter_admin_pin(dialog, "0601")
    pin_prompt = next(
        control
        for control in _walk(dialog)
        if isinstance(control, ft.Text) and control.value == "Re-enter the PIN to confirm"
    )
    assert pin_prompt.value == "Re-enter the PIN to confirm"
    _enter_admin_pin(dialog, "0601")

    assert saved == ["0601"]
    assert opened == ["Room Device"]
    assert router.admin_authorized is True


def test_admin_pin_setup_requires_matching_confirmation(monkeypatch):
    router = object.__new__(router_module.AppRouter)
    router.page = FakePage()
    router.in_admin_mode = False
    router.admin_authorized = False
    router.admin_pin_failed_attempts = 0
    router.admin_pin_locked_until = 0.0
    opened = []
    saved = []
    router.show_admin = opened.append
    monkeypatch.setattr(router_module.settings, "ADMIN_DEFAULT_PIN", "1234")
    monkeypatch.setattr(router_module, "dotenv_values", lambda _path: {})
    monkeypatch.setattr(
        router_module.AdminPinRepository,
        "save_pin",
        lambda pin: saved.append(pin),
    )

    router.show_admin_pin_dialog()
    _enter_admin_pin(router.page.dialog, "0601")
    _enter_admin_pin(router.page.dialog, "0602")

    pin_error = next(
        control
        for control in _walk(router.page.dialog)
        if getattr(control, "data", None) == "admin-pin-error"
    )
    assert "did not match" in pin_error.value
    assert saved == []
    assert opened == []
    assert router.admin_authorized is False


def test_admin_pin_dialog_verifies_a_saved_local_pin(monkeypatch):
    router = object.__new__(router_module.AppRouter)
    router.page = FakePage()
    router.in_admin_mode = False
    router.admin_authorized = False
    router.admin_pin_failed_attempts = 0
    router.admin_pin_locked_until = 0.0
    opened = []
    saved = []
    router.show_admin = opened.append
    monkeypatch.setattr(
        router_module.AdminPinRepository,
        "has_pin",
        lambda *_args: True,
    )
    monkeypatch.setattr(
        router_module.AdminPinRepository,
        "verify_pin",
        lambda pin: pin == "0601",
    )
    monkeypatch.setattr(
        router_module.AdminPinRepository,
        "save_pin",
        lambda pin: saved.append(pin),
    )

    router.show_admin_pin_dialog()
    _enter_admin_pin(router.page.dialog, "0601")

    assert opened == ["Room Device"]
    assert router.admin_authorized is True
    assert saved == []


def test_admin_pin_falls_back_to_the_project_env_when_imported_setting_is_stale(
    monkeypatch,
):
    router = object.__new__(router_module.AppRouter)
    router.page = FakePage()
    router.in_admin_mode = False
    router.admin_authorized = False
    router.admin_pin_failed_attempts = 0
    router.admin_pin_locked_until = 0.0
    opened = []
    router.show_admin = opened.append
    monkeypatch.setattr(router_module.settings, "ADMIN_DEFAULT_PIN", "1234")
    monkeypatch.setattr(
        router_module,
        "dotenv_values",
        lambda _path: {"ADMIN_DEFAULT_PIN": "0601"},
    )

    router.show_admin_pin_dialog()
    _enter_admin_pin(router.page.dialog, "0601")

    assert opened == ["Room Device"]
    assert router.admin_authorized is True


def test_admin_pin_locks_after_five_incorrect_attempts(monkeypatch):
    router = object.__new__(router_module.AppRouter)
    router.page = FakePage()
    router.in_admin_mode = False
    router.admin_authorized = False
    router.admin_pin_failed_attempts = 0
    router.admin_pin_locked_until = 0.0
    opened = []
    router.show_admin = opened.append
    monkeypatch.setattr(router_module.settings, "ADMIN_DEFAULT_PIN", "0601")

    router.show_admin_pin_dialog()
    dialog = router.page.dialog
    pin_error = next(
        control
        for control in _walk(dialog)
        if getattr(control, "data", None) == "admin-pin-error"
    )
    for _ in range(5):
        _enter_admin_pin(dialog, "0000")

    _enter_admin_pin(dialog, "0601")

    assert opened == []
    assert router.admin_authorized is False
    assert "Too many attempts" in pin_error.value


def test_mock_admin_card_does_not_bypass_admin_pin_when_no_card_is_registered(
    monkeypatch,
):
    router = object.__new__(router_module.AppRouter)
    router.page = FakePage()
    router.current_alert = None
    router.room_id = 1
    router.reader_monitor_auth_pending = False
    router.in_admin_mode = False
    router.card_registration_session = None
    router.admin_pin_failed_attempts = 0
    router.admin_pin_locked_until = 0.0
    monkeypatch.setattr(router_module.settings, "USE_MOCK_RFID", True)
    monkeypatch.setattr(
        router_module.CardRepository,
        "has_active_admin_card",
        lambda _room_id: False,
    )
    monkeypatch.setattr(
        router_module.AlertService,
        "record_operational_event",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        router_module.Toast,
        "show",
        lambda *_args, **_kwargs: None,
    )
    router.show_admin = lambda *_args: pytest.fail("mock card bypassed PIN access")

    router.handle_card_scan("CARD-ADMIN-0001")


def test_card_enrollment_requires_confirmation_and_a_matching_second_scan(
    monkeypatch, audio_calls
):
    router = object.__new__(router_module.AppRouter)
    router.page = FakePage()
    router.room_id = 1
    router.current_alert = None
    router.in_admin_mode = True
    router.current_admin_section = "Settings"
    router.reader_monitor_auth_pending = False
    router.card_registration_session = None
    saved = []
    refreshed = []
    monkeypatch.setattr(
        router_module.AlertService,
        "record_operational_event",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        router_module.CardRepository,
        "register",
        lambda *args: saved.append(args),
    )
    monkeypatch.setattr(
        router_module.CardRepository,
        "is_active_admin_uid",
        lambda *_args: False,
    )
    monkeypatch.setattr(
        router_module.CardCategoryRepository,
        "get_active",
        lambda: ["ONGOING", "END"],
    )
    monkeypatch.setattr(
        router,
        "_refresh_admin_content",
        lambda section: refreshed.append(section),
    )
    monkeypatch.setattr(router_module.Toast, "show", lambda *_args, **_kwargs: None)

    router._begin_card_registration("ONGOING")
    dialog = router.page.dialog
    router.handle_card_scan("04AABBCC")
    assert router.card_registration_session["stage"] == "confirm_first"
    assert "ONGOING" in dialog.content.content.controls[1].value
    dialog.actions[1].on_click(None)

    router.handle_card_scan("DIFFERENT")
    assert router.card_registration_session["stage"] == "scan_second"
    assert saved == []
    router.handle_card_scan("04AABBCC")
    assert router.card_registration_session["stage"] == "ready"
    assert saved == []

    asyncio.run(dialog.actions[1].on_click(None))

    assert saved[0][0:2] == (1, "04AABBCC")
    assert saved[0][2] == "ONGOING"
    assert router.card_registration_session is None
    assert refreshed == ["Settings"]
    assert router.page.pop_dialog_calls == 1
    assert audio_calls == {"beep": 3, "error": 1}


def test_scanning_active_admin_card_exits_admin_to_kiosk(monkeypatch, audio_calls):
    router = object.__new__(router_module.AppRouter)
    router.page = FakePage()
    router.page.dialog = object()
    router.current_alert = None
    router.in_admin_mode = True
    router.room_id = 1
    router.reader_monitor_auth_pending = False
    router.card_registration_session = None
    exited = []
    router.exit_admin = lambda: exited.append(True)
    monkeypatch.setattr(
        router_module.CardRepository,
        "is_active_admin_uid",
        lambda room_id, uid: room_id == 1 and uid == "ADMIN-UID",
    )
    monkeypatch.setattr(
        router_module.AlertService,
        "record_operational_event",
        lambda *_args, **_kwargs: None,
    )

    router.handle_card_scan("ADMIN-UID")

    assert exited == [True]
    assert router.page.pop_dialog_calls == 1
    assert audio_calls == {"beep": 1, "error": 0}


def test_admin_card_exit_cancels_pending_card_registration(monkeypatch):
    router = object.__new__(router_module.AppRouter)
    router.current_alert = None
    router.in_admin_mode = True
    router.room_id = 1
    router.reader_monitor_auth_pending = False
    router.card_registration_session = {"stage": "scan_first"}
    actions = []
    router._cancel_card_registration = lambda: actions.append("cancel")
    router.exit_admin = lambda: actions.append("exit")
    monkeypatch.setattr(
        router_module.CardRepository,
        "is_active_admin_uid",
        lambda *_args: True,
    )
    monkeypatch.setattr(
        router_module.AlertService,
        "record_operational_event",
        lambda *_args, **_kwargs: None,
    )

    router.handle_card_scan("ADMIN-UID")

    assert actions == ["cancel", "exit"]


def test_admin_rfid_listener_starts_on_admin_views():
    router = object.__new__(router_module.AppRouter)
    router.in_admin_mode = True
    router.reader_monitor = None

    class FakeListener:
        is_running = False

        def start(self):
            self.is_running = True

    router.rfid_listener = FakeListener()

    asyncio.run(router._start_admin_rfid_listener())

    assert router.rfid_listener.is_running is True


def test_exit_admin_does_not_start_a_second_active_listener():
    router = object.__new__(router_module.AppRouter)
    router.in_admin_mode = True
    router.admin_authorized = True
    router.body_host = object()
    router.room_device_controls = {}
    router.room_device_scan_test_armed = False
    router.reader_monitor = None
    router.rfid_listener = type(
        "ActiveListener",
        (),
        {"is_running": True, "start": lambda _self: pytest.fail("duplicate listener")},
    )()
    shown = []
    router.show_standby = lambda: shown.append(True)

    router.exit_admin()

    assert shown == [True]
