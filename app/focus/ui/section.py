"""Раздел «Фокус»: список профилей, отдельный редактор и места для следующих шагов."""

from PySide6.QtWidgets import QStackedWidget, QTabWidget

from app.core.ui.controls import Button
from app.core.ui.dialog import MessageDialog
from app.core.ui.theme import theme
from app.core.ui.widgets import EmptyState, Page
from app.focus.domain.errors import FocusError
from app.focus.domain.models import ListMode, Mode, RuleKind, UnlockPolicy
from app.focus.domain.profiles import ProfileService
from app.focus.ui.editor import ProfileEditor
from app.focus.ui.profiles import ProfilesList


class FocusSection(QStackedWidget):
    def __init__(self, profiles: ProfileService, parent=None) -> None:
        super().__init__(parent)
        self._profiles = profiles
        self.overview = Page("Фокус")
        self.new_button = Button("Новый профиль", "primary", "plus")
        self.new_button.clicked.connect(self.create_profile)
        self.overview.top_bar.addWidget(self.new_button)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("FocusTabs")
        self.tabs.setDocumentMode(True)
        theme().changed.connect(self._refresh_tabs)
        self._refresh_tabs()
        self.list_page = ProfilesList(profiles)
        self.list_page.edit_requested.connect(self.edit_profile)
        self.tabs.addTab(self.list_page, "Профили")
        self.tabs.addTab(
            EmptyState("Нет активной сессии", "Сессия концентрации сейчас не запущена"),
            "Активная сессия",
        )
        self.tabs.addTab(
            EmptyState("Пока нет сессий", "После завершения сессий здесь появится история"),
            "История",
        )
        self.tabs.currentChanged.connect(lambda index: self.new_button.setVisible(index == 0))
        self.overview.body.addWidget(self.tabs)
        self.addWidget(self.overview)
        self.editor = ProfileEditor(profiles)
        self.editor.saved.connect(self._saved)
        self.editor.cancelled.connect(self.show_list)
        self.addWidget(self.editor)

    def _refresh_tabs(self) -> None:
        colors = theme()
        self.tabs.setStyleSheet(
            "QTabWidget#FocusTabs::pane { border: none; margin-top: 12px; }"
            f"QTabWidget#FocusTabs QTabBar {{ background: {colors.color('bg/muted')}; "
            "border-radius: 8px; }"
            f"QTabWidget#FocusTabs QTabBar::tab {{ background: {colors.color('bg/muted')}; "
            f"color: {colors.color('text/secondary')}; border: none; border-radius: 6px; "
            "padding: 6px 12px; margin: 2px; font-size: 12px; }"
            f"QTabWidget#FocusTabs QTabBar::tab:selected {{ background: {colors.color('bg/app')}; "
            f"color: {colors.color('text/primary')}; }}"
        )

    def create_profile(self) -> None:
        self.editor.open_profile()
        self.setCurrentWidget(self.editor)
        self.editor.name.line.setFocus()

    def edit_profile(self, profile_id: int) -> None:
        try:
            profile = self._profiles.get(profile_id)
            if (
                profile.mode is not Mode.SOFT
                or profile.site_mode is not ListMode.BLACK
                or profile.app_mode is not ListMode.BLACK
                or profile.unlock_policy is not UnlockPolicy.NONE
                or any(rule.kind is not RuleKind.LIST for rule in profile.rules)
            ):
                raise FocusError("Настройки этого профиля недоступны в первой версии редактора")
        except FocusError as exc:
            MessageDialog(self.window(), "Не удалось открыть профиль", str(exc)).exec()
            return
        self.editor.open_profile(profile)
        self.setCurrentWidget(self.editor)

    def _saved(self, _profile_id: int) -> None:
        self.show_list()

    def show_list(self) -> None:
        # Продуктовое предположение: «Отмена» отбрасывает несохранённый черновик.
        self.list_page.refresh()
        self.tabs.setCurrentIndex(0)
        self.setCurrentWidget(self.overview)
