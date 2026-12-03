"""add mobile auth tables: passkeys, sessions, enrolment codes (MOBILE-P1A T1)

Revision ID: e8b3d1f6a490
Revises: b8d4f1a6c235

down_revision is b8d4f1a6c235 (search_profiles), the single head on 2026-12-01.
Additive only: three new tables, nothing existing is touched. sign_count is
BIGINT because a WebAuthn counter is an unsigned 32-bit value and PostgreSQL
INTEGER tops out at 2^31-1. A session token and an enrolment code are stored
only as SHA-256 hex.
"""
from alembic import op
import sqlalchemy as sa

revision = 'e8b3d1f6a490'
down_revision = 'b8d4f1a6c235'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'mobile_passkeys',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('credential_id', sa.String(length=1024), nullable=False),
        sa.Column('public_key', sa.LargeBinary(), nullable=False),
        sa.Column('sign_count', sa.BigInteger(), nullable=False),
        sa.Column('label', sa.String(length=100), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('credential_id'),
    )
    op.create_table(
        'mobile_sessions',
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('credential_id', sa.String(length=1024), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('token_hash'),
    )
    op.create_index('ix_mobile_sessions_credential_id', 'mobile_sessions', ['credential_id'])
    op.create_table(
        'mobile_enrol_codes',
        sa.Column('code_hash', sa.String(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('code_hash'),
    )


def downgrade() -> None:
    op.drop_table('mobile_enrol_codes')
    op.drop_index('ix_mobile_sessions_credential_id', table_name='mobile_sessions')
    op.drop_table('mobile_sessions')
    op.drop_table('mobile_passkeys')
