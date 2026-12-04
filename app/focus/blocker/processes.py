"""Чёрный/белый список exe, с защитой Windows, приложения и служб."""

import logging
import ntpath
import os
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

import psutil

from app.focus.blocker.windows_image import query_image_path, query_session_id
from app.focus.domain.errors import BlockerError
from app.focus.domain.models import ListMode
from app.focus.domain.rules import normalize_app_path

logger = logging.getLogger(__name__)
PROTECTED_NAMES = frozenset(
    {
        "system",
        "registry",
        "smss.exe",
        "csrss.exe",
        "wininit.exe",
        "winlogon.exe",
        "services.exe",
        "lsass.exe",
        "svchost.exe",
        "dwm.exe",
        "explorer.exe",
        "taskmgr.exe",
    }
)


@dataclass(frozen=True)
class ProcessIssue:
    pid: int
    path: str
    message: str


@dataclass(frozen=True)
class ScanResult:
    terminated: tuple[int, ...] = ()
    issues: tuple[ProcessIssue, ...] = ()


class ProcessBlocker:
    def __init__(
        self,
        *,
        processes: Callable[[], Iterable[psutil.Process]] = psutil.process_iter,
        username: str | None = None,
        own_pid: int | None = None,
        own_executables: Sequence[str] | None = None,
        windows_dir: str | None = None,
        is_file: Callable[[str], bool] | None = None,
        image_path_reader: Callable[[int], str] = query_image_path,
        session_id_reader: Callable[[int], int | None] = query_session_id,
        protected_pids: Sequence[int] | None = None,
    ) -> None:
        self._processes = processes
        self._username = (
            username if username is not None else psutil.Process().username()
        ).casefold()
        self._own_pid = own_pid if own_pid is not None else os.getpid()
        if own_executables is None:
            own_executables = (sys.executable, psutil.Process().exe())
        self._own_executables = {ntpath.normcase(ntpath.normpath(p)) for p in own_executables}
        self._windows_dir = PureWindowsPath(
            windows_dir or os.environ.get("SystemRoot", r"C:\Windows")
        )
        self._is_file = is_file or (lambda path: Path(path).is_file())
        self._image_path_reader = image_path_reader
        self._session_id_reader = session_id_reader
        self._session_id: int | None = None
        self._protect_ancestors = protected_pids is None and own_pid is None
        self._base_protected_pids = frozenset({0, 4, self._own_pid, *(protected_pids or ())})
        self._protected_pids = self._base_protected_pids
        self.paths: frozenset[str] = frozenset()
        self.mode = ListMode.BLACK
        self.last_scan = ScanResult()

    def _protected_path(self, path: str) -> bool:
        value = PureWindowsPath(path)
        return (
            path in self._own_executables
            or value.name.casefold() in PROTECTED_NAMES
            or value.is_relative_to(self._windows_dir)
        )

    def validate(
        self, values: Sequence[str], *, mode: ListMode = ListMode.BLACK
    ) -> tuple[str, ...]:
        try:
            mode = ListMode(mode)
        except (ValueError, TypeError) as exc:
            raise BlockerError("Неизвестный режим списка программ") from exc
        if mode is ListMode.WHITE:
            if not values:
                raise BlockerError("Добавьте хотя бы одну разрешённую программу")
            self._interactive_session()
            self._white_protected_pids()
        paths = tuple(dict.fromkeys(normalize_app_path(value) for value in values))
        for path in paths:
            if mode is ListMode.BLACK and self._protected_path(path):
                raise BlockerError(
                    "Системные программы и само приложение нельзя добавить в блокировку"
                )
            try:
                exists = self._is_file(path)
            except OSError as exc:
                raise BlockerError(f"Не удалось проверить программу: {path}") from exc
            if not exists:
                raise BlockerError(f"Программа не найдена: {path}. Измените путь в профиле")
        return paths

    def _interactive_session(self) -> int:
        try:
            value = self._session_id_reader(self._own_pid)
        except (OSError, psutil.Error) as exc:
            raise BlockerError("Не удалось определить пользовательскую сессию Windows") from exc
        if value is None or value <= 0:
            raise BlockerError("Не удалось определить пользовательскую сессию Windows")
        return value

    def _white_protected_pids(self) -> frozenset[int]:
        if not self._protect_ancestors:
            return self._base_protected_pids
        try:
            return self._base_protected_pids.union(p.pid for p in psutil.Process().parents())
        except psutil.Error as exc:
            raise BlockerError("Не удалось определить процессы запуска приложения") from exc

    def apply(self, paths: Sequence[str], *, mode: ListMode = ListMode.BLACK) -> None:
        validated = frozenset(self.validate(paths, mode=mode))
        session_id = self._interactive_session() if ListMode(mode) is ListMode.WHITE else None
        protected = (
            self._white_protected_pids()
            if ListMode(mode) is ListMode.WHITE
            else self._base_protected_pids
        )
        self.paths = validated
        self.mode = ListMode(mode)
        self._session_id = session_id
        self._protected_pids = protected
        self.last_scan = ScanResult()

    def clear(self) -> None:
        self.paths = frozenset()
        self.mode = ListMode.BLACK
        self._session_id = None
        self._protected_pids = self._base_protected_pids
        self.last_scan = ScanResult()

    def poll(self) -> ScanResult:
        if not self.paths:
            self.last_scan = ScanResult()
            return self.last_scan
        terminated, issues = [], []
        try:
            processes = self._processes()
            for process in processes:
                if process.pid in {0, 4, self._own_pid} or (
                    self.mode is ListMode.WHITE and process.pid in self._protected_pids
                ):
                    continue
                try:
                    with process.oneshot():
                        if process.username().casefold() != self._username:
                            continue
                        if self.mode is ListMode.WHITE:
                            # Session 0 — службы; другие интерактивные сессии тоже не трогаем.
                            process_session = self._session_id_reader(process.pid)
                            if (
                                process_session is None
                                or process_session == 0
                                or process_session != self._session_id
                            ):
                                continue
                        raw_path = process.exe()
                        if not PureWindowsPath(raw_path).is_absolute():
                            # Не угадывать диск по текущей папке: запросить точное имя у Windows.
                            raw_path = self._image_path_reader(process.pid)
                        if not PureWindowsPath(raw_path).is_absolute():
                            continue
                        path = ntpath.normcase(ntpath.normpath(raw_path))
                        blocked = (
                            path in self.paths
                            if self.mode is ListMode.BLACK
                            else path not in self.paths
                        )
                        if not blocked or self._protected_path(path):
                            continue
                        if process.name().casefold() in PROTECTED_NAMES:
                            continue
                    try:
                        # terminate в psutil проверяет повторное использование PID.
                        process.terminate()
                        terminated.append(process.pid)
                    except psutil.AccessDenied:
                        issues.append(
                            ProcessIssue(process.pid, path, f"Не удалось закрыть программу: {path}")
                        )
                except (psutil.NoSuchProcess, psutil.ZombieProcess, psutil.AccessDenied, OSError):
                    # Чужой/исчезнувший/недоступный для чтения процесс не завершаем.
                    continue
        except (OSError, psutil.Error) as exc:
            raise BlockerError("Не удалось получить список процессов") from exc
        previous = set(self.last_scan.issues)
        self.last_scan = ScanResult(tuple(terminated), tuple(issues))
        for issue in self.last_scan.issues:
            if issue not in previous:
                logger.warning("%s (PID %s)", issue.message, issue.pid)
        return self.last_scan
