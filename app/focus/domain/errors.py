"""Ошибки концентрации с текстом для интерфейса."""


class FocusError(Exception):
    """Базовая ошибка подсистемы концентрации."""


class NotFoundError(FocusError):
    """Запрошенный объект не найден."""


class SessionStateError(FocusError):
    """Действие недоступно в текущем состоянии сессии."""


class BlockerError(FocusError):
    """Не удалось применить или снять ограничения."""


class ValidationError(FocusError):
    """field указывает поле формы, которое нужно исправить."""

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.field = field
