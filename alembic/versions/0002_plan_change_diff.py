"""add diff_json to plan_change_logs

Revision ID: 0002_plan_change_diff
Revises: 0001_payment_plan
Create Date: 2026-12-02
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0002_plan_change_diff"
down_revision: Union[str, None] = "0001_payment_plan"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "plan_change_logs",
        sa.Column("diff_json", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.alter_column("plan_change_logs", "diff_json", server_default=None)


def downgrade() -> None:
    op.drop_column("plan_change_logs", "diff_json")
