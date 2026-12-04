from contextlib import nullcontext
from pathlib import PureWindowsPath

import psutil
import pytest

from app.focus.blocker.processes import ProcessBlocker
from app.focus.domain.errors import BlockerError


class FakeProcess:
    def __init__(self, pid=100, path=r"C:\Apps\Chat.exe", user=r"PC\Anna", name=None):
        self.pid = pid
        self.path = path
        self.user = user
        self.process_name = name or PureWindowsPath(path).name
        self.terminated = False
        self.read_error = None
        self.terminate_error = None

    def oneshot(self):
        return nullcontext()

    def username(self):
        if self.read_error:
            raise self.read_error
        return self.user

    def exe(self):
        return self.path

    def name(self):
        return self.process_name

    def terminate(self):
        if self.terminate_error:
            raise self.terminate_error
        self.terminated = True


def make_blocker(processes=(), is_file=lambda _: True, **kwargs):
    return ProcessBlocker(
        processes=lambda: iter(processes),
        username=r"PC\Anna",
        own_pid=999,
        own_executables=(r"C:\TimeTracker\TimeTracker.exe",),
        windows_dir=r"C:\Windows",
        is_file=is_file,
        **kwargs,
    )


def test_full_path_and_current_user_are_required():
    match = FakeProcess(path=r"c:\APPS\CHAT.EXE", user=r"pc\ANNA")
    other_path = FakeProcess(pid=101, path=r"C:\Other\Chat.exe")
    other_user = FakeProcess(pid=102, user=r"PC\Other")
    blocker = make_blocker([match, other_path, other_user])
    blocker.apply((r"C:\Apps\Chat.exe",))
    result = blocker.poll()
    assert result.terminated == (match.pid,)
    assert match.terminated
    assert not other_path.terminated
    assert not other_user.terminated


@pytest.mark.parametrize("pid", [0, 4, 999])
def test_system_and_own_pid_are_never_terminated(pid):
    process = FakeProcess(pid=pid)
    blocker = make_blocker([process])
    blocker.apply((process.path,))
    blocker.poll()
    assert not process.terminated


@pytest.mark.parametrize(
    "path",
    [
        r"C:\TimeTracker\TimeTracker.exe",
        r"C:\Windows\System32\notepad.exe",
        r"C:\Temp\csrss.exe",
        r"C:\Temp\TASKMGR.EXE",
    ],
)
def test_protected_program_cannot_be_configured(path):
    with pytest.raises(BlockerError, match="Системные"):
        make_blocker().apply((path,))


def test_protected_process_name_is_checked_again_at_runtime():
    process = FakeProcess(name="svchost.exe")
    blocker = make_blocker([process])
    blocker.apply((process.path,))
    blocker.poll()
    assert not process.terminated


def test_missing_executable_is_reported_before_applying_rules():
    blocker = make_blocker(is_file=lambda _: False)
    with pytest.raises(BlockerError, match="не найдена"):
        blocker.apply((r"C:\Apps\Gone.exe",))
    assert not blocker.paths


def test_process_that_disappeared_or_cannot_be_read_is_skipped():
    disappeared, denied = FakeProcess(), FakeProcess(pid=101)
    disappeared.read_error = psutil.NoSuchProcess(disappeared.pid)
    denied.read_error = psutil.AccessDenied(denied.pid)
    blocker = make_blocker([disappeared, denied])
    blocker.apply((disappeared.path,))
    assert blocker.poll().terminated == ()


def test_denied_termination_is_visible_and_retried(caplog):
    process = FakeProcess()
    process.terminate_error = psutil.AccessDenied(process.pid)
    blocker = make_blocker([process])
    blocker.apply((process.path,))
    result = blocker.poll()
    assert result.issues[0].pid == process.pid
    assert "Не удалось закрыть" in result.issues[0].message
    blocker.poll()
    assert len(caplog.records) == 1
    process.terminate_error = None
    assert blocker.poll().terminated == (process.pid,)
    assert blocker.last_scan.issues == ()


def test_new_processes_are_checked_until_clear():
    processes = []
    blocker = make_blocker(processes)
    blocker.apply((r"C:\Apps\Chat.exe",))
    blocker.poll()
    process = FakeProcess()
    processes.append(process)
    assert blocker.poll().terminated == (process.pid,)
    process.terminated = False
    blocker.clear()
    blocker.poll()
    assert not process.terminated


def test_missing_drive_is_resolved_using_windows_api():
    process = FakeProcess(path=r"\Apps\Chat.exe")
    calls = []

    def image_path(pid):
        calls.append(pid)
        return r"C:\Apps\Chat.exe"

    blocker = make_blocker([process], image_path_reader=image_path)
    blocker.apply((r"C:\Apps\Chat.exe",))
    assert blocker.poll().terminated == (process.pid,)
    assert calls == [process.pid]


def test_missing_drive_does_not_guess_current_drive_or_match_other_disk():
    process = FakeProcess(path=r"\Apps\Chat.exe")
    blocker = make_blocker([process], image_path_reader=lambda _: r"D:\Apps\Chat.exe")
    blocker.apply((r"C:\Apps\Chat.exe",))
    blocker.poll()
    assert not process.terminated


def test_unreadable_windows_path_is_not_terminated():
    process = FakeProcess(path=r"\Apps\Chat.exe")

    def denied(_):
        raise PermissionError("not readable")

    blocker = make_blocker([process], image_path_reader=denied)
    blocker.apply((r"C:\Apps\Chat.exe",))
    blocker.poll()
    assert not process.terminated
