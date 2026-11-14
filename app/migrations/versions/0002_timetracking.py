"""timetracking: projects, tasks, time entries

Учет времени: поля проекта (клиент, описание, статус, план, цвет, архив),
состояние задачи и таблица записей учета time_entry.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-14 23:35:03.647356

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

import app.core.db

# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: Union[str, Sequence[str], None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("project", schema=None) as batch_op:
        batch_op.add_column(sa.Column("client", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("description", sa.Text(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "status",
                sa.Enum(
                    "active",
                    "on_hold",
                    "completed",
                    name="projectstatus",
                    native_enum=False,
                    create_constraint=True,
                    length=20,
                ),
                server_default="active",
                nullable=False,
            )
        )
        batch_op.add_column(sa.Column("planned_minutes", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("color", sa.String(length=20), server_default="indigo", nullable=False)
        )
        batch_op.add_column(sa.Column("archived_at", app.core.db.UTCDateTime(), nullable=True))

    with op.batch_alter_table("task", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "state",
                sa.Enum(
                    "not_started",
                    "in_progress",
                    "done",
                    name="taskstate",
                    native_enum=False,
                    create_constraint=True,
                    length=20,
                ),
                server_default="not_started",
                nullable=False,
            )
        )

    op.create_table(
        "time_entry",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("started_at", app.core.db.UTCDateTime(), nullable=False),
        sa.Column("ended_at", app.core.db.UTCDateTime(), nullable=True),
        sa.Column(
            "source",
            sa.Enum(
                "timer",
                "manual",
                "restored",
                name="entrysource",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("is_estimate", sa.Boolean(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("last_seen_at", app.core.db.UTCDateTime(), nullable=False),
        sa.Column("created_at", app.core.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", app.core.db.UTCDateTime(), nullable=False),
        sa.CheckConstraint(
            "ended_at IS NULL OR ended_at > started_at",
            name=op.f("ck_time_entry_ends_after_start"),
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["task.id"],
            name=op.f("fk_time_entry_task_id_task"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_time_entry")),
    )
    op.create_index("ix_time_entry_started_at", "time_entry", ["started_at"])
    op.create_index("ix_time_entry_task_id", "time_entry", ["task_id"])
    # Инвариант таймера: открыта не более одной записи (autogenerate такие индексы
    # не видит, поэтому индекс описан вручную)
    op.create_index(
        "uq_time_entry_single_open",
        "time_entry",
        [sa.text("coalesce(ended_at, 0)")],
        unique=True,
        sqlite_where=sa.text("ended_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_time_entry_single_open", table_name="time_entry")
    op.drop_index("ix_time_entry_task_id", table_name="time_entry")
    op.drop_index("ix_time_entry_started_at", table_name="time_entry")
    op.drop_table("time_entry")

    # CHECK-ограничения перечислений удаляются вместе со столбцами явно,
    # иначе пересобранная таблица SQLite ссылается на удаленный столбец
    with op.batch_alter_table("task", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_task_taskstate"), type_="check")
        batch_op.drop_column("state")

    with op.batch_alter_table("project", schema=None) as batch_op:
        batch_op.drop_column("archived_at")
        batch_op.drop_column("color")
        batch_op.drop_column("planned_minutes")
        batch_op.drop_constraint(op.f("ck_project_projectstatus"), type_="check")
        batch_op.drop_column("status")
        batch_op.drop_column("description")
        batch_op.drop_column("client")
