"""GPCCMP v1 and v2 (ADR-249): shorter names for the two care plan workflows, their prompts and their pages'
headings. Only rows that still have the name MedUI gave them, and only where the new name is free. No prompt
text, step, model or setting is changed.

Revision ID: e2f6b9c3a741
Revises: d7b2e5a9c418
Create Date: 2026-12-19 20:00:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e2f6b9c3a741'
down_revision = 'd7b2e5a9c418'
branch_labels = None
depends_on = None

# table, column, name before, name after
NAMES = [
    ('pipelines', 'GP Chronic Condition Management Plan', 'GPCCMP v1'),
    ('user_prompts', 'GPCCMP One-Page Plan', 'GPCCMP v1'),
    ('system_prompts', 'GPCCMP One-Page Plan (wording only)', 'GPCCMP v1'),
    ('pipelines', 'testGPCCMP', 'GPCCMP v2'),
    ('user_prompts', 'testGPCCMP', 'GPCCMP v2'),
    ('system_prompts', 'testGPCCMP', 'GPCCMP v2'),
]
TITLES = [
    ('gpccmp_targets', 'GP Chronic Condition Management Plan', 'GP Chronic Condition Management Plan (GPCCMP v1)'),
    ('test_gpccmp', 'GP Chronic Condition Management Plan (test)', 'GP Chronic Condition Management Plan (GPCCMP v2)'),
]


def rename(bind, names, titles):
    for table, old, new in names:
        done = bind.execute(sa.text(f'UPDATE {table} SET name = :new WHERE name = :old '
                                    f'AND NOT EXISTS (SELECT 1 FROM {table} t WHERE t.name = :new)'), {'old': old, 'new': new})
        if table == 'system_prompts' and done.rowcount:     # found by name, by user prompts and by steps that override it
            bind.execute(sa.text('UPDATE user_prompts SET system_prompt_name = :new WHERE system_prompt_name = :old'),
                         {'old': old, 'new': new})
            bind.execute(sa.text("UPDATE pipeline_steps SET config_json = jsonb_set(config_json::jsonb, '{system_prompt_name}', "
                                 "to_jsonb(CAST(:new AS text)))::text WHERE config_json LIKE '%system_prompt_name%' "
                                 "AND config_json::jsonb ->> 'system_prompt_name' = :old"), {'old': old, 'new': new})
    for key, old, new in titles:
        bind.execute(sa.text('UPDATE decision_pages SET title = :new WHERE key = :key AND title = :old'),
                     {'key': key, 'old': old, 'new': new})


def upgrade():
    rename(op.get_bind(), NAMES, TITLES)


def downgrade():
    rename(op.get_bind(), [(t, new, old) for t, old, new in NAMES], [(k, new, old) for k, old, new in TITLES])
