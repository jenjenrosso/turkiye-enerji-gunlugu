"""phase 1: plant UEVCB mapping column and YEKDEM unit costs (YEKBED)

Revision ID: 0002_phase1_etl
Revises: 0001_initial_schema
Create Date: 2026-12-16 00:00:00.000000+00:00

* ``power_plants.uevcb_id`` — production/withdrawal unit id (UEVÇB) used by the
  KGÜP (``dpp-bulk``) and EAK (``aic``) endpoints to join plan/availability data
  to plants.
* ``yekdem_unit_costs`` — monthly YEKDEM unit cost (YEKBED, TL/MWh).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_phase1_etl"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("power_plants") as batch_op:
        batch_op.add_column(sa.Column("uevcb_id", sa.String(length=64), nullable=True))
        batch_op.create_index("ix_power_plants_uevcb_id", ["uevcb_id"], unique=False)

    op.create_table(
        "yekdem_unit_costs",
        sa.Column("period_date", sa.Date(), nullable=False),
        sa.Column("yekbed_try_mwh", sa.Float(), nullable=True),
        sa.Column("source", sa.String(length=32), server_default=sa.text("'epias'"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("period_date", name="pk_yekdem_unit_costs"),
        sa.CheckConstraint(
            "yekbed_try_mwh IS NULL OR yekbed_try_mwh >= 0",
            name="yekbed_non_negative",
        ),
    )


def downgrade() -> None:
    op.drop_table("yekdem_unit_costs")
    with op.batch_alter_table("power_plants") as batch_op:
        batch_op.drop_index("ix_power_plants_uevcb_id")
        batch_op.drop_column("uevcb_id")
