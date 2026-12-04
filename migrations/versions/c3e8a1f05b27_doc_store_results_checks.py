"""Document store phase 2: checks and kept replies on enrichment results

Two nullable columns on doc_store_results, nothing else:
  checks     JSON counts from the reply checks (doc_store_enrichment), never text
  raw_reply  the model's reply, EncryptedText, kept only for failed or withheld results (plan D5)

Revision ID: c3e8a1f05b27
Revises: 9b48e70197d8
Create Date: 2026-12-01 22:30:00
"""
from alembic import op
import sqlalchemy as sa
import app.utils.encrypted_type


# revision identifiers, used by Alembic.
revision = 'c3e8a1f05b27'
down_revision = '9b48e70197d8'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('doc_store_results', schema=None) as batch_op:
        batch_op.add_column(sa.Column('checks', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('raw_reply', app.utils.encrypted_type.EncryptedText(), nullable=True))


def downgrade():
    with op.batch_alter_table('doc_store_results', schema=None) as batch_op:
        batch_op.drop_column('raw_reply')
        batch_op.drop_column('checks')
