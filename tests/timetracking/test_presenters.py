from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.core.models import ProjectStatus
from app.timetracking.formatting import format_plan_input, parse_duration, relative_day
from app.timetracking.intervals import month_period
from app.timetracking.projects import ProjectSummary
from app.timetracking.ui.projects.presenters import (
    plan_caption,
    project_badge,
    project_subtitle,
    projects_meta,
)

MSK = timezone(timedelta(hours=3))


def summary(**fields) -> ProjectSummary:
    base = dict(
        project_id=1,
        name="Редизайн сайта",
        client=None,
        description=None,
        status=ProjectStatus.ACTIVE,
        color="indigo",
        planned_minutes=40 * 60,
        archived_at=None,
        tracked_seconds=10 * 3600,
        period_seconds=0,
        last_entry_at=None,
    )
    return ProjectSummary(**{**base, **fields})


@pytest.mark.parametrize(
    ("fields", "label", "tone"),
    [
        ({}, "Активный", "positive"),
        ({"planned_minutes": 90, "tracked_seconds": 2 * 3600}, "Перерасход", "warning"),
        ({"planned_minutes": None}, "Без плана", "neutral"),
        ({"status": ProjectStatus.ON_HOLD}, "На паузе", "neutral"),
        (
            {"status": ProjectStatus.COMPLETED, "archived_at": datetime(2026, 11, 1, tzinfo=UTC)},
            "Завершён",
            "neutral",
        ),
        ({"archived_at": datetime(2026, 11, 1, tzinfo=UTC)}, "В архиве", "neutral"),
    ],
)
def test_project_badge(fields, label, tone):
    badge = project_badge(summary(**fields))
    assert (badge.label, badge.tone) == (label, tone)


def test_project_subtitle():
    assert project_subtitle(summary(client="Студия «Север»")) == "Студия «Север»"
    assert project_subtitle(summary(description="Планирование, созвоны")) == (
        "Планирование, созвоны"
    )
    assert project_subtitle(summary()) == "Без клиента"


def test_captions_like_in_mockup():
    assert plan_caption(82, 40 * 60) == "82% из 40 ч"
    assert plan_caption(133, 90) == "133% из 1,5 ч"
    assert plan_caption(None, None) == "—"
    assert projects_meta(4, 14) == "4 активных · 14 в архиве"
    assert projects_meta(1, 0) == "1 активный · 0 в архиве"


@pytest.mark.parametrize(
    ("value", "minutes"),
    [
        ("44", 44 * 60),
        ("44 ч", 44 * 60),
        ("1,5 ч", 90),
        ("1.5", 90),
        ("90 мин", 90),
        ("1:30", 90),
        ("2 ч 30 мин", 150),
        ("", None),
        ("  ", None),
    ],
)
def test_parse_duration(value, minutes):
    assert parse_duration(value) == minutes


@pytest.mark.parametrize("value", ["много", "1:75", "-3"])
def test_parse_duration_rejects_garbage(value):
    with pytest.raises(ValueError):
        parse_duration(value)


@pytest.mark.parametrize("minutes", [44 * 60, 90, 135])
def test_plan_input_roundtrip(minutes):
    assert parse_duration(format_plan_input(minutes)) == minutes


def test_relative_day_uses_local_date():
    now = datetime(2026, 11, 14, 10, 0, tzinfo=MSK)
    # 13 ноября 22:30 UTC — по Москве уже 14 ноября
    assert relative_day(datetime(2026, 11, 13, 22, 30, tzinfo=UTC), now) == "сегодня"
    assert relative_day(datetime(2026, 11, 13, 12, 0, tzinfo=UTC), now) == "вчера"
    assert relative_day(datetime(2026, 11, 6, 12, 0, tzinfo=UTC), now) == "6 ноября"
    assert relative_day(datetime(2025, 12, 30, 12, 0, tzinfo=UTC), now) == "30 декабря 2025"
    assert relative_day(None, now) == "—"


def test_month_period_in_local_time():
    period = month_period(datetime(2026, 11, 14, 10, 0, tzinfo=MSK))
    assert period.start == datetime(2026, 10, 31, 21, 0, tzinfo=UTC)
    assert period.end == datetime(2026, 11, 30, 21, 0, tzinfo=UTC)
    december = month_period(datetime(2026, 12, 5, tzinfo=UTC))
    assert december.end == datetime(2027, 1, 1, tzinfo=UTC)
