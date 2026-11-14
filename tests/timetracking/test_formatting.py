import pytest

from app.timetracking.formatting import format_clock, format_duration, format_plan, plural


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (0, "0 мин"),
        (59, "0 мин"),
        (45 * 60, "45 мин"),
        (4 * 3600, "4 ч"),
        (18 * 3600 + 20 * 60 + 30, "18 ч 20 мин"),
        (-5, "0 мин"),
    ],
)
def test_format_duration(seconds, text):
    assert format_duration(seconds) == text


def test_format_clock():
    assert format_clock(0) == "0:00:00"
    assert format_clock(12 * 3600 + 5 * 60 + 9.7) == "12:05:09"


@pytest.mark.parametrize(
    ("minutes", "text"), [(None, "—"), (45, "45 мин"), (90, "1,5 ч"), (40 * 60, "40 ч")]
)
def test_format_plan(minutes, text):
    assert format_plan(minutes) == text


@pytest.mark.parametrize(
    ("count", "text"),
    [
        (1, "1 задача"),
        (3, "3 задачи"),
        (5, "5 задач"),
        (11, "11 задач"),
        (21, "21 задача"),
        (112, "112 задач"),
    ],
)
def test_plural(count, text):
    assert plural(count, "задача", "задачи", "задач") == text
