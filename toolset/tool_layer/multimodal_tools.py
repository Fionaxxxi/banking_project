"""M3 tools resolve authority from the active server manifest, never arguments."""
from .base_tool import BaseTool


class MultimodalTool(BaseTool):
    def __init__(self,name,description,model,document=False):
        self._name=name;self._description=description;self.model=model;self.document=document
    @property
    def name(self):return self._name
    @property
    def description(self):return self._description
    @property
    def parameters(self):
        schema=self.model.model_json_schema()
        if self.document:
            schema['properties']['document_id']={'type':'string','minLength':1}
            schema.setdefault('required',[]).append('document_id')
        return schema
    def execute(self,**arguments):
        from fastapi import HTTPException
        from agent.authz.context import current_access_context
        from agent.knowledge.runtime import current_manifest,check,catalog
        from agent.knowledge import cell_service,vision_service,m3_store
        manifest=current_manifest.get()
        if manifest is None:raise HTTPException(409,'authorized_manifest_required')
        check();ctx=current_access_context.get();cat=catalog()
        did=arguments.pop('document_id',None)
        selected={s['document_version_id'] for s in manifest['sources']}
        if did and not any(s['document_id']==did for s in manifest['sources']):raise HTTPException(404,'source_not_found')
        body=self.model.model_validate(arguments)
        if self.name=='query_table_cells':result=cell_service.query_cells(cat,ctx,did,body)
        elif self.name=='inspect_document_region':result=vision_service.submit(cat,ctx,did,body)
        else:
            for eid in body.evidence_ids:
                _,leaves=m3_store.load(cat,ctx,eid)
                if not {s['document_version_id'] for s in leaves}<=selected:raise HTTPException(404,'operand_outside_manifest')
            result=cell_service.calculate_cells(cat,ctx,body)
        check();return result


def build_multimodal_tools():
    from agent.knowledge.multimodal_contracts import CellQuery,InspectRequest,CalculationRequest
    return [
        MultimodalTool('query_table_cells','Find accepted numeric cells in an explicitly selected document; returns all matching candidates with ambiguity, periods, units and original locations. Never infer a missing unit.',CellQuery,True),
        MultimodalTool('calculate_from_evidence','Calculate only from server-issued accepted cell evidence IDs in the current manifest. Never use model-created numeric operands. Returns Decimal result and complete original dependencies.',CalculationRequest),
        MultimodalTool('inspect_document_region','Queue visual interpretation ONLY when the user explicitly requests image/chart/region analysis. Requires separate library remote consent. Never use for ordinary text questions. Output is derived and needs review, never authoritative numeric evidence.',InspectRequest,True),
    ]
