"""Форматирование длительностей, дат и количеств так, как в макетах:
«18 ч 20 мин», «45 мин», «0:12:05», «из 1,5 ч», «3 задачи», «вчера», «6 ноября»."""

import re
from datetime import date, datetime, time, timedelta, tzinfo

MONTHS_GENITIVE = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)  # fmt: skip
MONTHS_PREPOSITIONAL = (
    "январе", "феврале", "марте", "апреле", "мае", "июне",
    "июле", "августе", "сентябре", "октябре", "ноябре", "декабре",
)  # fmt: skip


WEEKDAYS = ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье")
WEEKDAYS_SHORT = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")


def format_duration(seconds: float) -> str:
    """Длительность с точностью до минуты: «18 ч 20 мин», «4 ч», «45 мин», «0 мин»."""
    minutes = int(max(seconds, 0) // 60)
    hours, minutes = divmod(minutes, 60)
    if hours and minutes:
        return f"{hours} ч {minutes} мин"
    if hours:
        return f"{hours} ч"
    return f"{minutes} мин"


def format_clock(seconds: float) -> str:
    """Показания таймера: «0:00:00», «12:05:09»."""
    total = int(max(seconds, 0))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}"


def format_plan(minutes: int | None) -> str:
    """План в часах: «40 ч», «1,5 ч», «45 мин»; без плана — «—»."""
    if not minutes:
        return "—"
    if minutes < 60:
        return f"{minutes} мин"
    hours = round(minutes / 60, 1)
    text = f"{hours:g}".replace(".", ",")
    return f"{text} ч"


def plural(count: int, one: str, few: str, many: str) -> str:
    """Русское склонение: plural(3, "задача", "задачи", "задач") → «3 задачи»."""
    n = abs(count) % 100
    if 11 <= n <= 14:
        word = many
    elif n % 10 == 1:
        word = one
    elif 2 <= n % 10 <= 4:
        word = few
    else:
        word = many
    return f"{count} {word}"


_HOURS = r"(?:ч|час|часа|часов|h)"
_MINUTES = r"(?:м|мин|минут|минуты|минута|m|min)"
_DURATION_PATTERNS = (
    # «1:30»
    (re.compile(r"^(\d+):([0-5]\d)$"), lambda h, m: int(h) * 60 + int(m)),
    # «2 ч 30 мин», «2ч30м»
    (
        re.compile(rf"^(\d+)\s*{_HOURS}\.?\s*(\d+)\s*{_MINUTES}\.?$"),
        lambda h, m: int(h) * 60 + int(m),
    ),
    # «90 мин»
    (re.compile(rf"^(\d+)\s*{_MINUTES}\.?$"), lambda m: int(m)),
    # «44», «44 ч», «1,5 ч», «1.5»
    (
        re.compile(rf"^(\d+(?:[.,]\d+)?)\s*(?:{_HOURS}\.?)?$"),
        lambda h: round(float(h.replace(",", ".")) * 60),
    ),
)


def parse_duration(value: str) -> int | None:
    """Разбор длительности из поля «План» в минуты. Число без единиц — часы
    (в макетах план задается в часах). Пустая строка — None.
    Непонятная строка — ValueError."""
    value = value.strip().lower()
    if not value:
        return None
    for pattern, convert in _DURATION_PATTERNS:
        match = pattern.match(value)
        if match:
            return convert(*match.groups())
    raise ValueError("Например: 40 ч, 1,5 ч, 90 мин или 1:30")


def format_plan_input(minutes: int | None) -> str:
    """Значение для поля «План»: «44 ч», «1,5 ч», «2 ч 15 мин»."""
    if not minutes:
        return ""
    hours, rest = divmod(minutes, 60)
    if rest == 0:
        return f"{hours} ч"
    if rest == 30:
        return f"{hours},5 ч"
    return format_duration(minutes * 60)


def relative_day(moment: datetime | None, now: datetime) -> str:
    """«сегодня», «вчера», «6 ноября», «6 ноября 2025» — в часовом поясе now.
    Для отсутствующей даты — «—»."""
    if moment is None:
        return "—"
    day = moment.astimezone(now.tzinfo).date()
    today = now.date()
    if day == today:
        return "сегодня"
    if day == today - timedelta(days=1):
        return "вчера"
    label = f"{day.day} {MONTHS_GENITIVE[day.month - 1]}"
    return label if day.year == today.year else f"{label} {day.year}"


def day_month(day: date) -> str:
    """«9 ноября»."""
    return f"{day.day} {MONTHS_GENITIVE[day.month - 1]}"


def day_title(day: date) -> str:
    """«Понедельник, 9 ноября»."""
    return f"{WEEKDAYS[day.weekday()]}, {day_month(day)}"


def day_short(day: date) -> str:
    """«Пн, 2 ноября»."""
    return f"{WEEKDAYS_SHORT[day.weekday()]}, {day_month(day)}"


def week_title(start: date) -> str:
    """«2–8 ноября», «30 ноября – 6 декабря»."""
    end = start + timedelta(days=6)
    if start.month == end.month:
        return f"{start.day}–{end.day} {MONTHS_GENITIVE[end.month - 1]}"
    return f"{day_month(start)} – {day_month(end)}"


def time_range(started_at: datetime, ended_at: datetime | None, tz: tzinfo | None) -> str:
    """«09:00–11:40»; у идущей записи — «09:00–сейчас»."""
    start = f"{started_at.astimezone(tz):%H:%M}"
    end = f"{ended_at.astimezone(tz):%H:%M}" if ended_at else "сейчас"
    return f"{start}–{end}"


def parse_time_of_day(value: str) -> time:
    """Время из поля ввода: «14:10», «14.10», «1410», «9:05», «9». ValueError — непонятно."""
    value = value.strip().replace(".", ":").replace(" ", "")
    match = re.fullmatch(r"(\d{1,2})(?::?(\d{2}))?", value)
    if not match:
        raise ValueError("Укажите время в формате ЧЧ:ММ")
    hours, minutes = int(match[1]), int(match[2] or 0)
    if hours > 23 or minutes > 59:
        raise ValueError("Укажите время в формате ЧЧ:ММ")
    return time(hours, minutes)
