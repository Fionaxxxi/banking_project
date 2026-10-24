"""Final deployed profile, original byte integrity and measured-source fingerprints."""
import hashlib,json,os,sys,urllib.request,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),*[str(ROOT/f) for f in ('agent','toolset','data-pipeline','data-persistence')]]
from agent.knowledge.runtime import catalog
from toolset.tool_layer.registry import ToolRegistry
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
keys=['LLM_MODEL','RESEARCH_MODEL','VISION_MODEL','LLM_ENABLE_THINKING','KNOWLEDGE_WIKI_BUILD_ENABLED',
      'QUERY_PREPARATION_MODEL','ANSWER_FAST_MODEL','ANSWER_COMPLETENESS_MODEL','WIKI_LLM_ENABLE_THINKING','WIKI_LLM_TIMEOUT_SECONDS',
      'KNOWLEDGE_V2_ENABLED','KNOWLEDGE_CATALOG_REQUIRED','KNOWLEDGE_WIKI_ENTERPRISE_ONLINE','KNOWLEDGE_WIKI_PERSONAL_ONLINE','KNOWLEDGE_MEMORY_V5_ENABLED','KNOWLEDGE_RESEARCH_V5_ENABLED']
environment={k:os.getenv(k) for k in keys}
cat=catalog();originals=[]
for item in json.loads((ROOT/'datasets/finance_en_v1/manifest.json').read_text(encoding='utf-8'))['records']:
    with cat.transaction() as cur:
        row=cur.execute("SELECT v.content_hash,v.object_key,d.active_version FROM knowledge_documents d JOIN knowledge_versions v ON v.tenant_id=d.tenant_id AND v.doc_id=d.doc_id AND v.version=d.active_version WHERE d.tenant_id='default' AND d.doc_id=%s AND d.status='active' AND v.status='active'",(item['id'],)).fetchone()
    assert row and row['content_hash']==item['sha256'] and hashlib.sha256(cat.objects.get_bytes(row['object_key'])).hexdigest()==item['sha256']
    originals.append({'document_id':item['id'],'content_hash':item['sha256'],'active_version':row['active_version']})
with cat.transaction() as cur:
    active=cur.execute("SELECT count(*) AS n FROM knowledge_documents WHERE tenant_id='default' AND status='active'").fetchone()['n']
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
for _ in range(60):
    try:
        response=opener.open('http://127.0.0.1:8000/ready',timeout=2);ready=response.status
        if ready==200 and json.load(response)['status']=='ready':break
    except OSError:pass
    time.sleep(1)
web=opener.open('http://web:3000/wiki',timeout=10).status
files=[]
for folder in ('agent/agent','toolset/tool_layer','toolset/retrieval','data-pipeline/parsing','data-pipeline/parsers','data-pipeline/pipeline'):
    files.extend(p for p in (ROOT/folder).rglob('*') if p.is_file() and p.suffix in {'.py','.ts','.vue','.css'})
files.extend(ROOT/p for p in ['agent/app.py','deploy/postgres/007_online_governance.sql','deploy/docker-compose.m3.yml','deploy/docker-compose.m5.yml','deploy/docker-compose.m6.yml','deploy/set-m6-profile.ps1','deploy/start-bank-agent.ps1'] if (ROOT/p).is_file())
result=dict(environment=environment,ready_status=ready,web_status=web,original_documents_preserved=len(originals),active_documents=active,originals=originals,
    tools=sorted(t.name for t in ToolRegistry().get_all_tools()),code_sha256={p.relative_to(ROOT).as_posix():sha(p) for p in sorted(files)})
(ROOT/'datasets/m6_acceptance/final-runtime.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps({'ready':ready,'web':web,'preserved':len(originals),'active':active}))

