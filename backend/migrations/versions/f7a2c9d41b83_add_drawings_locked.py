"""drawings locked column

Revision ID: f7a2c9d41b83
Revises: a1f6c3e9b257
Create Date: 2026-12-24

"""
from alembic import context, op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f7a2c9d41b83'
down_revision = 'a1f6c3e9b257'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A SQLite development database may already have the column: the app adds it at
    # startup (`_ensure_drawings_locked_column` in app/main.py).
    if not context.is_offline_mode():
        columns = sa.inspect(op.get_bind()).get_columns('drawings')
        if any(c['name'] == 'locked' for c in columns):
            return
    op.add_column(
        'drawings',
        sa.Column('locked', sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column('drawings', 'locked')
