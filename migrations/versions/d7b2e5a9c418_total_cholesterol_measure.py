"""Total cholesterol as a protocol measure (ADR-246). One row, only where a practice already has its measures
and doesn't have this one; it has no target until the practice adds one. No target, token or version is changed.

Revision ID: d7b2e5a9c418
Revises: c4d8a1f6e237
Create Date: 2026-12-19 15:00:00

"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'd7b2e5a9c418'
down_revision = 'c4d8a1f6e237'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        INSERT INTO protocol_measures (key, label, unit, token_key, scope, display_order, active, created_at)
        SELECT 'cholesterol_total', 'Total cholesterol', 'mmol/L', 'cholesterol_total', 'protocol', 25, true, now()
        WHERE EXISTS (SELECT 1 FROM protocol_measures)
          AND NOT EXISTS (SELECT 1 FROM protocol_measures WHERE key = 'cholesterol_total')""")


def downgrade():
    # Kept if a target, for the practice, a doctor or a patient, already uses it.
    op.execute("""
        DELETE FROM protocol_measures m WHERE m.key = 'cholesterol_total'
          AND NOT EXISTS (SELECT 1 FROM protocol_options o WHERE o.measure_id = m.id)
          AND NOT EXISTS (SELECT 1 FROM doctor_targets d WHERE d.measure_id = m.id)
          AND NOT EXISTS (SELECT 1 FROM patient_targets p WHERE p.measure_id = m.id)""")
