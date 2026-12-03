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


def test_update_manager_stashes_dirty_checkout_before_resetting_to_remote(monkeypatch):
    responses = iter(
        (
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 0, "origin/main\n", ""),
            subprocess.CompletedProcess([], 0, "0\t1\n", ""),
            subprocess.CompletedProcess([], 0, " M run_tagap.bat\n", ""),
            subprocess.CompletedProcess([], 0, "Saved working directory\n", ""),
            subprocess.CompletedProcess([], 0, "HEAD is now at abc1234\n", ""),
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
    assert ("stash", "push", "--include-untracked", "-m", "TAGAP backup before source update") in commands
    assert commands[-1] == ("reset", "--hard", "origin/main")
    assert "saved in Git stash" in update_manager.sys.stdout.getvalue()
