"""add verdict_history table (ANALYSIS-REDESIGN-P1 T13, #914)

Revision ID: d8a3c1e7f592
Revises: f1b8d3a6c472

down_revision is f1b8d3a6c472 (portfolio earnings override), the single head before this ticket.
Additive only: one new table and one index, nothing existing is touched. Append-only by use.
"""
from alembic import op
import sqlalchemy as sa

revision = 'd8a3c1e7f592'
down_revision = 'f1b8d3a6c472'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'verdict_history',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('symbol', sa.String(length=32), nullable=False),
        sa.Column('analyzed_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('horizon', sa.String(length=32), nullable=False),
        sa.Column('direction', sa.String(length=16), nullable=False),
        sa.Column('strategy', sa.String(length=64), nullable=False),
        sa.Column('verdict', sa.String(length=16), nullable=False),
        sa.Column('lanes_json', sa.Text(), nullable=False),
        sa.Column('inputs_json', sa.Text(), nullable=False),
        sa.Column('scoring_version', sa.String(length=32), nullable=False),
        sa.Column('prices_as_of', sa.Date(), nullable=True),
        sa.Column('eps_as_of', sa.Date(), nullable=True),
        sa.Column('earnings_date', sa.Date(), nullable=True),
        sa.Column('content_hash', sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_verdict_history_key', 'verdict_history',
                    ['symbol', 'horizon', 'direction', 'strategy', 'scoring_version', 'id'])


def downgrade() -> None:
    op.drop_index('ix_verdict_history_key', table_name='verdict_history')
    op.drop_table('verdict_history')
