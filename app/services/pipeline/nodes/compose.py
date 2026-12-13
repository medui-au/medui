"""ComposeNode — MedUI lays out the finished document around the AI's wording (ADR-224).

Runs after the names are restored. The layout prints what must not come from the AI (targets,
results, medicines, review date) from the affirmed decisions page and the record, and checks the
AI's sentences against what the doctor supplied. No AI is called here.

config keys:
  layout: str — a name in decision_layouts.LAYOUTS
"""
from app.services.pipeline.context import WorkflowContext
from app.services.pipeline.node import PipelineNode


class ComposeNode(PipelineNode):
    node_type = 'compose'

    def execute(self, context: WorkflowContext, config: dict) -> WorkflowContext:
        from app.extensions import db
        from app.models.decisions import DecisionRecord
        from app.services import decision_layouts

        layout = decision_layouts.LAYOUTS.get(config.get('layout') or '')
        if layout is None:
            raise ValueError('This step has no layout chosen.')
        rid = (context.metadata.get('decisions') or {}).get('record_id')
        rec = db.session.get(DecisionRecord, rid) if rid else None
        if rec is None:
            raise ValueError('This layout needs a Decisions step at the start of the workflow.')
        raw = context.results.get('final_output') or ''
        text, checks = layout(rec, raw)
        context.results['ai_output'] = raw
        context.results['final_output'] = text
        context.results['decision_checks'] = checks
        context.results['output_title'] = rec.page.title
        context.log('ComposeNode', f'{config["layout"]}: {sum(not c["ok"] for c in checks)} of {len(checks)} checks to look at')
        return context
