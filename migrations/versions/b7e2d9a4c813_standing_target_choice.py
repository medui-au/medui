"""Which of the doctor's own standing choices a patient's target came from (ADR-285).

Empty where the doctor chose it on the day, and for every target set before this.

Revision ID: b7e2d9a4c813
Revises: f6a2d8c1e593
Create Date: 2026-12-27
"""
import sqlalchemy as sa
from alembic import op

revision = 'b7e2d9a4c813'
down_revision = 'f6a2d8c1e593'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('patient_targets', sa.Column('doctor_target_id', sa.Integer(), nullable=True))
    op.create_foreign_key('patient_targets_doctor_target_id_fkey', 'patient_targets', 'doctor_targets', ['doctor_target_id'], ['id'])


def downgrade():
    op.drop_constraint('patient_targets_doctor_target_id_fkey', 'patient_targets', type_='foreignkey')
    op.drop_column('patient_targets', 'doctor_target_id')
