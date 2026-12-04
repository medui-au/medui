"""The document store (ADR-193)

New tables only: doc_store_documents, doc_store_texts, doc_store_results, doc_store_queue. No other
table is changed, and nothing reads or writes them while DOCUMENT_STORE_ENABLED is off. The text
and result columns are EncryptedText (Fernet ciphertext in a text column), as in the GPCCMP and care plan
tables.

Revision ID: 9b48e70197d8
Revises: e1f4a7c3b9d2
Create Date: 2026-11-29 08:23:59
"""
from alembic import op
import sqlalchemy as sa
import app.utils.encrypted_type


# revision identifiers, used by Alembic.
revision = '9b48e70197d8'
down_revision = 'e1f4a7c3b9d2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('doc_store_documents',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('bp_id', sa.BigInteger(), nullable=False),
    sa.Column('patient_id', sa.Integer(), nullable=False),
    sa.Column('doc_date', sa.Date(), nullable=True),
    sa.Column('content_size', sa.Integer(), nullable=True),
    sa.Column('content_hash', sa.String(length=64), nullable=True),
    sa.Column('format', sa.String(length=20), nullable=True),
    sa.Column('pages', sa.Integer(), nullable=True),
    sa.Column('extract_method', sa.String(length=20), nullable=True),
    sa.Column('ocr_version', sa.String(length=40), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('filter_action', sa.String(length=10), nullable=True),
    sa.Column('filter_version', sa.String(length=20), nullable=True),
    sa.Column('chars', sa.Integer(), nullable=True),
    sa.Column('extracted_at', sa.DateTime(), nullable=True),
    sa.Column('extract_ms', sa.Integer(), nullable=True),
    sa.Column('text_removed_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('source', 'bp_id', name='uq_doc_store_document')
    )
    with op.batch_alter_table('doc_store_documents', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_doc_store_documents_content_hash'), ['content_hash'], unique=False)
        batch_op.create_index(batch_op.f('ix_doc_store_documents_doc_date'), ['doc_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_doc_store_documents_patient_id'), ['patient_id'], unique=False)

    op.create_table('doc_store_queue',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('bp_id', sa.BigInteger(), nullable=False),
    sa.Column('patient_id', sa.Integer(), nullable=False),
    sa.Column('reason', sa.String(length=20), nullable=False),
    sa.Column('priority', sa.SmallInteger(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('attempts', sa.SmallInteger(), nullable=False),
    sa.Column('last_error', sa.String(length=300), nullable=True),
    sa.Column('next_attempt_at', sa.DateTime(), nullable=True),
    sa.Column('lease_until', sa.DateTime(), nullable=True),
    sa.Column('leased_by', sa.String(length=80), nullable=True),
    sa.Column('requested_by_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['requested_by_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('source', 'bp_id', name='uq_doc_store_queue')
    )
    with op.batch_alter_table('doc_store_queue', schema=None) as batch_op:
        batch_op.create_index('ix_doc_store_queue_next', ['status', 'priority', 'next_attempt_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_doc_store_queue_patient_id'), ['patient_id'], unique=False)

    op.create_table('doc_store_texts',
    sa.Column('document_id', sa.Integer(), nullable=False),
    sa.Column('text', app.utils.encrypted_type.EncryptedText(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['document_id'], ['doc_store_documents.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('document_id')
    )
    op.create_table('doc_store_results',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('document_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=30), nullable=False),
    sa.Column('pipeline_id', sa.Integer(), nullable=True),
    sa.Column('prompt_version', sa.String(length=40), nullable=True),
    sa.Column('model', sa.String(length=200), nullable=True),
    sa.Column('schema_version', sa.Integer(), nullable=True),
    sa.Column('text_hash', sa.String(length=64), nullable=True),
    sa.Column('result', app.utils.encrypted_type.EncryptedText(), nullable=True),
    sa.Column('clinical_score', sa.SmallInteger(), nullable=True),
    sa.Column('administrative', sa.Boolean(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('run_ms', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['document_id'], ['doc_store_documents.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['pipeline_id'], ['pipelines.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('doc_store_results', schema=None) as batch_op:
        batch_op.create_index('ix_doc_store_results_doc_kind', ['document_id', 'kind'], unique=False)



def downgrade():
    with op.batch_alter_table('doc_store_results', schema=None) as batch_op:
        batch_op.drop_index('ix_doc_store_results_doc_kind')

    op.drop_table('doc_store_results')
    op.drop_table('doc_store_texts')
    with op.batch_alter_table('doc_store_queue', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_doc_store_queue_patient_id'))
        batch_op.drop_index('ix_doc_store_queue_next')

    op.drop_table('doc_store_queue')
    with op.batch_alter_table('doc_store_documents', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_doc_store_documents_patient_id'))
        batch_op.drop_index(batch_op.f('ix_doc_store_documents_doc_date'))
        batch_op.drop_index(batch_op.f('ix_doc_store_documents_content_hash'))

    op.drop_table('doc_store_documents')
