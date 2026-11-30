"""Ошибки концентрации с текстом для интерфейса."""


class FocusError(Exception):
    """Базовая ошибка подсистемы концентрации."""


class NotFoundError(FocusError):
    """Запрошенный объект не найден."""


class ValidationError(FocusError):
    """field указывает поле формы, которое нужно исправить."""

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.field = field
