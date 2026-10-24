"""Resolve exact native/reviewed cell identities before deterministic calculation."""
import re
from uuid import uuid4
from fastapi import HTTPException
from agent.knowledge.catalog import canonical,digest
from agent.knowledge import m3_store
from agent.knowledge.arithmetic import unit_from_context,calculate,CalculationError


def query_cells(cat,ctx,did,request):
    data,source=m3_store.projection(cat,ctx,did)
    parsed=data.get('metadata',{}).get('parse_result_v2')
    if not parsed:raise HTTPException(409,'m2_cell_projection_required')
    candidates=[];excluded=[]
    for table in parsed['tables']:
        if request.table_id and request.table_id!=table['table_id']:continue
        if table['acceptance']!='accepted':excluded.append(dict(table_id=table['table_id'],reason='table_not_accepted'));continue
        for cell in table['cells']:
            if cell['row_index']<table['header_row_count'] or cell['column_index']==0:continue
            metric=' / '.join(cell['row_header_path'])
            if request.metric.casefold() not in metric.casefold():continue
            header=' / '.join(cell['column_header_path']);meta=table['financial_metadata']
            periods=re.findall(r'\b(?:19|20)\d{2}\b',header)
            period=meta.get('period') or (periods[0] if len(set(periods))==1 else None)
            if request.period and request.period!=period:continue
            if request.entity and request.entity!=meta.get('entity'):continue
            if cell['normalized_value'] is None or cell['value_type'] not in {'number','percent'}:continue
            context=' '.join([header,table.get('caption') or '',*table.get('units',[])])
            evidence_id='ce-'+digest(canonical([ctx.tenant_id,ctx.user_id,source,cell['cell_id']]))
            payload=dict(evidence_id=evidence_id,evidence_kind='table_cell',quality_status='accepted',citation_authority=True,document_id=did,document_version_id=source['document_version_id'],table_id=table['table_id'],cell_id=cell['cell_id'],source_ref=cell['source_ref'],raw_text=cell['raw_text'],normalized_value=cell['normalized_value'],metric=metric,period=period,entity=meta.get('entity'),unit=unit_from_context(context,cell['value_type']),accounting_basis=meta.get('accounting_basis'),consolidation_scope=meta.get('consolidation_scope'),row_header_path=cell['row_header_path'],column_header_path=cell['column_header_path'],source_regions=[cell['region']] if cell.get('region') else table['regions'],source=source)
            candidates.append(payload)
    total=len(candidates);candidates=candidates[:request.limit]
    # A revoked receipt is permanently invalid. Reauthorization creates a new
    # evidence identity while preserving the immutable native cell_id.
    with cat.transaction() as cur:
        cur.execute('SELECT m.artifact_id,m.state,a.status FROM knowledge_m3_artifacts m LEFT JOIN knowledge_artifacts a USING(tenant_id,artifact_id) WHERE m.tenant_id=%s AND m.artifact_id=ANY(%s)',(ctx.tenant_id,[c['evidence_id'] for c in candidates]))
        previous={r['artifact_id']:r for r in cur.fetchall()}
    for item in candidates:
        old=previous.get(item['evidence_id'])
        if old and (old['state']=='deleted' or old['status']=='stale'):
            item['evidence_id']='ce-'+digest(canonical([item['evidence_id'],uuid4().hex]))
        m3_store.persist(cat,ctx,item['evidence_id'],'table_cell',[source],item)
    cat.validate_sources(ctx,[source])
    return dict(status='resolved' if total==1 else 'ambiguous' if total>1 else 'missing',candidates=candidates,total_candidates=total,truncated=total>len(candidates),excluded_tables=excluded,missing=[] if total else ['matching_accepted_numeric_cell'],source=source)


def calculate_cells(cat,ctx,request):
    operands=[];sources={}
    for eid in request.evidence_ids:
        item,leaves=m3_store.load(cat,ctx,eid);operands.append(item)
        for source in leaves:sources[source['document_version_id']]=source
    try:result=calculate(request,operands)
    except CalculationError as exc:raise HTTPException(422,str(exc)) from exc
    sources=list(sources.values());cat.validate_sources(ctx,sources)
    identity='calc-'+digest(canonical([ctx.tenant_id,ctx.user_id,request.model_dump(),[o['evidence_id'] for o in operands]]))
    result.update(evidence_id=identity,dependencies_complete=True,sources=sources)
    return m3_store.persist(cat,ctx,identity,'calculation',sources,result)
