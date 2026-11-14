"""Раздел «История» (П3): подписи, диалоги записи, разделения, длинного интервала
и разблокировки, страница дня и недели. Часовой пояс — UTC, «сейчас» — 10 ноября."""

from datetime import UTC, date, time

import pytest
from PySide6.QtWidgets import QDialog

from app.core.main_window import MainWindow
from app.timetracking.entries import EntryDraft
from app.timetracking.errors import ValidationError
from app.timetracking.history import DayStatus
from app.timetracking.models import EntrySource
from app.timetracking.module import TimeTracking
from app.timetracking.projects import ProjectDraft, TaskDraft
from app.timetracking.ui.controller import TimerController
from app.timetracking.ui.history.actions import HistoryActions
from app.timetracking.ui.history.dialogs import (
    EntryDialog,
    LongEntryDialog,
    SplitDialog,
    UnlockDayDialog,
)
from app.timetracking.ui.history.page import HistoryPage
from app.timetracking.ui.history.presenters import (
    day_footer,
    end_suggestion,
    issues_text,
    parse_interval,
)
from tests.timetracking.conftest import at

YESTERDAY = date(2026, 11, 9)
Accepted = QDialog.DialogCode.Accepted
Rejected = QDialog.DialogCode.Rejected


class DialogScript:
    """Подмена exec(): для типа диалога — функция, которая с ним что-то делает
    и возвращает код результата."""

    def __init__(self):
        self.handlers = {}
        self.opened = []

    def on(self, dialog_type, handler):
        self.handlers[dialog_type] = handler

    def __call__(self, dialog):
        self.opened.append(dialog)
        handler = self.handlers.get(type(dialog))
        return handler(dialog) if handler else Rejected


def submit(dialog):
    dialog.submit()
    return dialog.result()


@pytest.fixture
def tt(session_factory, clock):
    return TimeTracking(session_factory, clock, tz=lambda: UTC)


@pytest.fixture
def call_task(tt):
    project = tt.projects.create(ProjectDraft(name="Студия «Север»"))
    return tt.tasks.create(project.id, TaskDraft(name="Созвон с клиентом"))


@pytest.fixture
def script():
    return DialogScript()


@pytest.fixture
def snackbars():
    return []


@pytest.fixture
def actions(qtbot, tt, script, snackbars):
    return HistoryActions(
        tt, lambda: None, open_dialog=script,
        show_snackbar=lambda message, label, callback: snackbars.append((message, callback)),
    )  # fmt: skip


def row_of(tt, task_name, day=YESTERDAY):
    return next(r for r in tt.history.day(day).rows if r.task_name == task_name)


# --- подписи ---


def test_parse_interval_rules():
    interval = parse_interval(YESTERDAY, "9:05", "1130", UTC)
    assert (interval.started_at, interval.ended_at) == (at(9, 5, 9), at(11, 30, 9))
    night = parse_interval(YESTERDAY, "23:00", "01:00", UTC)
    assert night.next_day and night.ended_at == at(1, 0, 10)
    with pytest.raises(ValidationError, match=r"Конец раньше начала\. Может быть, 15:50\?"):
        parse_interval(YESTERDAY, "15:10", "14:50", UTC)
    with pytest.raises(ValidationError) as error:
        parse_interval(YESTERDAY, "25:00", "14:50", UTC)
    assert error.value.field == "started_at"
    assert end_suggestion(time(23, 30), time(23, 10)) is None


def test_issue_and_footer_texts(tt, task):
    tt.entries.add(EntryDraft(task.id, at(9, 0, 9), at(11, 40, 9)))
    tt.entries.add(EntryDraft(task.id, at(12, 40, 9), at(22, 10, 9)))
    review = tt.history.day(YESTERDAY)
    assert issues_text(review) == ("Нашли 2 места для проверки: пропуск 1 ч и интервал 9 ч 30 мин.")
    assert day_footer(review, UTC) == ("День не подтверждён: 2 места требуют решения", "warning")


# --- диалог записи ---


def test_add_entry_dialog_saves_manual_entry(qtbot, tt, actions, script, task):
    def fill(dialog):
        dialog.date.set_value(YESTERDAY)
        dialog.start.set_value("10:00")
        dialog.end.set_value("11:30")
        dialog.note.set_value("Правки по макету")
        dialog._recalc()
        assert dialog.duration.text() == "1 ч 30 мин"
        assert dialog.totals.rows == [("Редизайн сайта", "+1 ч 30 мин")]
        return submit(dialog)

    script.on(EntryDialog, fill)
    assert actions.add_entry(YESTERDAY)
    entry = row_of(tt, "Макет главной")
    assert (entry.started_at, entry.ended_at, entry.note) == (at(10, 0, 9), at(11, 30, 9),
                                                              "Правки по макету")  # fmt: skip
    assert entry.source is EntrySource.MANUAL


def test_bad_time_disables_save(qtbot, tt, actions, script, task):
    def check(dialog):
        dialog.date.set_value(YESTERDAY)
        dialog.start.set_value("15:10")
        dialog.end.set_value("14:50")
        dialog._recalc()
        assert not dialog.save_button.isEnabled()
        assert dialog.time_error.text() == "Конец раньше начала. Может быть, 15:50?"
        assert dialog.problem.isVisibleTo(dialog)
        return submit(dialog)

    script.on(EntryDialog, check)
    assert not actions.add_entry(YESTERDAY)
    assert tt.history.day(YESTERDAY).rows == []


def test_edit_with_overlap_offers_trim_and_fit(qtbot, tt, actions, script, task, call_task):
    tt.entries.add(EntryDraft(task.id, at(13, 0, 9), at(14, 25, 9)))
    tt.entries.add(EntryDraft(call_task.id, at(14, 25, 9), at(15, 10, 9)))

    def edit(dialog):
        dialog.start.set_value("14:10")
        dialog._recalc()
        assert dialog.overlap_box.isVisibleTo(dialog)
        assert dialog.time_error.text() == (
            "Пересекается с «Макет главной» (13:00–14:25) на 15 мин"
        )
        assert dialog.trim_card.title.text() == "Обрезать «Макет главной» до 14:10"
        assert dialog.trim_card.caption.text() == "15 мин перейдут «Созвон с клиентом»"
        assert dialog.fit_card.title.text() == "Начать в 14:25"
        assert dialog.totals.rows == [("Редизайн сайта", "−15 мин"),
                                      ("Студия «Север»", "+15 мин")]  # fmt: skip
        assert dialog.totals.summary.text() == (
            "Итого 2 ч 10 мин — без изменений, двойного учёта нет"
        )
        return submit(dialog)

    script.on(EntryDialog, edit)
    assert actions.edit_entry(YESTERDAY, row_of(tt, "Созвон с клиентом"))
    assert row_of(tt, "Макет главной").ended_at == at(14, 10, 9)
    assert row_of(tt, "Созвон с клиентом").started_at == at(14, 10, 9)


def test_cancel_option_returns_original_times(qtbot, tt, actions, script, task, call_task):
    tt.entries.add(EntryDraft(task.id, at(13, 0, 9), at(14, 25, 9)))
    tt.entries.add(EntryDraft(call_task.id, at(14, 25, 9), at(15, 10, 9)))

    def edit(dialog):
        dialog.start.set_value("14:10")
        dialog._recalc()
        dialog.cancel_card.set_checked()
        assert dialog.start.value() == "14:25"
        assert not dialog.overlap_box.isVisibleTo(dialog)
        return Rejected

    script.on(EntryDialog, edit)
    actions.edit_entry(YESTERDAY, row_of(tt, "Созвон с клиентом"))


def test_restore_gap_saves_estimate(qtbot, tt, actions, script, task):
    tt.entries.add(EntryDraft(task.id, at(9, 0, 9), at(11, 40, 9)))
    tt.entries.add(EntryDraft(task.id, at(12, 40, 9), at(13, 0, 9)))
    gap = tt.history.day(YESTERDAY).gaps[0]

    def restore(dialog):
        assert dialog.title_label.text() == "Восстановить пропуск"
        assert dialog.task.task_id() == task.id  # задача записи перед пропуском
        assert dialog.save_button.label == "Добавить 1 ч"
        return submit(dialog)

    script.on(EntryDialog, restore)
    assert actions.restore_gap(YESTERDAY, gap)
    restored = tt.history.day(YESTERDAY).rows[1]
    assert restored.source is EntrySource.RESTORED and restored.is_estimate
    assert tt.history.day(YESTERDAY).gaps == []


# --- удаление, разделение, длинный интервал ---


def test_delete_shows_undo(qtbot, tt, actions, snackbars, call_task):
    tt.entries.add(EntryDraft(call_task.id, at(12, 40, 9), at(13, 0, 9)))
    assert actions.delete_entry(YESTERDAY, row_of(tt, "Созвон с клиентом"))
    assert tt.history.day(YESTERDAY).rows == []
    message, undo = snackbars[0]
    assert message == "Запись «Созвон с клиентом» удалена"
    undo()
    assert len(tt.history.day(YESTERDAY).rows) == 1


def test_split_dialog(qtbot, tt, actions, script, task, call_task):
    tt.entries.add(EntryDraft(task.id, at(13, 0, 9), at(15, 10, 9)))

    def split(dialog):
        dialog.point.set_value("14:25")
        dialog.second.task.set_task_id(call_task.id)
        dialog._sync()
        assert dialog.first.span.text() == "13:00–14:25"
        assert dialog.second.duration.text() == "45 мин"
        return submit(dialog)

    script.on(SplitDialog, split)
    assert actions.split_entry(YESTERDAY, row_of(tt, "Макет главной"))
    rows = tt.history.day(YESTERDAY).rows
    assert [(r.task_name, r.started_at) for r in rows] == [
        ("Макет главной", at(13, 0, 9)),
        ("Созвон с клиентом", at(14, 25, 9)),
    ]


def test_split_point_outside_interval(qtbot, tt, task):
    entry = tt.entries.add(EntryDraft(task.id, at(13, 0, 9), at(15, 10, 9)))
    row = row_of(tt, "Макет главной")
    actions = HistoryActions(tt, lambda: None)
    dialog = SplitDialog(None, tt.entries, row, actions.task_choices(), UTC)
    qtbot.addWidget(dialog)
    dialog.point.set_value("16:00")
    dialog._sync()
    assert not dialog.split_button.isEnabled()
    assert dialog.point.help.text() == "Точка должна быть внутри интервала"
    assert tt.entries.get(entry.id).ended_at == at(15, 10, 9)


def test_long_entry_ends_at_last_activity(qtbot, tt, actions, script, task, clock):
    clock.set(at(10, 0, 8))
    tt.timer.start(task.id)
    clock.set(at(18, 42, 8))
    tt.timer.heartbeat()
    clock.set(at(22, 30, 8))
    tt.timer.stop()
    clock.set(at(9, 0, 10))
    day = date(2026, 11, 8)
    row = tt.history.day(day).long_rows[0]

    def at_last_seen(dialog):
        assert dialog.at_last_seen.is_checked()
        assert dialog.at_last_seen.title.text() == "Закончить в 18:42"
        return submit(dialog)

    script.on(LongEntryDialog, at_last_seen)
    assert actions.check_long_entry(day, row)
    assert tt.history.day(day).rows[0].ended_at == at(18, 42, 8)


def test_long_entry_left_as_is(qtbot, tt, actions, script, task):
    tt.entries.add(EntryDraft(task.id, at(8, 0, 9), at(17, 30, 9)))

    def keep(dialog):
        dialog.keep.set_checked()
        return submit(dialog)

    script.on(LongEntryDialog, keep)
    assert actions.check_long_entry(YESTERDAY, tt.history.day(YESTERDAY).long_rows[0])
    review = tt.history.day(YESTERDAY)
    assert review.long_rows == [] and review.rows[0].seconds == 9.5 * 3600


# --- подтвержденный день ---


def test_editing_locked_day_asks_to_unlock(qtbot, tt, actions, script, task):
    tt.entries.add(EntryDraft(task.id, at(9, 0, 9), at(10, 0, 9)))
    tt.history.confirm_day(YESTERDAY)

    script.on(UnlockDayDialog, lambda d: Rejected)
    assert not actions.edit_entry(YESTERDAY, row_of(tt, "Макет главной"))
    assert tt.history.day(YESTERDAY).is_locked
    assert [type(d) for d in script.opened] == [UnlockDayDialog]

    def unlock(dialog):
        dialog.reason.set_value("Заказчик попросил уточнить")
        return Accepted

    script.on(UnlockDayDialog, unlock)
    script.on(EntryDialog, lambda d: Rejected)
    actions.edit_entry(YESTERDAY, row_of(tt, "Макет главной"))
    assert not tt.history.day(YESTERDAY).is_locked
    assert type(script.opened[-1]) is EntryDialog
    assert tt.history.changes()[0].reason == "Заказчик попросил уточнить"


# --- страница ---


@pytest.fixture
def page(qtbot, tt, clock, actions):
    controller = TimerController(tt.timer, clock)
    widget = HistoryPage(tt, controller, actions)
    qtbot.addWidget(widget)
    return widget


def test_day_page_rows_and_confirm(page, tt, task, call_task):
    tt.entries.add(EntryDraft(task.id, at(9, 0, 9), at(11, 40, 9)))
    tt.entries.add(EntryDraft(call_task.id, at(12, 40, 9), at(13, 0, 9)))
    page.show_day(YESTERDAY)
    assert page.period_label.text() == "Понедельник, 9 ноября"
    kinds = [w.property("historyRow") for w in page.day_view.rows]
    assert kinds == ["entry", "gap", "entry"]
    assert page.day_view.totals.text() == "Итого 3 ч"
    assert page.footer_text.text() == "День не подтверждён: 1 место требует решения"
    assert page.next_button.isEnabled()

    page.confirm_button.click()
    assert tt.history.day(YESTERDAY).status is DayStatus.CONFIRMED
    assert page.unlock_button.isVisibleTo(page)
    assert not page.confirm_button.isVisibleTo(page)
    assert not page.day_view.issues.isVisibleTo(page)


def test_today_cannot_be_confirmed_and_next_is_disabled(page):
    page.show_day(date(2026, 11, 10))
    assert not page.next_button.isEnabled()
    assert page.day_view.empty.isVisibleTo(page)
    assert "Сегодня учёт ещё не вёлся" in page.day_view.empty.caption.text()


def test_week_page(page, tt, task, clock):
    clock.set(at(9, 0, 11))
    tt.entries.add(EntryDraft(task.id, at(9, 0, 9), at(12, 0, 9)))
    tt.entries.add(EntryDraft(task.id, at(9, 0, 10), at(9, 30, 10), is_estimate=True))
    page.show_week(date(2026, 11, 10))
    assert page.period_label.text() == "9–15 ноября"
    assert len(page.week_view.table.rows()) == 3  # пн, вт, ср (сегодня)
    assert page.week_view.kpi_estimate.value.text() == "30 мин"
    assert page.footer_text.text() == (
        "2 дня ещё не подтверждены — их можно подтвердить вместе с неделей"
    )
    page.only_estimates.switch.setChecked(True)
    assert len(page.week_view.table.rows()) == 1

    page.next_pending_button.click()
    assert page.mode == "day" and page.current_day == YESTERDAY
    page.show_week()
    page.confirm_button.click()
    assert tt.history.week(YESTERDAY).pending == []


def test_main_window_has_history(qtbot, session_factory, clock, task):
    window = MainWindow(session_factory, clock)
    qtbot.addWidget(window)
    window.show_section("history")
    assert window.pages.currentWidget() is window.history
    assert window.today.add_button.label == "Добавить запись"
