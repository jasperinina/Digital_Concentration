"""Создание и редактирование профилей мягкого режима первой практики."""

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.focus.domain.errors import NotFoundError, ValidationError
from app.focus.domain.models import (
    FocusProfile,
    FocusRule,
    ListMode,
    Mode,
    ResourceType,
    RuleKind,
    UnlockPolicy,
)
from app.focus.domain.rules import normalize_app_path, normalize_domain

NAME_MAX_LENGTH = 100
MIN_DURATION_MIN = 5
MAX_DURATION_MIN = 480


@dataclass(frozen=True)
class ProfileDraft:
    """Данные редактора. Строгий режим, исключения и привязки пока не редактируются."""

    name: str
    duration_min: int
    sites: tuple[str, ...] = ()
    apps: tuple[str, ...] = ()
    app_mode: ListMode = ListMode.BLACK


def _clean(draft: ProfileDraft) -> ProfileDraft:
    try:
        app_mode = ListMode(draft.app_mode)
    except (ValueError, TypeError) as exc:
        raise ValidationError("Выберите режим списка программ", field="app_mode") from exc
    name = draft.name.strip()
    if not name:
        raise ValidationError("Укажите название профиля", field="name")
    if len(name) > NAME_MAX_LENGTH:
        raise ValidationError("Название должно быть не длиннее 100 символов", field="name")
    if type(draft.duration_min) is not int or not (
        MIN_DURATION_MIN <= draft.duration_min <= MAX_DURATION_MIN
    ):
        raise ValidationError("Длительность должна быть от 5 до 480 минут", field="duration_min")

    # Продуктовое предположение: одинаковые правила объединяются с сохранением порядка.
    def unique(values: tuple[str, ...], normalize: Callable[[str], str]) -> tuple[str, ...]:
        return tuple(dict.fromkeys(normalize(value) for value in values))

    return ProfileDraft(
        name,
        draft.duration_min,
        unique(draft.sites, normalize_domain),
        unique(draft.apps, normalize_app_path),
        app_mode,
    )


def _check_name(session: Session, name: str, profile_id: int | None = None) -> None:
    # Продуктовое предположение: регистр букв не различает названия, в том числе кириллицу.
    for existing_id, existing_name in session.execute(select(FocusProfile.id, FocusProfile.name)):
        if existing_id != profile_id and existing_name.casefold() == name.casefold():
            raise ValidationError("Профиль с таким названием уже существует", field="name")


def _rules(draft: ProfileDraft) -> list[FocusRule]:
    return [
        FocusRule(resource_type=resource_type, kind=RuleKind.LIST, value=value)
        for resource_type, values in (
            (ResourceType.SITE, draft.sites),
            (ResourceType.APP, draft.apps),
        )
        for value in values
    ]


def _get(session: Session, profile_id: int) -> FocusProfile:
    profile = session.get(FocusProfile, profile_id, options=[selectinload(FocusProfile.rules)])
    if profile is None:
        raise NotFoundError("Профиль не найден")
    return profile


class ProfileService:
    """Операция — одна транзакция. Результат доступен после её закрытия вместе с rules."""

    def __init__(self, session_factory: sessionmaker) -> None:
        self._session_factory = session_factory

    def create(self, draft: ProfileDraft) -> FocusProfile:
        draft = _clean(draft)
        try:
            with self._session_factory.begin() as session:
                _check_name(session, draft.name)
                profile = FocusProfile(
                    name=draft.name,
                    duration_min=draft.duration_min,
                    mode=Mode.SOFT,
                    site_mode=ListMode.BLACK,
                    app_mode=draft.app_mode,
                    unlock_policy=UnlockPolicy.NONE,
                    rules=_rules(draft),
                )
                session.add(profile)
                session.flush()
                return profile
        except IntegrityError as exc:
            self._raise_name_conflict(exc)
            raise

    def update(self, profile_id: int, draft: ProfileDraft) -> FocusProfile:
        draft = _clean(draft)
        try:
            with self._session_factory.begin() as session:
                profile = _get(session, profile_id)
                if (
                    profile.mode is not Mode.SOFT
                    or profile.site_mode is not ListMode.BLACK
                    or profile.unlock_policy is not UnlockPolicy.NONE
                    or any(rule.kind is not RuleKind.LIST for rule in profile.rules)
                ):
                    # Упрощённый редактор не должен незаметно стирать будущие настройки.
                    raise ValidationError(
                        "Этот профиль использует настройки, недоступные в первой версии",
                        field="profile",
                    )
                _check_name(session, draft.name, profile_id)
                profile.name = draft.name
                profile.duration_min = draft.duration_min
                profile.app_mode = draft.app_mode
                profile.rules = _rules(draft)
                session.flush()
                return profile
        except IntegrityError as exc:
            self._raise_name_conflict(exc)
            raise

    def get(self, profile_id: int) -> FocusProfile:
        with self._session_factory() as session:
            return _get(session, profile_id)

    def list(self) -> list[FocusProfile]:
        with self._session_factory() as session:
            query = (
                select(FocusProfile)
                .options(selectinload(FocusProfile.rules))
                .order_by(FocusProfile.id)
            )
            return list(session.scalars(query))

    @staticmethod
    def _raise_name_conflict(exc: IntegrityError) -> None:
        if "UNIQUE constraint failed: focus_profile.name" in str(exc.orig):
            raise ValidationError("Профиль с таким названием уже существует", field="name") from exc
