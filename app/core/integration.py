"""Связка подсистем для экранов на стыке (только чтение).

Экраны учета времени показывают привязку профилей концентрации к задачам и время
фокуса (Проекты 05, 06). Читаем модели концентрации здесь, в общем коде, чтобы
подсистемы не импортировали друг друга.
"""

from sqlalchemy import or_, select
from sqlalchemy.orm import sessionmaker

from app.core.db import utc_now
from app.core.models import Task
from app.focus.domain.models import FocusProfile, FocusSession


class FocusInfoFromDb:
    def __init__(self, session_factory: sessionmaker) -> None:
        self._session_factory = session_factory

    def profile_names(self, project_id: int) -> dict[int | None, str]:
        task_ids = select(Task.id).where(Task.project_id == project_id)
        with self._session_factory() as session:
            profiles = session.scalars(
                select(FocusProfile)
                .where(
                    or_(FocusProfile.project_id == project_id, FocusProfile.task_id.in_(task_ids))
                )
                .order_by(FocusProfile.id)
            )
            result: dict[int | None, str] = {}
            for profile in profiles:
                key = profile.task_id  # None — профиль привязан ко всему проекту
                result.setdefault(key, profile.name)
            return result

    def focus_seconds(self, project_id: int) -> float:
        task_ids = select(Task.id).where(Task.project_id == project_id)
        now = utc_now()
        with self._session_factory() as session:
            rows = session.execute(
                select(FocusSession.started_at, FocusSession.ended_at).where(
                    FocusSession.task_id.in_(task_ids)
                )
            ).all()
        return sum(max(((end or now) - start).total_seconds(), 0) for start, end in rows)
