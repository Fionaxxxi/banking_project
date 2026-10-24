"""Read-only final live profile and immutable original preservation evidence."""
import hashlib,json,os,sys,time,urllib.request,importlib.metadata
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/p) for p in ('agent','data-pipeline','toolset','data-persistence')]
from agent.knowledge.runtime import catalog
def sha(data):return hashlib.sha256(data).hexdigest()
def main():
    assert os.getenv('KNOWLEDGE_PARSE_V2_ENABLED')=='true'
    keys=['LLM_MODEL','RESEARCH_MODEL','QUERY_PREPARATION_MODEL','ANSWER_FAST_MODEL','ANSWER_COMPLETENESS_MODEL','KNOWLEDGE_V2_ENABLED','KNOWLEDGE_CATALOG_REQUIRED','KNOWLEDGE_PARSE_V2_ENABLED','KNOWLEDGE_OCR_TESSDATA','VISION_MODEL','KNOWLEDGE_MULTIMODAL_ENABLED','LLM_ENABLE_THINKING','KNOWLEDGE_WIKI_BUILD_ENABLED']
    environment={k:os.getenv(k) for k in keys};assert all(environment[k]=='qwen3.7-max' for k in keys[:5])
    assert environment['KNOWLEDGE_WIKI_BUILD_ENABLED']=='true'
    source=json.loads((ROOT/'datasets/finance_en_v1/manifest.json').read_text())['records'];assert len(source)==29
    cat=catalog();originals=[]
    for item in source:
        with cat.transaction() as cur:
            cur.execute("SELECT v.content_hash,v.object_key,d.active_version FROM knowledge_documents d JOIN knowledge_versions v ON v.tenant_id=d.tenant_id AND v.doc_id=d.doc_id AND v.version=d.active_version WHERE d.tenant_id='default' AND d.doc_id=%s AND d.status='active' AND v.status='active'",(item['id'],));row=cur.fetchone()
        assert row and row['content_hash']==item['sha256'] and sha(cat.objects.get_bytes(row['object_key']))==item['sha256']
        originals.append(dict(document_id=item['id'],content_hash=row['content_hash'],active_version=row['active_version']))
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(90):
        try:
            with opener.open('http://127.0.0.1:8000/ready',timeout=2) as r:ready=r.status
            if ready==200:break
        except OSError:pass
        time.sleep(1)
    else:raise RuntimeError('Restored M3 not ready')
    with opener.open('http://web:3000/personal-library',timeout=10) as r:web=r.status
    code={}
    for folder in ('agent/agent','toolset/tool_layer','toolset/retrieval','data-pipeline/parsing','data-pipeline/parsers','data-pipeline/pipeline'):
        for p in sorted((ROOT/folder).rglob('*.py')):code[p.relative_to(ROOT).as_posix()]=sha(p.read_bytes())
    for name in ('agent/app.py','deploy/postgres/006_wiki.sql','deploy/docker-compose.m4.yml','deploy/start-bank-agent.ps1'):
        code[name]=sha((ROOT/name).read_bytes())
    dependencies={name:importlib.metadata.version(name) for name in ('PyMuPDF','Pillow','openpyxl','python-docx','pydantic')}
    result=dict(ready_status=ready,web_status=web,environment=environment,dependency_versions=dependencies,original_documents_preserved=len(originals),originals=originals,code_sha256=code,ocr_model_sha256=sha(Path('/models/tessdata/eng.traineddata').read_bytes()))
    (ROOT/'datasets/m4_acceptance/final-runtime.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(dict(ready=ready,web=web,preserved=len(originals))))
if __name__=='__main__':main()
