"""add scan_jobs table (MOBILE-P2-SCAN-JOBS T1)

Revision ID: a4c7e1b95d20
Revises: e8b3d1f6a490

down_revision is e8b3d1f6a490 (mobile auth), the single head on 2026-12-06.
Additive only: one new table and its indexes, nothing existing is touched. The
partial unique index allows at most one queued/running job per saved scan
(entry_id); the CHECK on `error` keeps free text out of the column.
"""
from alembic import op
import sqlalchemy as sa

revision = 'a4c7e1b95d20'
down_revision = 'e8b3d1f6a490'
branch_labels = None
depends_on = None

_LIVE = "status IN ('queued', 'running')"


def upgrade() -> None:
    op.create_table(
        'scan_jobs',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('entry_id', sa.String(), nullable=False),
        sa.Column('profile_id', sa.String(), nullable=False),
        sa.Column('profile_name', sa.String(), nullable=False),
        sa.Column('mode', sa.String(length=16), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('error', sa.String(length=32), nullable=True),
        sa.Column('candidate_count', sa.Integer(), nullable=False),
        sa.Column('status_counts_json', sa.Text(), nullable=True),
        sa.Column('regime', sa.String(), nullable=True),
        sa.Column('summary', sa.String(), nullable=True),
        sa.Column('result_json', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled', 'interrupted')",
            name='ck_scan_jobs_status'),
        sa.CheckConstraint(
            "error IS NULL OR error IN ('scan_failed', 'cancelled', 'interrupted', 'legacy_cap_units')",
            name='ck_scan_jobs_error'),
    )
    op.create_index('ix_scan_jobs_finished_at', 'scan_jobs', ['finished_at'])
    op.create_index('ix_scan_jobs_entry_id', 'scan_jobs', ['entry_id'])
    op.create_index(
        'uq_scan_jobs_live_entry', 'scan_jobs', ['entry_id'], unique=True,
        sqlite_where=sa.text(_LIVE), postgresql_where=sa.text(_LIVE),
    )


def downgrade() -> None:
    op.drop_index('uq_scan_jobs_live_entry', table_name='scan_jobs')
    op.drop_index('ix_scan_jobs_entry_id', table_name='scan_jobs')
    op.drop_index('ix_scan_jobs_finished_at', table_name='scan_jobs')
    op.drop_table('scan_jobs')
