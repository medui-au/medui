"""Sign-in security (ADR-256..258): two-step sign-in for the local administrator (five `users` columns
and `user_recovery_codes`), and the login guard's record of sign-in attempts (`login_attempts`).

Revision ID: a8c3e5f7b104
Revises: e2f6b9c3a741
Create Date: 2026-12-21 21:00:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a8c3e5f7b104'
down_revision = 'e2f6b9c3a741'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('two_step_secret', sa.String(400)))
    op.add_column('users', sa.Column('two_step_on_at', sa.DateTime()))
    op.add_column('users', sa.Column('two_step_last_step', sa.BigInteger()))
    op.add_column('users', sa.Column('two_step_fails', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('users', sa.Column('two_step_locked_to', sa.DateTime()))
    op.create_table(
        'user_recovery_codes',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('code_hash', sa.String(64), nullable=False),
        sa.Column('used_at', sa.DateTime()),
        sa.Column('created_at', sa.DateTime()),
    )
    op.create_index('ix_user_recovery_codes_user_id', 'user_recovery_codes', ['user_id'])
    op.create_table(
        'login_attempts',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('at', sa.DateTime(), nullable=False),
        sa.Column('username', sa.String(80), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('address', sa.String(45), nullable=False),
        sa.Column('ok', sa.Boolean(), nullable=False),
        sa.Column('step', sa.String(12), nullable=False),
    )
    op.create_index('ix_login_attempts_at', 'login_attempts', ['at'])
    op.create_index('ix_login_attempts_username', 'login_attempts', ['username'])
    op.create_index('ix_login_attempts_address', 'login_attempts', ['address'])


def downgrade():
    op.drop_table('login_attempts')
    op.drop_index('ix_user_recovery_codes_user_id', table_name='user_recovery_codes')
    op.drop_table('user_recovery_codes')
    for col in ('two_step_locked_to', 'two_step_fails', 'two_step_last_step', 'two_step_on_at',
                'two_step_secret'):
        op.drop_column('users', col)
