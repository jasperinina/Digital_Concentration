"""Сборка реального фокуса и однократное восстановление перед открытием окна."""

import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QLockFile
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.core.db import APP_DIR_NAME, utc_now
from app.focus.blocker.base import Blocker
from app.focus.blocker.windows import WindowsBlocker
from app.focus.domain.errors import FocusError
from app.focus.domain.sessions import SessionInfo, SessionService


@dataclass(frozen=True)
class FocusStartup:
    sessions: SessionService | None = None
    error: str = ""
    recovered: SessionInfo | None = None


def acquire_app_lock(path: Path | None = None) -> QLockFile:
    """Один экземпляр на пользователя: hosts общий даже при разных файлах БД.

    Живой экземпляр нельзя принять за сбой и снять его ограничения через recover.
    Возвращённый объект нужно хранить до выхода из приложения.
    """
    path = path or Path(os.environ.get("LOCALAPPDATA") or Path.home()) / APP_DIR_NAME / "app.lock"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise FocusError("Не удалось открыть папку данных приложения") from exc
    lock = QLockFile(str(path))
    # Долгая сессия не делает блокировку устаревшей; завершившийся PID обнаруживает Qt.
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        if lock.error() == QLockFile.LockError.LockFailedError:
            raise FocusError("TimeTracker уже запущен. Откройте его окно или значок в трее")
        raise FocusError("Не удалось проверить, что другой экземпляр TimeTracker не запущен")
    return lock


def prepare_focus(
    session_factory: sessionmaker,
    *,
    blocker: Blocker | None = None,
    now: Callable[[], datetime] = utc_now,
) -> FocusStartup:
    try:
        backend = blocker if blocker is not None else WindowsBlocker()
    except FocusError as exc:
        # На неподдерживаемой ОС не подменять настоящие ограничения симуляцией.
        return FocusStartup(error=str(exc))
    sessions = SessionService(session_factory, backend, now)
    try:
        recovered = sessions.recover()
    except FocusError as exc:
        return FocusStartup(sessions, f"Не удалось снять ограничения после перезапуска. {exc}")
    except SQLAlchemyError:
        return FocusStartup(sessions, "Не удалось восстановить сессию: база данных недоступна")
    return FocusStartup(sessions, recovered=recovered)
