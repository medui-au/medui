"""Starter protocol (ADR-282): which sections of a draft the practice has accepted. Empty for the practice's own versions.

Revision ID: f6a2d8c1e593
Revises: a8c3e5f7b104
Create Date: 2026-12-27 12:00:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f6a2d8c1e593'
down_revision = 'a8c3e5f7b104'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('protocol_versions', sa.Column('sections_read', sa.JSON(none_as_null=True), nullable=True))


def downgrade():
    op.drop_column('protocol_versions', 'sections_read')
