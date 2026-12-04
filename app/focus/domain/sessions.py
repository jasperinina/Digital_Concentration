"""Независимый от рабочего таймера жизненный цикл мягкой сессии.

Блокировщик передаётся явно. Реальные изменения ОС здесь не выполняются.
Время — UTC; защита от изменения системных часов отложена вместе со строгим режимом.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import ceil

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.core.db import utc_now
from app.focus.blocker.base import Blocker, Limits
from app.focus.domain.errors import BlockerError, NotFoundError, SessionStateError, ValidationError
from app.focus.domain.models import (
    EndReason,
    FocusProfile,
    FocusSession,
    ListMode,
    Mode,
    ResourceType,
    RuleKind,
    SessionStatus,
    UnlockPolicy,
)
from app.focus.domain.profiles import ProfileDraft, _clean


@dataclass(frozen=True)
class SessionPlan:
    """Неизменяемые данные предпросмотра; запуск использует именно показанные правила."""

    profile_id: int
    profile_name: str
    duration_min: int
    limits: Limits


@dataclass(frozen=True)
class SessionInfo:
    id: int
    profile_name: str
    started_at: datetime
    planned_end_at: datetime
    ended_at: datetime | None
    end_reason: EndReason | None
    limits: Limits
    simulated: bool = False

    @property
    def planned_seconds(self) -> int:
        return int((self.planned_end_at - self.started_at).total_seconds())

    @property
    def actual_seconds(self) -> int | None:
        if self.ended_at is None:
            return None
        return max(0, int((self.ended_at - self.started_at).total_seconds()))


def _info(row: FocusSession) -> SessionInfo:
    snapshot = row.profile_snapshot
    try:
        app_mode = ListMode(snapshot.get("app_mode", ListMode.BLACK.value))
    except (ValueError, TypeError) as exc:
        raise SessionStateError("В снимке сессии повреждён режим списка программ") from exc
    return SessionInfo(
        row.id,
        row.profile_name,
        row.started_at,
        row.planned_end_at,
        row.ended_at,
        row.end_reason,
        Limits(tuple(snapshot.get("sites", ())), tuple(snapshot.get("apps", ())), app_mode),
        simulated=snapshot.get("simulated") is True,
    )


def _active(session: Session) -> FocusSession | None:
    rows = list(
        session.scalars(select(FocusSession).where(FocusSession.status == SessionStatus.ACTIVE))
    )
    if len(rows) > 1:
        raise SessionStateError("Найдено несколько активных сессий. Требуется проверка данных")
    return rows[0] if rows else None


def _soft(row: FocusSession) -> None:
    if row.mode is not Mode.SOFT:
        raise SessionStateError(
            "Строгая сессия не поддерживается этой версией. Ограничения сохранены"
        )


class SessionService:
    def __init__(
        self,
        session_factory: sessionmaker,
        blocker: Blocker,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        self._session_factory = session_factory
        self._blocker = blocker
        self._now = now

    @property
    def simulated(self) -> bool:
        return self._blocker.simulated

    @property
    def blocking_warnings(self) -> tuple[str, ...]:
        return self._blocker.warnings

    def now(self) -> datetime:
        value = self._now()
        if value.tzinfo is None:
            raise ValueError("Ожидается дата и время с часовым поясом")
        return value.astimezone(UTC)

    def preview(self, profile_id: int) -> SessionPlan:
        with self._session_factory() as session:
            profile = session.get(
                FocusProfile, profile_id, options=[selectinload(FocusProfile.rules)]
            )
            if profile is None:
                raise NotFoundError("Профиль не найден")
            if (
                profile.mode is not Mode.SOFT
                or profile.site_mode is not ListMode.BLACK
                or profile.unlock_policy is not UnlockPolicy.NONE
                or any(rule.kind is not RuleKind.LIST for rule in profile.rules)
            ):
                raise ValidationError(
                    "Для запуска выберите мягкий профиль с чёрным списком сайтов без исключений"
                )
            draft = _clean(
                ProfileDraft(
                    profile.name,
                    profile.duration_min,
                    tuple(r.value for r in profile.rules if r.resource_type is ResourceType.SITE),
                    tuple(r.value for r in profile.rules if r.resource_type is ResourceType.APP),
                    profile.app_mode,
                )
            )
            # Продуктовое предположение: пустой профиль сохраняется, но запускать его нельзя.
            if draft.app_mode is ListMode.WHITE and not draft.apps:
                raise ValidationError("Добавьте хотя бы одну разрешённую программу", field="apps")
            if not draft.sites and not draft.apps:
                raise ValidationError(
                    "Добавьте в профиль хотя бы один сайт или программу", field="rules"
                )
            return SessionPlan(
                profile.id,
                draft.name,
                draft.duration_min,
                Limits(draft.sites, draft.apps, draft.app_mode),
            )

    def start(self, plan: SessionPlan) -> SessionInfo:
        draft = _clean(
            ProfileDraft(
                plan.profile_name,
                plan.duration_min,
                plan.limits.sites,
                plan.limits.apps,
                plan.limits.app_mode,
            )
        )
        if draft.app_mode is ListMode.WHITE and not draft.apps:
            raise ValidationError("Добавьте хотя бы одну разрешённую программу", field="apps")
        if not draft.sites and not draft.apps:
            raise ValidationError(
                "Добавьте в профиль хотя бы один сайт или программу", field="rules"
            )
        plan = SessionPlan(
            plan.profile_id,
            draft.name,
            draft.duration_min,
            Limits(draft.sites, draft.apps, draft.app_mode),
        )
        applied = False
        try:
            with self._session_factory.begin() as session:
                # SQLite: сериализуем проверку и создание между экземплярами сервиса.
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
                if _active(session) is not None:
                    raise SessionStateError("Сначала завершите текущую сессию концентрации")
                if session.get(FocusProfile, plan.profile_id) is None:
                    raise NotFoundError("Профиль удалён. Выберите другой профиль")
                now = self.now()
                row = FocusSession(
                    profile_id=plan.profile_id,
                    profile_name=plan.profile_name,
                    profile_snapshot={
                        "version": 2,
                        "name": plan.profile_name,
                        "duration_min": plan.duration_min,
                        "mode": Mode.SOFT.value,
                        "site_mode": ListMode.BLACK.value,
                        "app_mode": draft.app_mode.value,
                        "unlock_policy": UnlockPolicy.NONE.value,
                        "sites": list(plan.limits.sites),
                        "apps": list(plan.limits.apps),
                        "simulated": self.simulated,
                    },
                    mode=Mode.SOFT,
                    status=SessionStatus.ACTIVE,
                    started_at=now,
                    planned_end_at=now + timedelta(minutes=plan.duration_min),
                )
                session.add(row)
                session.flush()
                # apply может применить только часть правил перед ошибкой: очистка всё равно нужна.
                applied = True
                try:
                    self._blocker.apply(plan.limits)
                except Exception:
                    # Компенсация до отката: другой запуск ещё не может занять эту БД.
                    applied = False
                    try:
                        self._blocker.clear()
                    except BlockerError as exc:
                        raise BlockerError(
                            "Сессия не запущена, но снять ограничения не удалось. Повторите очистку"
                        ) from exc
                    raise
                result = _info(row)
            return result
        except Exception:
            if applied:
                try:
                    # После ошибки commit прежняя транзакция уже отпущена.
                    # Не снять правила новой сессии, успевшей стартовать в другом процессе.
                    with self._session_factory.begin() as cleanup:
                        cleanup.connection().exec_driver_sql("BEGIN IMMEDIATE")
                        if _active(cleanup) is None:
                            self._blocker.clear()
                except BlockerError as exc:
                    raise BlockerError(
                        "Сессия не запущена, но снять ограничения не удалось. Повторите очистку"
                    ) from exc
            raise

    def active(self) -> SessionInfo | None:
        with self._session_factory() as session:
            row = _active(session)
            if row is None:
                return None
            _soft(row)
            return _info(row)

    def get(self, session_id: int) -> SessionInfo:
        with self._session_factory() as session:
            row = session.get(FocusSession, session_id)
            if row is None:
                raise NotFoundError("Сессия не найдена")
            return _info(row)

    def history(self) -> list[SessionInfo]:
        """Завершённые сессии от новых к старым, без обращения к блокировщику.

        Продуктовое предположение: текущая сессия доступна только на вкладке
        «Активная сессия». Название и правила истории берутся из снимка запуска.
        """
        with self._session_factory() as session:
            rows = session.scalars(
                select(FocusSession)
                .where(FocusSession.status == SessionStatus.FINISHED)
                .order_by(FocusSession.started_at.desc(), FocusSession.id.desc())
            )
            return [_info(row) for row in rows]

    def remaining_seconds(self, info: SessionInfo) -> int:
        if info.ended_at is not None:
            return 0
        return max(
            0, min(info.planned_seconds, ceil((info.planned_end_at - self.now()).total_seconds()))
        )

    def _finish(self, row: FocusSession, reason: EndReason) -> SessionInfo:
        _soft(row)
        # Сначала снять ограничения. При ошибке запись остаётся активной для повторной попытки.
        self._blocker.clear()
        now = max(self.now(), row.started_at)
        row.ended_at = now
        row.end_reason = reason
        row.status = SessionStatus.FINISHED
        return _info(row)

    def stop(self, session_id: int) -> SessionInfo:
        """Вызывается UI только после подтверждения; не затрагивает другую сессию."""
        with self._session_factory.begin() as session:
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            row = session.get(FocusSession, session_id)
            if row is None:
                raise NotFoundError("Сессия не найдена")
            _soft(row)
            if row.status is SessionStatus.FINISHED:
                return _info(row)
            active = _active(session)
            if active is None or active.id != session_id:
                raise SessionStateError("Эта сессия уже не активна")
            reason = (
                EndReason.COMPLETED if self.now() >= row.planned_end_at else EndReason.EARLY_SOFT
            )
            return self._finish(row, reason)

    def tick(self) -> SessionInfo | None:
        """Проверить срок. Возвращает завершённую сессию только один раз."""
        with self._session_factory.begin() as session:
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            row = _active(session)
            if row is None:
                return None
            _soft(row)
            if self.now() < row.planned_end_at:
                self._blocker.poll()
                return None
            return self._finish(row, EndReason.COMPLETED)

    def recover(self) -> SessionInfo | None:
        """Явно вызвать один раз при старте приложения, до запуска новых сессий.

        Мягкая сессия после сбоя закрывается с причиной recovered, не продолжается.
        Строгая сессия этим методом не изменяется. Вызывает точка входа приложения.
        """
        with self._session_factory.begin() as session:
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            row = _active(session)
            if row is not None:
                return self._finish(row, EndReason.RECOVERED)
            self._blocker.clear()
            return None
