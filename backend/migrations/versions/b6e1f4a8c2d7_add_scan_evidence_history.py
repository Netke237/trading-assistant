"""Add the scan_evidence_history table (#943).

Additive: creates one new table and touches no existing table or row. The
downgrade refuses to drop data: it only removes an empty table.

Revision ID: b6e1f4a8c2d7
Revises: f7a2c9d41b83
"""
from alembic import op
import sqlalchemy as sa

revision = 'b6e1f4a8c2d7'
down_revision = 'f7a2c9d41b83'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'scan_evidence_history',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('source', sa.String(32), nullable=False),
        sa.Column('source_id', sa.String(), nullable=False),
        sa.Column('content_sha256', sa.String(64), nullable=False),
        sa.Column('category', sa.String(), nullable=False),
        sa.Column('generation', sa.Integer(), nullable=True),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('recorded_at', sa.String(), nullable=False),
        sa.Column('schema_version', sa.Integer(), nullable=False),
        sa.Column('envelope_json', sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source', 'source_id', 'content_sha256',
                            name='uq_scan_evidence_history_source'),
        sqlite_autoincrement=True,
    )
    op.create_index('ix_scan_evidence_history_category_id', 'scan_evidence_history',
                    ['category', 'id'])


def downgrade() -> None:
    if op.get_bind().dialect.name == 'postgresql':
        # Held until commit: no writer can add a row between the check and the drop.
        op.execute('LOCK TABLE scan_evidence_history IN ACCESS EXCLUSIVE MODE')
    if op.get_bind().execute(sa.text('SELECT 1 FROM scan_evidence_history LIMIT 1')).first():
        raise RuntimeError(
            'scan_evidence_history holds retained evidence; refusing destructive downgrade')
    op.drop_index('ix_scan_evidence_history_category_id', table_name='scan_evidence_history')
    op.drop_table('scan_evidence_history')
