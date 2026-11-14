"""Подписи и разбор полей раздела «История» без Qt: так их проще проверить тестами."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo

from app.timetracking.errors import Conflict, ValidationError
from app.timetracking.formatting import (
    day_month,
    format_duration,
    parse_time_of_day,
    plural,
    time_range,
)
from app.timetracking.history import DayReview, DayStatus, EntryRow
from app.timetracking.models import EntrySource

# Продуктовое предположение: конец раньше начала означает следующий день, только если
# так получается не больше 12 часов (ночная работа 23:00–01:00). Иначе это опечатка.
OVERNIGHT_MAX = timedelta(hours=12)


@dataclass(frozen=True)
class Interval:
    started_at: datetime
    ended_at: datetime
    next_day: bool  # конец — на следующий день


def end_suggestion(start: time, end: time) -> time | None:
    """Подсказка для конца раньше начала: те же минуты, ближайший час после начала
    («15:10 — 14:50» → «15:50»)."""
    for hour in range(start.hour, 24):
        candidate = time(hour, end.minute)
        if candidate > start:
            return candidate
    return None


def parse_interval(day: date, start_text: str, end_text: str, tz: tzinfo) -> Interval:
    """Начало и конец записи из полей «Начало» и «Конец» дня day."""
    try:
        start = parse_time_of_day(start_text)
    except ValueError as exc:
        raise ValidationError(str(exc), field="started_at") from exc
    try:
        end = parse_time_of_day(end_text)
    except ValueError as exc:
        raise ValidationError(str(exc), field="ended_at") from exc
    started_at = datetime.combine(day, start, tzinfo=tz)
    ended_at = datetime.combine(day, end, tzinfo=tz)
    if ended_at > started_at:
        return Interval(started_at, ended_at, False)
    if ended_at == started_at:
        raise ValidationError("Конец совпадает с началом", field="ended_at")
    overnight = ended_at + timedelta(days=1)
    if overnight - started_at <= OVERNIGHT_MAX:
        return Interval(started_at, overnight, True)
    suggestion = end_suggestion(start, end)
    hint = f" Может быть, {suggestion:%H:%M}?" if suggestion else ""
    raise ValidationError(f"Конец раньше начала.{hint}", field="ended_at")


def overlap_message(conflicts: list[Conflict], start: datetime, end: datetime, tz) -> str:
    """«Пересекается с «Макет главной» (13:00–14:25) на 15 мин»."""
    first = conflicts[0]
    c_end = first.ended_at or end
    overlap = (min(end, c_end) - max(start, first.started_at)).total_seconds()
    span = time_range(first.started_at, first.ended_at, tz)
    more = (
        f" и ещё {plural(len(conflicts) - 1, 'запись', 'записи', 'записей')}"
        if len(conflicts) > 1
        else ""
    )
    return f"Пересекается с «{first.task_name}» ({span}) на {format_duration(overlap)}{more}"


def fit_title(start: datetime, end: datetime, fitted: tuple[datetime, datetime], tz) -> str:
    new_start, new_end = fitted
    if new_start != start and new_end != end:
        return f"Записать {time_range(new_start, new_end, tz)}"
    if new_start != start:
        return f"Начать в {new_start.astimezone(tz):%H:%M}"
    return f"Закончить в {new_end.astimezone(tz):%H:%M}"


def places_phrase(count: int) -> str:
    return plural(count, "место", "места", "мест")


def issues_text(review: DayReview) -> str | None:
    """«Нашли 2 места для проверки: пропуск 1 ч и интервал 9 ч 30 мин»."""
    if review.issue_count == 0 or review.is_locked:
        return None
    parts = [f"пропуск {format_duration(g.seconds)}" for g in review.gaps]
    parts += [f"интервал {format_duration(r.seconds)}" for r in review.long_rows]
    listed = ", ".join(parts[:-1]) + (" и " if len(parts) > 1 else "") + parts[-1]
    return f"Нашли {places_phrase(review.issue_count)} для проверки: {listed}."


def source_label(row: EntryRow) -> tuple[str, str]:
    """Пометка записи и тон индикатора."""
    if row.is_running:
        return "Идёт", "positive"
    if row.is_estimate:
        return "Оценка", "brand"
    if row.source is EntrySource.TIMER:
        return "Измерено", "neutral"
    return "Вручную", "neutral"


def row_caption(row: EntryRow, tz) -> str:
    """Вторая строка записи: проект, последняя активность у длинной записи, комментарий."""
    parts = [row.project_name]
    if row.is_long and row.ended_at and row.last_seen_at < row.ended_at - timedelta(minutes=1):
        parts.append(f"активность до {row.last_seen_at.astimezone(tz):%H:%M}")
    if row.note:
        parts.append(row.note)
    return " · ".join(parts)


DAY_STATUS_LABELS = {
    DayStatus.CONFIRMED: ("Подтверждён", "positive"),
    DayStatus.NEEDS_REVIEW: ("Требует проверки", "warning"),
    DayStatus.NOT_REVIEWED: ("Не проверен", "neutral"),
    DayStatus.IN_PROGRESS: ("Идёт", "brand"),
    DayStatus.EMPTY: ("Нет записей", "neutral"),
}


def day_footer(review: DayReview, tz) -> tuple[str, str]:
    """Текст нижней строки дня и тон иконки: warning, positive или neutral."""
    if review.status is DayStatus.CONFIRMED:
        when = review.confirmed_at.astimezone(tz).date()
        return f"День подтверждён {day_month(when)} — записи защищены от изменений", "positive"
    if review.status is DayStatus.IN_PROGRESS:
        return "День ещё идёт — подтвердить его можно будет завтра", "neutral"
    if review.status is DayStatus.NEEDS_REVIEW:
        count = review.issue_count
        verb = "требует" if count % 10 == 1 and count % 100 != 11 else "требуют"
        return f"День не подтверждён: {places_phrase(count)} {verb} решения", "warning"
    return "День не подтверждён — проверьте записи и подтвердите", "warning"


def week_footer(pending: int) -> str:
    if pending == 0:
        return "Все дни недели с записями подтверждены"
    days = plural(pending, "день", "дня", "дней")
    return f"{days} ещё не подтверждены — их можно подтвердить вместе с неделей"


def split_default(started_at: datetime, ended_at: datetime) -> datetime:
    """Точка разделения по умолчанию — середина, округленная до 5 минут."""
    middle = started_at + (ended_at - started_at) / 2
    rounded = middle.replace(second=0, microsecond=0)
    rounded -= timedelta(minutes=rounded.minute % 5)
    lower = started_at + timedelta(minutes=1)
    return max(rounded, lower) if rounded < ended_at - timedelta(minutes=1) else middle
