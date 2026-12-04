"""Контракт блокировки. Снятие должно быть повторяемым и удалять только свои правила."""

from dataclasses import dataclass
from typing import Protocol

from app.focus.domain.models import ListMode


@dataclass(frozen=True)
class Limits:
    sites: tuple[str, ...] = ()
    apps: tuple[str, ...] = ()
    app_mode: ListMode = ListMode.BLACK


class Blocker(Protocol):
    simulated: bool

    @property
    def warnings(self) -> tuple[str, ...]: ...

    def apply(self, limits: Limits) -> None:
        """Заменить свои ограничения переданными; при ошибке поднять BlockerError."""
        ...

    def clear(self) -> None:
        """Снять свои ограничения, в том числе оставшиеся после сбоя.

        Должно работать при повторном вызове и без предшествующего apply.
        При ошибке поднять BlockerError; не сообщать об успешном снятии.
        """
        ...

    def poll(self) -> None:
        """Повторить контроль программ; отдельные отказы доступны в warnings."""
        ...


class MemoryBlocker:
    """Явно выбираемый симулятор: хранит правила в памяти, не влияет на систему."""

    simulated = True
    warnings: tuple[str, ...] = ()

    def __init__(self) -> None:
        self.limits: Limits | None = None

    def apply(self, limits: Limits) -> None:
        self.limits = limits

    def clear(self) -> None:
        self.limits = None

    def poll(self) -> None:
        pass
