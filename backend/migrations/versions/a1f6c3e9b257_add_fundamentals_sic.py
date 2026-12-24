"""add sic column to fundamentals table

Revision ID: a1f6c3e9b257
Revises: d8a3c1e7f592
Create Date: 2026-12-23 00:00:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a1f6c3e9b257'
down_revision = 'd8a3c1e7f592'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('fundamentals', sa.Column('sic', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('fundamentals', 'sic')
