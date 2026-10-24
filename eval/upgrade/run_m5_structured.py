import json,time,sys
from io import BytesIO
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text(encoding='utf-8').split('\ntry:\n',1)[0],'m5-structured-http','exec'))
from openpyxl import Workbook
from agent.research.agent_loop import ResearchTaskAgent
from agent.research.schemas import ResearchJob,ResearchRequest,ResearchTask
from agent.evidence.store import EvidenceStore
from agent.knowledge.runtime import current_manifest
from agent.tools.registry import ToolRegistryAdapter
from agent.tools.executor import ToolExecutor
from toolset.tool_layer.registry import ToolRegistry
out=ROOT/'datasets/m5_acceptance';d=json.loads((out/'live.json').read_text(encoding='utf-8'));run=d['run_id'];kb=d['scopes']['personal']['kb'];checks=[]
def mark(n,ok):checks.append(dict(name=n,passed=bool(ok)));assert ok,n
w=Workbook();sheet=w.active;sheet.title='Income';sheet.append(['Metric','2024 USD million','2025 USD million']);sheet.append(['Revenue',100,125]);buf=BytesIO();w.save(buf)
doc=expect('structured-sheet-upload',upload(kb,'m5-structured-sheet',buf.getvalue(),filename='m5-income.xlsx'),202);wait_job(doc['job_id'])
source=expect('structured-sheet-current',call('alice','/knowledge/documents/'+doc['document_id']),200)['source']
ctx=AccessContext(user_id=run+'-alice',tenant_id='default',permissions={'*'});current_access_context.set(ctx);current_manifest.set({'sources':[source],'expires_at_ms':int(time.time()*1000)+60000})
executor=ToolExecutor(ToolRegistryAdapter(ToolRegistry()),access_context=ctx)
cells=executor.execute(tool_call_id='cells',tool_name='query_table_cells',arguments={'document_id':doc['document_id'],'metric':'Revenue'},trace_id=run+'-structured')
mark('structured-cells-stay-typed',cells.success and len(cells.structured_evidence)==2 and not cells.evidence)
ids=[c['evidence_id'] for c in sorted(cells.data['candidates'],key=lambda c:c['period'])]
calc=executor.execute(tool_call_id='calc',tool_name='calculate_from_evidence',arguments={'operation':'percent_change','evidence_ids':ids},trace_id=run+'-structured')
mark('structured-exact-growth',calc.success and calc.data['result']=='25.00' and not calc.data['citation_authority'])
app=ResearchTaskAgent(EvidenceStore());job=ResearchJob(research_id=run+'-structured',request=ResearchRequest(query='Calculate growth'));task=ResearchTask(task_id='t',question='Calculate growth')
original_ids=app._persist_result(job,task,'query_table_cells',cells);derived_ids=app._persist_result(job,task,'calculate_from_evidence',calc)
mark('research-original-derived-separated',len(original_ids)==2 and len(derived_ids)==1 and all(job.evidence_payloads[i]['source_type']=='document' for i in original_ids) and job.evidence_payloads[derived_ids[0]]['source_type']=='derived')
mark('calculation-leaf-closure-retained',job.evidence_payloads[derived_ids[0]]['metadata']['dependencies']==[source])
read=executor.execute(tool_call_id='read',tool_name='get_document',arguments={'doc_id':doc['document_id']},trace_id=run+'-structured')
mark('document-read-preserves-server-source',read.success and bool(read.evidence) and read.evidence[0].source.document_version_id==source['document_version_id'])
(out/'structured.json').write_text(json.dumps(dict(checks=checks,document=doc,source=source,calculation=calc.data),indent=2),encoding='utf-8')
print(json.dumps({'checks':len(checks),'passed':all(c['passed'] for c in checks)}))
