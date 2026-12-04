"""П6 · 02: редактор мягкого профиля, чёрные сайты и чёрные/белые программы.

Основа: «02 Профиль · мягкий режим», ФТ-1.1, 1.5, 1.8.
Белые сайты, исключения, привязки, строгий режим и задержка отмены отложены.
"""

from pathlib import PureWindowsPath

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.core.ui.controls import Button, Card, Note
from app.core.ui.forms import SegmentedControl, TextField
from app.core.ui.widgets import IconButton, Page, StatusPill, text
from app.focus.domain.errors import FocusError, ValidationError
from app.focus.domain.models import FocusProfile, ListMode, ResourceType
from app.focus.domain.profiles import ProfileDraft, ProfileService
from app.focus.domain.rules import normalize_app_path, normalize_domain


class ProfileEditor(Page):
    saved = Signal(int)
    cancelled = Signal()

    def __init__(self, profiles: ProfileService, parent=None) -> None:
        super().__init__("Новый профиль", "Фокус · Профили", parent)
        self._profiles = profiles
        self.profile_id: int | None = None
        self.sites: list[str] = []
        self.apps: list[str] = []
        self.title_label.setWordWrap(True)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.cancel_button = Button("Отмена")
        self.cancel_button.clicked.connect(self.cancelled.emit)
        self.save_button = Button("Сохранить", "primary", "check")
        self.save_button.clicked.connect(self.save)
        self.top_bar.addWidget(self.cancel_button, 0, Qt.AlignmentFlag.AlignTop)
        self.top_bar.addWidget(self.save_button, 0, Qt.AlignmentFlag.AlignTop)

        self.error = text("", "error")
        self.error.setWordWrap(True)
        self.error.hide()
        self.body.addWidget(self.error)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        columns = QHBoxLayout(host)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(20)
        scroll.setWidget(host)
        self.body.addWidget(scroll, 1)

        rules = Card()
        columns.addWidget(rules, 1, Qt.AlignmentFlag.AlignTop)
        sites_header = QHBoxLayout()
        sites_header.addWidget(text("Сайты", "heading"), 1)
        sites_header.addWidget(StatusPill("Чёрный список"))
        rules.body.addLayout(sites_header)
        caption = text("Укажите домены сайтов, которые нужно ограничить.", "body-secondary")
        caption.setWordWrap(True)
        rules.body.addWidget(caption)
        self.sites_rows = QVBoxLayout()
        self.sites_rows.setSpacing(4)
        rules.body.addLayout(self.sites_rows)
        self.site_input = TextField("", "Например, youtube.com")
        self.site_input.line.setAccessibleName("Добавить сайт")
        self.site_input.line.returnPressed.connect(self.add_site)
        rules.body.addWidget(self.site_input)
        self.add_site_button = Button("Добавить сайт", "ghost", "plus")
        self.add_site_button.clicked.connect(self.add_site)
        rules.body.addWidget(self.add_site_button, 0, Qt.AlignmentFlag.AlignLeft)

        apps_header = QHBoxLayout()
        apps_header.addWidget(text("Программы", "heading"), 1)
        rules.body.addLayout(apps_header)
        self.app_mode = SegmentedControl(
            [(ListMode.BLACK.value, "Чёрный список"), (ListMode.WHITE.value, "Белый список")],
            compact=True,
        )
        self.app_mode.setAccessibleName("Режим списка программ")
        self.app_mode.changed.connect(self._refresh_app_mode)
        rules.body.addWidget(self.app_mode)
        self.apps_caption = text("", "body-secondary")
        self.apps_caption.setWordWrap(True)
        rules.body.addWidget(self.apps_caption)
        self.apps_rows = QVBoxLayout()
        self.apps_rows.setSpacing(4)
        rules.body.addLayout(self.apps_rows)
        self.apps_error = text("", "error")
        self.apps_error.setWordWrap(True)
        self.apps_error.hide()
        rules.body.addWidget(self.apps_error)
        self.add_app_button = Button("Добавить программу", "ghost", "plus")
        self.add_app_button.clicked.connect(self.choose_app)
        rules.body.addWidget(self.add_app_button, 0, Qt.AlignmentFlag.AlignLeft)
        rules.body.addWidget(
            Note(
                "Сохранение профиля не включает блокировку. "
                "Ограничения начнут действовать после запуска сессии."
            )
        )

        basic = Card()
        basic.setFixedWidth(280)
        columns.addWidget(basic, 0, Qt.AlignmentFlag.AlignTop)
        basic.body.addWidget(text("Основное", "heading"))
        self.name = TextField("Название", "Например, работа с макетами")
        self.name.line.setAccessibleName("Название профиля")
        self.name.line.setMaxLength(100)
        self.duration = TextField("Длительность, мин", "25", "От 5 до 480 минут", "25")
        self.duration.line.setAccessibleName("Длительность в минутах")
        basic.body.addWidget(self.name)
        basic.body.addWidget(self.duration)
        basic.body.addWidget(text("Режим", "label"))
        basic.body.addWidget(StatusPill("Мягкий режим", "brand"), 0, Qt.AlignmentFlag.AlignLeft)
        soft = text(
            "Можно завершить досрочно с подтверждением. Причина завершения сохранится в истории.",
            "body-secondary",
        )
        soft.setWordWrap(True)
        basic.body.addWidget(soft)
        self.open_profile()

    def open_profile(self, profile: FocusProfile | None = None) -> None:
        self.profile_id = profile.id if profile else None
        self.title_label.setText(f"Профиль «{profile.name}»" if profile else "Новый профиль")
        self.name.set_value(profile.name if profile else "")
        # Продуктовое предположение: начальная длительность нового профиля — 25 минут.
        self.duration.set_value(str(profile.duration_min) if profile else "25")
        self.app_mode.set_value(profile.app_mode.value if profile else ListMode.BLACK.value)
        self._refresh_app_mode()
        self.sites = (
            [r.value for r in profile.rules if r.resource_type is ResourceType.SITE]
            if profile
            else []
        )
        self.apps = (
            [r.value for r in profile.rules if r.resource_type is ResourceType.APP]
            if profile
            else []
        )
        self.site_input.set_value("")
        for field in (self.name, self.duration, self.site_input):
            field.set_error(None)
        self.error.hide()
        self.apps_error.hide()
        self._refresh_rules()

    def _refresh_app_mode(self, _value: str = "") -> None:
        white = self.app_mode.value() == ListMode.WHITE.value
        self.apps_caption.setText(
            "Разрешены выбранные программы. Остальные пользовательские программы будут "
            "закрываться. Системные процессы, службы и процессы запуска TimeTracker защищены. "
            "Для запуска добавьте хотя бы одну разрешённую программу."
            if white
            else "Выбранные программы будут закрываться на время сессии."
        )

    @staticmethod
    def _clear(layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            widget.hide()
            widget.deleteLater()

    def _refresh_rules(self) -> None:
        for layout, values, is_app in (
            (self.sites_rows, self.sites, False),
            (self.apps_rows, self.apps, True),
        ):
            self._clear(layout)
            if not values:
                layout.addWidget(
                    text("Программы не добавлены" if is_app else "Сайты не добавлены", "caption")
                )
            for value in values:
                row = QWidget()
                body = QHBoxLayout(row)
                body.setContentsMargins(0, 6, 0, 6)
                labels = QVBoxLayout()
                labels.setSpacing(3)
                title = text(PureWindowsPath(value).name if is_app else value, "body-medium")
                title.setWordWrap(True)
                title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                labels.addWidget(title)
                if is_app:
                    # Полный путь доступен в подсказке, длинный путь не раздвигает страницу.
                    caption = text("Программа Windows · .exe", "caption")
                    caption.setToolTip(value)
                    labels.addWidget(caption)
                body.addLayout(labels, 1)
                remove = IconButton("x", f"Убрать {value}")
                remove.clicked.connect(lambda _=False, v=value, a=is_app: self.remove_rule(v, a))
                body.addWidget(remove)
                row.setToolTip(value)
                layout.addWidget(row)

    def add_site(self) -> bool:
        try:
            value = normalize_domain(self.site_input.value())
        except ValidationError as exc:
            self.site_input.set_error(str(exc))
            self.site_input.line.setFocus()
            return False
        if value not in self.sites:
            self.sites.append(value)
        self.site_input.set_value("")
        self.site_input.set_error(None)
        self._refresh_rules()
        return True

    def choose_app(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, "Выберите программу", "", "Программы Windows (*.exe)"
        )
        if path:
            self.add_app(path)

    def add_app(self, path: str) -> bool:
        try:
            value = normalize_app_path(path)
        except ValidationError as exc:
            self.apps_error.setText(str(exc))
            self.apps_error.show()
            return False
        if value not in self.apps:
            self.apps.append(value)
        self.apps_error.hide()
        self._refresh_rules()
        return True

    def remove_rule(self, value: str, is_app: bool) -> None:
        (self.apps if is_app else self.sites).remove(value)
        self._refresh_rules()

    def save(self) -> None:
        self.error.hide()
        self.name.set_error(None)
        self.duration.set_error(None)
        # Не терять адрес, если пользователь нажал «Сохранить», не нажав «Добавить сайт».
        if self.site_input.value().strip() and not self.add_site():
            return
        try:
            minutes = int(self.duration.value())
        except ValueError:
            self.duration.set_error("Укажите целое число минут от 5 до 480")
            self.duration.line.setFocus()
            return
        draft = ProfileDraft(
            self.name.value(),
            minutes,
            tuple(self.sites),
            tuple(self.apps),
            ListMode(self.app_mode.value()),
        )
        try:
            if self.profile_id is None:
                profile = self._profiles.create(draft)
            else:
                profile = self._profiles.update(self.profile_id, draft)
        except ValidationError as exc:
            field = {
                "name": self.name,
                "duration_min": self.duration,
                "sites": self.site_input,
            }.get(exc.field)
            if field is not None:
                field.set_error(str(exc))
                field.line.setFocus()
            else:
                self.error.setText(str(exc))
                self.error.show()
            return
        except FocusError as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.profile_id = profile.id
        self.saved.emit(profile.id)
