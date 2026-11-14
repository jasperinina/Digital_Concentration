"""Форматирование длительностей и количеств так, как в макетах:
«18 ч 20 мин», «45 мин», «0:12:05», «из 1,5 ч», «3 задачи»."""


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
