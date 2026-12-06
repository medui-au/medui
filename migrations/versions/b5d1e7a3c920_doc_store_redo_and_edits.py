"""doc store: resummarise requests and hand-edited summaries (upstream ADR-210)

Revision ID: b5d1e7a3c920
Revises: e7a1c4b9d2f0
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = 'b5d1e7a3c920'
down_revision = 'e7a1c4b9d2f0'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('doc_store_documents') as b:
        b.add_column(sa.Column('redo_requested_at', sa.DateTime(), nullable=True))
        b.add_column(sa.Column('redo_requested_by_id', sa.Integer(), nullable=True))
        b.create_foreign_key('fk_doc_store_documents_redo_by', 'users', ['redo_requested_by_id'], ['id'],
                             ondelete='SET NULL')
    with op.batch_alter_table('doc_store_results') as b:
        b.add_column(sa.Column('edited_by_id', sa.Integer(), nullable=True))
        b.add_column(sa.Column('edited_at', sa.DateTime(), nullable=True))
        b.add_column(sa.Column('edited_from_id', sa.Integer(), nullable=True))
        b.create_foreign_key('fk_doc_store_results_edited_by', 'users', ['edited_by_id'], ['id'],
                             ondelete='SET NULL')
        b.create_foreign_key('fk_doc_store_results_edited_from', 'doc_store_results', ['edited_from_id'],
                             ['id'], ondelete='SET NULL')


def downgrade():
    with op.batch_alter_table('doc_store_results') as b:
        b.drop_constraint('fk_doc_store_results_edited_from', type_='foreignkey')
        b.drop_constraint('fk_doc_store_results_edited_by', type_='foreignkey')
        b.drop_column('edited_from_id')
        b.drop_column('edited_at')
        b.drop_column('edited_by_id')
    with op.batch_alter_table('doc_store_documents') as b:
        b.drop_constraint('fk_doc_store_documents_redo_by', type_='foreignkey')
        b.drop_column('redo_requested_by_id')
        b.drop_column('redo_requested_at')
