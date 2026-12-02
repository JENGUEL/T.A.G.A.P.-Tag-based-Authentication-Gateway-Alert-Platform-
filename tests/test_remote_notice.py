import asyncio

from ui.router import AppRouter


def test_urgent_notice_requires_acknowledgement_and_centers_dialog():
    class FakePage:
        width = 1280

        def __init__(self):
            self.dialog = None

        def show_dialog(self, dialog):
            self.dialog = dialog
            dialog.open = True

        def update(self):
            return None

        def run_task(self, *_args):
            raise AssertionError("Urgent notices must not auto-dismiss.")

    router = object.__new__(AppRouter)
    router.page = FakePage()
    router.remote_notice_dialog = None

    router._show_remote_notice("School notice", "Please report to the office.", "urgent", 30)

    dialog = router.page.dialog
    assert dialog is not None
    assert dialog.modal is True
    assert dialog.alignment is None
    assert dialog.actions[0].content == "Acknowledge"
    assert router.remote_notice_dialog is dialog


def test_legacy_notice_command_uses_information_defaults():
    router = object.__new__(AppRouter)
    captured = {}
    router._show_remote_notice = lambda *args: captured.setdefault("notice", args)

    result = asyncio.run(
        AppRouter._execute_remote_command(
            router,
            {
                "command_type": "show_notice",
                "payload": {
                    "message": "A test message",
                    "duration_seconds": 30,
                },
            },
        )
    )

    assert result["status"] == "applied"
    assert captured["notice"] == (
        "Message from management",
        "A test message",
        "information",
        30,
    )


def test_notice_command_rejects_unknown_urgency():
    router = object.__new__(AppRouter)
    router._show_remote_notice = lambda *_args: None

    result = asyncio.run(
        AppRouter._execute_remote_command(
            router,
            {
                "command_type": "show_notice",
                "payload": {
                    "title": "Test",
                    "message": "A test message",
                    "urgency": "critical",
                    "duration_seconds": 30,
                },
            },
        )
    )

    assert result["status"] == "rejected"
