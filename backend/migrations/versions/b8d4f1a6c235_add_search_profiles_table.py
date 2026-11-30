"""add search_profiles table (MOBILE-P0 T6, #729)

Revision ID: b8d4f1a6c235
Revises: a7f3c2d9e1b4

down_revision is a7f3c2d9e1b4, the single head on 2026-11-30. The client's
snapshot is stored as opaque JSON plus schema_version; id is the client's stable
profile id (scan-schedule entries reference it).
"""
from alembic import op
import sqlalchemy as sa

revision = 'b8d4f1a6c235'
down_revision = 'a7f3c2d9e1b4'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'search_profiles',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('snapshot', sa.JSON(), nullable=False),
        sa.Column('schema_version', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade() -> None:
    op.drop_table('search_profiles')
