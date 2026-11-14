"""Боковое меню главного окна (рамка Sidebar в макетах): логотип, плашка текущего
таймера, разделы и «Настройки» внизу. Ширина 240 px, отступы 16 px."""

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.core.ui.icons import pixmap
from app.core.ui.widgets import NavItem, text

SIDEBAR_WIDTH = 240


@dataclass(frozen=True)
class NavSection:
    key: str
    title: str
    icon: str
    bottom: bool = False  # закреплен внизу меню («Настройки»)


class Sidebar(QWidget):
    section_selected = Signal(str)

    def __init__(
        self, sections: list[NavSection], timer_card: QWidget | None = None, parent=None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(SIDEBAR_WIDTH)
        # фон из QSS рисуется у обычного QWidget только с этим атрибутом
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(2)
        root.addLayout(self._brand())
        if timer_card is not None:
            root.addWidget(timer_card)
        root.addSpacing(12)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.items: dict[str, NavItem] = {}
        bottom: list[NavItem] = []
        for section in sections:
            item = NavItem(section.key, section.title, section.icon)
            item.clicked.connect(lambda _=False, key=section.key: self.select(key))
            self._group.addButton(item)
            self.items[section.key] = item
            if section.bottom:
                bottom.append(item)
            else:
                root.addWidget(item)
        root.addStretch(1)
        for item in bottom:
            root.addWidget(item)

    def select(self, key: str) -> None:
        self.items[key].setChecked(True)
        self.section_selected.emit(key)

    def current(self) -> str | None:
        checked = self._group.checkedButton()
        return checked.key if isinstance(checked, NavItem) else None

    @staticmethod
    def _brand() -> QHBoxLayout:
        layout = QHBoxLayout()
        layout.setContentsMargins(8, 0, 0, 16)
        layout.setSpacing(8)
        logo = QLabel()
        logo.setFixedSize(24, 24)
        # логотип фирменного цвета одинаков в обеих темах, currentColor в нем нет
        logo.setPixmap(pixmap("logo", "", 24, 3.0))
        layout.addWidget(logo)
        layout.addWidget(text("TimeTracker", "heading"))
        layout.addStretch(1)
        return layout
