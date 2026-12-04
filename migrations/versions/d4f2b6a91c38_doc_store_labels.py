"""Document store phase 2 step 5: doc_store_labels, a doctor's review of enrichments

One new table, marks and counts only (never text):
  doc_store_labels  one row per enrichment in a review sample: summary verdict, item marks (JSON
                    of list:position -> right | wrong | invented), items missed, reviewer, when

Revision ID: d4f2b6a91c38
Revises: c3e8a1f05b27
Create Date: 2026-12-02 13:30:00
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd4f2b6a91c38'
down_revision = 'c3e8a1f05b27'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'doc_store_labels',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('sample', sa.String(length=40), nullable=False),
        sa.Column('position', sa.SmallInteger(), nullable=False),
        sa.Column('result_id', sa.Integer(), nullable=False),
        sa.Column('reviewer_id', sa.Integer(), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(), nullable=True),
        sa.Column('summary_verdict', sa.String(length=20), nullable=True),
        sa.Column('item_marks', sa.Text(), nullable=True),
        sa.Column('missed', sa.SmallInteger(), nullable=True),
        sa.Column('skipped', sa.String(length=30), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['result_id'], ['doc_store_results.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['reviewer_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('sample', 'result_id', name='uq_doc_store_label'),
    )
    with op.batch_alter_table('doc_store_labels', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_doc_store_labels_sample'), ['sample'], unique=False)


def downgrade():
    with op.batch_alter_table('doc_store_labels', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_doc_store_labels_sample'))
    op.drop_table('doc_store_labels')
