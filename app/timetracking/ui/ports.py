"""Данные других подсистем, которые показывают экраны учета времени.

Учет времени не импортирует подсистему концентрации (соглашение о взаимодействии):
экраны получают объект с этим протоколом, а реализацию подставляет общий код
(app.core.integration). Без нее экраны работают и показывают «—».
"""

from typing import Protocol


class FocusInfo(Protocol):
    def profile_names(self, project_id: int) -> dict[int | None, str]:
        """Профили фокуса проекта: ключ — id задачи, None — профиль на весь проект."""
        ...

    def focus_seconds(self, project_id: int) -> float:
        """Время фокус-сессий по задачам проекта. Показывается отдельно
        и не прибавляется к учтенному времени."""
        ...


class NoFocusInfo:
    def profile_names(self, project_id: int) -> dict[int | None, str]:
        return {}

    def focus_seconds(self, project_id: int) -> float:
        return 0.0
