"""add push_subscriptions table (MOBILE-P2-SCAN-JOBS T5)

Revision ID: c5e9a2d7b814
Revises: a4c7e1b95d20

down_revision is a4c7e1b95d20 (scan jobs), the single head before this ticket.
Additive only: one new table, nothing existing is touched. `endpoint` is unique.
"""
from alembic import op
import sqlalchemy as sa

revision = 'c5e9a2d7b814'
down_revision = 'a4c7e1b95d20'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'push_subscriptions',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('endpoint', sa.String(length=512), nullable=False),
        sa.Column('p256dh', sa.String(length=128), nullable=False),
        sa.Column('auth', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('last_error', sa.String(length=32), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('endpoint', name='uq_push_subscriptions_endpoint'),
    )


def downgrade() -> None:
    op.drop_table('push_subscriptions')
