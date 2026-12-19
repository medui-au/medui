"""Care plan wording approval (ADR-244): a change record, and an approved column on the condition names
and phrases where those tables exist. Names in use stay in use. A phrase still marked as a draft waits for
approval; the others stay in use.

Revision ID: c4d8a1f6e237
Revises: a7c3e9f1b524
Create Date: 2026-12-18 21:00:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c4d8a1f6e237'
down_revision = 'a7c3e9f1b524'
branch_labels = None
depends_on = None

TABLES = {'mapdata_condition_handles': 'true', 'mapdata_plan_phrases': "coalesce(source, '') NOT LIKE 'Draft%'"}


def _columns(table):
    insp = sa.inspect(op.get_bind())
    return {c['name'] for c in insp.get_columns(table)} if insp.has_table(table) else None


def upgrade():
    op.create_table('care_plan_wording_changes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('row_id', sa.Integer(), nullable=False),
    sa.Column('subject', sa.Text(), nullable=False),
    sa.Column('action', sa.String(length=20), nullable=False),
    sa.Column('before', sa.JSON(), nullable=True),
    sa.Column('after', sa.JSON(), nullable=True),
    sa.Column('by_id', sa.Integer(), nullable=True),
    sa.Column('at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['by_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_care_plan_wording_changes_kind', 'care_plan_wording_changes', ['kind'])
    op.create_index('ix_care_plan_wording_changes_row_id', 'care_plan_wording_changes', ['row_id'])
    for table, in_use in TABLES.items():
        cols = _columns(table)
        if cols is None or 'approved' in cols:
            continue
        op.execute(f'ALTER TABLE {table} ADD COLUMN approved BOOLEAN')
        op.execute(f'UPDATE {table} SET approved = ({in_use})')


def downgrade():
    for table in TABLES:
        if 'approved' in (_columns(table) or ()):
            op.execute(f'ALTER TABLE {table} DROP COLUMN approved')
    op.drop_table('care_plan_wording_changes')
