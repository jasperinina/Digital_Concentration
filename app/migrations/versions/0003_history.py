"""history: day confirmation, change log

История (П3): подтвержденные дни, журнал правок истории и отметка «длинная запись
проверена».

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-15 01:01:51.138219

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

import app.core.db

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "day_confirmation",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("confirmed_at", app.core.db.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("day", name=op.f("pk_day_confirmation")),
    )
    op.create_table(
        "history_change",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "action",
            sa.Enum(
                "added",
                "updated",
                "deleted",
                "restored",
                "split",
                "reviewed",
                "day_confirmed",
                "day_unlocked",
                name="changeaction",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("entry_id", sa.Integer(), nullable=True),
        sa.Column("day", sa.Date(), nullable=True),
        sa.Column("before", sa.JSON(), nullable=True),
        sa.Column("after", sa.JSON(), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("created_at", app.core.db.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_history_change")),
    )
    op.create_index("ix_history_change_created_at", "history_change", ["created_at"])

    # добавление столбца SQLite делает без пересборки таблицы
    op.add_column("time_entry", sa.Column("reviewed_at", app.core.db.UTCDateTime(), nullable=True))


def downgrade() -> None:
    # Пересборка таблицы при удалении столбца теряет индекс по выражению
    # (autogenerate его не видит), поэтому он удаляется и создается заново явно
    op.drop_index("uq_time_entry_single_open", table_name="time_entry")
    with op.batch_alter_table("time_entry", schema=None) as batch_op:
        batch_op.drop_column("reviewed_at")
    op.create_index(
        "uq_time_entry_single_open",
        "time_entry",
        [sa.text("coalesce(ended_at, 0)")],
        unique=True,
        sqlite_where=sa.text("ended_at IS NULL"),
    )

    op.drop_index("ix_history_change_created_at", table_name="history_change")
    op.drop_table("history_change")
    op.drop_table("day_confirmation")
