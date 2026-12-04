"""App Monitor: date indexes for the Documents status (ADR-197)

Two indexes, nothing else: the App Monitor counts documents read and summarised over the last day,
week, month and year, and the store can grow to hundreds of thousands of rows.

Revision ID: e7a1c4b9d2f0
Revises: d4f2b6a91c38
Create Date: 2026-12-04 07:00:00
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'e7a1c4b9d2f0'
down_revision = 'd4f2b6a91c38'
branch_labels = None
depends_on = None


def upgrade():
    op.create_index('ix_doc_store_documents_extracted_at', 'doc_store_documents', ['extracted_at'])
    op.create_index('ix_doc_store_results_created_at', 'doc_store_results', ['created_at'])


def downgrade():
    op.drop_index('ix_doc_store_results_created_at', table_name='doc_store_results')
    op.drop_index('ix_doc_store_documents_extracted_at', table_name='doc_store_documents')
