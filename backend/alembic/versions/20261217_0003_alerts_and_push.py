"""phase 3: alert logs table and alert target_type column

Revision ID: 0003_alerts_and_push
Revises: 0002_phase1_etl
Create Date: 2026-12-17 00:00:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_alerts_and_push"
down_revision: str | None = "0002_phase1_etl"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
ALERT_TYPES_SQL = (
    "'ptf_tomorrow_published', 'ptf_threshold', 'smf_threshold', "
    "'plant_pms_outage', 'wind_threshold'"
)


def upgrade() -> None:
    with op.batch_alter_table("user_alerts") as batch_op:
        batch_op.add_column(sa.Column("target_type", sa.String(length=16), nullable=True))
        batch_op.create_check_constraint(
            "target_type_valid",
            "target_type IS NULL OR target_type IN ('plant', 'province', 'district')",
        )

    op.create_table(
        "alert_logs",
        sa.Column("id", BIGINT, autoincrement=True, nullable=False),
        sa.Column("alert_id", BIGINT, nullable=False),
        sa.Column("user_id", BIGINT, nullable=False),
        sa.Column("alert_type", sa.String(length=48), nullable=False),
        sa.Column("dedupe_key", sa.String(length=128), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=True),
        sa.Column("sent_ok", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("error", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_alert_logs"),
        sa.ForeignKeyConstraint(
            ["alert_id"],
            ["user_alerts.id"],
            name="fk_alert_logs_alert_id_user_alerts",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_alert_logs_user_id_users",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("alert_id", "dedupe_key", name="uq_alert_logs_alert_id_dedupe_key"),
        sa.CheckConstraint(f"alert_type IN ({ALERT_TYPES_SQL})", name="alert_type_valid"),
    )
    op.create_index("ix_alert_logs_alert_id_created_at", "alert_logs", ["alert_id", "created_at"], unique=False)
    op.create_index("ix_alert_logs_user_id_created_at", "alert_logs", ["user_id", "created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_alert_logs_user_id_created_at", table_name="alert_logs")
    op.drop_index("ix_alert_logs_alert_id_created_at", table_name="alert_logs")
    op.drop_table("alert_logs")
    with op.batch_alter_table("user_alerts") as batch_op:
        batch_op.drop_constraint("target_type_valid", type_="check")
        batch_op.drop_column("target_type")
