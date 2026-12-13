"""DecisionsNode — the doctor's decisions come before everything else (ADR-224).

The page itself is completed before the run starts (decision_page_service); a run never waits for
it. This step checks, on the server, that an affirmed page for this patient, workflow and user is
there, and stops the run if not. It is always the first step. The answers reach the AI only
through the 'decisions' data block, redacted by DataAssemblyNode like all patient data.

config keys:
  page_key: str — which decisions page this workflow opens
"""
from app.services.pipeline.context import WorkflowContext
from app.services.pipeline.node import PipelineNode


class DecisionsNode(PipelineNode):
    node_type = 'decisions'

    def execute(self, context: WorkflowContext, config: dict) -> WorkflowContext:
        from app.extensions import db
        from app.models.pipeline import Pipeline, PipelineRun
        from app.services import decision_page_service as pages

        meta = context.metadata
        pipeline = db.session.get(Pipeline, meta.get('pipeline_id'))
        rec = pages.check_for_run(meta.get('decision_record_id'), pipeline, context.patient_id, meta.get('user_id'))
        run = db.session.get(PipelineRun, meta.get('run_db_id'))
        if run is not None:
            run.decision_record_id = rec.id
            db.session.commit()
        # The page is the request: nothing typed elsewhere may add to it or replace the prompt.
        for key in ('user_prompt', 'user_instruction', 'search'):
            context.input.pop(key, None)
        meta['decisions'] = {'record_id': rec.id, 'page': rec.page.key, 'version': rec.page.version}
        context.log('DecisionsNode', f'decisions page {rec.page.key} v{rec.page.version}, record {rec.id}')
        return context
