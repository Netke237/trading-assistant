"""Add the earnings override mark to portfolio_positions (EARNINGS-HOLD-TIERS E3).

Revision ID: f1b8d3a6c472
Revises: c5e9a2d7b814

down_revision is c5e9a2d7b814, the single head before this ticket. Additive:
existing rows read false (server default) and a NULL reason. Downgrade drops
both columns inside a batch_alter_table (SQLite needs batch mode).
"""
from alembic import op
import sqlalchemy as sa

revision = "f1b8d3a6c472"
down_revision = "c5e9a2d7b814"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("portfolio_positions", sa.Column(
        "earnings_override", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("portfolio_positions", sa.Column(
        "earnings_override_reason", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("portfolio_positions") as batch:
        batch.drop_column("earnings_override_reason")
        batch.drop_column("earnings_override")
