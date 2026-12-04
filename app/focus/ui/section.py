"""Раздел «Фокус»: профили, мягкая сессия и простая история."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QStackedWidget, QTabWidget

from app.core.ui.controls import Button
from app.core.ui.dialog import MessageDialog
from app.core.ui.theme import theme
from app.core.ui.widgets import Page, text
from app.focus.domain.errors import FocusError
from app.focus.domain.models import ListMode, Mode, RuleKind, UnlockPolicy
from app.focus.domain.profiles import ProfileService
from app.focus.domain.sessions import SessionInfo, SessionService
from app.focus.ui.editor import ProfileEditor
from app.focus.ui.history import SessionHistory
from app.focus.ui.profiles import ProfilesList
from app.focus.ui.session_controller import SessionController
from app.focus.ui.sessions import (
    ActiveSessionView,
    SessionResultDialog,
    StartSessionDialog,
    StopSessionDialog,
)


class FocusSection(QStackedWidget):
    def __init__(
        self,
        profiles: ProfileService,
        parent=None,
        *,
        sessions: SessionService | None = None,
        recovery_error: str = "",
        recovered: SessionInfo | None = None,
    ) -> None:
        super().__init__(parent)
        self._profiles = profiles
        self.open_dialog = lambda dialog: dialog.exec()
        self._unavailable_error = recovery_error if sessions is None else ""
        self.session_controller = (
            SessionController(sessions, self, recovery_error=recovery_error) if sessions else None
        )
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
        self.list_page.start_requested.connect(self.start_profile)
        self.tabs.addTab(self.list_page, "Профили")
        self.active_view = ActiveSessionView(sessions.simulated if sessions else False)
        self.active_view.stop_requested.connect(self.stop_session)
        if self.session_controller:
            self.active_view.retry_requested.connect(self.session_controller.retry)
        self.tabs.addTab(self.active_view, "Активная сессия")
        self.history_view = SessionHistory(sessions)
        self.tabs.addTab(self.history_view, "История")
        self.tabs.currentChanged.connect(self._tab_changed)
        self.session_error = text("", "error")
        self.session_error.setWordWrap(True)
        self.session_error.hide()
        self.overview.body.addWidget(self.session_error)
        self.recovery_retry = Button("Повторить снятие ограничений")
        if self.session_controller:
            self.recovery_retry.clicked.connect(self.session_controller.retry)
        self.recovery_retry.hide()
        self.overview.body.addWidget(self.recovery_retry, 0, Qt.AlignmentFlag.AlignLeft)
        self.recovery_notice = text("", "body-secondary")
        self.recovery_notice.setWordWrap(True)
        self.recovery_notice.hide()
        self.overview.body.addWidget(self.recovery_notice)
        self.overview.body.addWidget(self.tabs)
        self.addWidget(self.overview)
        self.editor = ProfileEditor(profiles)
        self.editor.saved.connect(self._saved)
        self.editor.cancelled.connect(self.show_list)
        self.addWidget(self.editor)
        if self.session_controller:
            self.session_controller.changed.connect(self._sync_session)
            self.session_controller.finished.connect(self._session_finished)
            self.session_controller.recovered.connect(self._recovered)
        if recovered is not None:
            self._recovered(recovered)
        self._sync_session()

    def _sync_session(self) -> None:
        controller = self.session_controller
        info = controller.active if controller else None
        error = controller.error if controller else self._unavailable_error
        self.active_view.refresh(info, controller.remaining if controller else 0, error)
        message = error or (controller.warning if controller else "")
        self.session_error.setText(message)
        self.session_error.setVisible(bool(message))
        pending = bool(controller and controller.recovery_pending)
        self.recovery_retry.setVisible(pending)
        self.list_page.set_launch_available(bool(controller and info is None and not pending))

    def start_profile(self, profile_id: int) -> None:
        controller = self.session_controller
        if controller is None or controller.recovery_pending:
            return
        try:
            plan = controller.service.preview(profile_id)
        except FocusError as exc:
            self.session_error.setText(str(exc))
            self.session_error.show()
            return
        dialog = StartSessionDialog(
            self.window(), plan, controller.service.now(), controller.service.simulated
        )
        if self.open_dialog(dialog) == QDialog.DialogCode.Accepted and controller.start(plan):
            self.recovery_notice.hide()
            self.setCurrentWidget(self.overview)
            self.tabs.setCurrentIndex(1)

    def stop_session(self, session_id: int) -> None:
        controller = self.session_controller
        if controller is None or controller.active is None or controller.active.id != session_id:
            return
        dialog = StopSessionDialog(self.window(), controller.active)
        if self.open_dialog(dialog) == QDialog.DialogCode.Accepted:
            controller.stop(session_id)

    def _session_finished(self, info: SessionInfo) -> None:
        self.history_view.refresh()
        self.open_dialog(
            SessionResultDialog(
                self.window(),
                info,
                self.session_controller.service.simulated,
            )
        )

    def _recovered(self, info: SessionInfo | None) -> None:
        self.history_view.refresh()
        if info is not None:
            message = (
                f"Предыдущая сессия «{info.profile_name}» завершена после перезапуска. "
                "Ограничения сняты, запись сохранена в истории."
            )
        else:
            message = "Проверка завершена. Оставшиеся ограничения сняты."
        self.recovery_notice.setText(message)
        self.recovery_notice.show()

    def prepare_close(self) -> bool:
        """Мягкая сессия требует подтверждённого снятия ограничений перед выходом."""
        controller = self.session_controller
        if controller and controller.active:
            self.stop_session(controller.active.id)
            if controller.active is not None:
                return False
        if controller:
            controller.timer.stop()
        # При ошибке startup-recover можно выйти, чтобы перезапустить с повышенными правами.
        return True

    def _tab_changed(self, index: int) -> None:
        self.new_button.setVisible(index == 0)
        if self.tabs.widget(index) is self.history_view:
            self.history_view.refresh()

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
        self._sync_session()
        self.tabs.setCurrentIndex(0)
        self.setCurrentWidget(self.overview)
