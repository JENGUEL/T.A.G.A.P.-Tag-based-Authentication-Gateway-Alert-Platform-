import io
import subprocess

from services import update_manager


class _InteractiveInput(io.StringIO):
    def isatty(self):
        return True


class _Cp1252Output(io.StringIO):
    @property
    def encoding(self):
        return "cp1252"

    def write(self, value):
        value.encode(self.encoding)
        return super().write(value)


def test_update_manager_installs_available_update_with_cp1252_console(monkeypatch):
    responses = iter(
        (
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 0, "origin/main\n", ""),
            subprocess.CompletedProcess([], 0, "0\t1\n", ""),
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 0, "Already up to date.\n", ""),
        )
    )
    commands = []

    def fake_git(*arguments):
        commands.append(arguments)
        return next(responses)

    monkeypatch.setattr(update_manager, "_git", fake_git)
    monkeypatch.setattr(update_manager, "just_fix_windows_console", lambda: None)
    monkeypatch.setattr(update_manager.sys, "stdin", _InteractiveInput())
    monkeypatch.setattr(update_manager.sys, "stdout", _Cp1252Output())
    monkeypatch.setattr("builtins.input", lambda _prompt: "yes")

    assert update_manager.check_for_update()
    assert commands[-1] == ("pull", "--ff-only")
    assert "Source update installed." in update_manager.sys.stdout.getvalue()
