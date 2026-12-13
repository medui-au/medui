"""The Decisions step, doctor's default targets (ADR-224): three new tables, two new columns and one
new targetbasis value. No existing row is changed.

Revision ID: a7c3e9f1b524
Revises: b5d1e7a3c920
Create Date: 2026-12-13 06:46:38.258455

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a7c3e9f1b524'
down_revision = 'b5d1e7a3c920'
branch_labels = None
depends_on = None


def upgrade():
    # PostgreSQL won't add an enum value inside a transaction that uses it, so this commits first.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE targetbasis ADD VALUE IF NOT EXISTS 'doctor_default'")

    op.create_table('decision_pages',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('key', sa.String(length=60), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('definition', sa.JSON(), nullable=False),
    sa.Column('change_note', sa.Text(), nullable=True),
    sa.Column('approved_by_id', sa.Integer(), nullable=True),
    sa.Column('approved_at', sa.DateTime(), nullable=True),
    sa.Column('created_by_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['approved_by_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('key', 'version', name='uq_decision_page_version')
    )
    with op.batch_alter_table('decision_pages', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_decision_pages_key'), ['key'], unique=False)

    op.create_table('decision_records',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('page_id', sa.Integer(), nullable=False),
    sa.Column('pipeline_id', sa.Integer(), nullable=True),
    sa.Column('patient_id', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('completed_json', sa.Text(), nullable=True),
    sa.Column('statement', sa.Text(), nullable=True),
    sa.Column('basis', sa.String(length=20), nullable=True),
    sa.Column('protocol_version_id', sa.Integer(), nullable=True),
    sa.Column('prepared_by_id', sa.Integer(), nullable=False),
    sa.Column('affirmed_by_id', sa.Integer(), nullable=True),
    sa.Column('affirmed_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['affirmed_by_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['page_id'], ['decision_pages.id'], ),
    sa.ForeignKeyConstraint(['pipeline_id'], ['pipelines.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['prepared_by_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['protocol_version_id'], ['protocol_versions.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('decision_records', schema=None) as batch_op:
        batch_op.create_index('ix_decision_records_patient', ['patient_id', 'status', 'affirmed_at'], unique=False)

    op.create_table('doctor_targets',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('measure_id', sa.Integer(), nullable=False),
    sa.Column('option_code', sa.String(length=60), nullable=False),
    sa.Column('practice_label', sa.String(length=200), nullable=False),
    sa.Column('value_text', sa.String(length=300), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('protocol_version_id', sa.Integer(), nullable=True),
    sa.Column('set_at', sa.DateTime(), nullable=False),
    sa.Column('superseded_at', sa.DateTime(), nullable=True),
    sa.Column('superseded_by_id', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['measure_id'], ['protocol_measures.id'], ),
    sa.ForeignKeyConstraint(['protocol_version_id'], ['protocol_versions.id'], ),
    sa.ForeignKeyConstraint(['superseded_by_id'], ['doctor_targets.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('doctor_targets', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_doctor_targets_user_id'), ['user_id'], unique=False)
        batch_op.create_index('uq_doctor_targets_current', ['user_id', 'measure_id', 'option_code'], unique=True, postgresql_where=sa.text('superseded_at IS NULL'))

    with op.batch_alter_table('patient_targets', schema=None) as batch_op:
        batch_op.add_column(sa.Column('decision_record_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_patient_targets_decision_record', 'decision_records', ['decision_record_id'], ['id'])

    with op.batch_alter_table('pipeline_runs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('decision_record_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_pipeline_runs_decision_record_id'), ['decision_record_id'], unique=False)
        batch_op.create_foreign_key('fk_pipeline_runs_decision_record', 'decision_records', ['decision_record_id'], ['id'])



def downgrade():
    # PostgreSQL can't drop an enum value: 'doctor_default' stays on the type, unused.
    with op.batch_alter_table('pipeline_runs', schema=None) as batch_op:
        batch_op.drop_constraint('fk_pipeline_runs_decision_record', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_pipeline_runs_decision_record_id'))
        batch_op.drop_column('decision_record_id')

    with op.batch_alter_table('patient_targets', schema=None) as batch_op:
        batch_op.drop_constraint('fk_patient_targets_decision_record', type_='foreignkey')
        batch_op.drop_column('decision_record_id')

    with op.batch_alter_table('doctor_targets', schema=None) as batch_op:
        batch_op.drop_index('uq_doctor_targets_current', postgresql_where=sa.text('superseded_at IS NULL'))
        batch_op.drop_index(batch_op.f('ix_doctor_targets_user_id'))

    op.drop_table('doctor_targets')
    with op.batch_alter_table('decision_records', schema=None) as batch_op:
        batch_op.drop_index('ix_decision_records_patient')

    op.drop_table('decision_records')
    with op.batch_alter_table('decision_pages', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_decision_pages_key'))

    op.drop_table('decision_pages')
