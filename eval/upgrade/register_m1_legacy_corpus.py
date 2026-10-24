"""Explicit verified enterprise import; never classify old uploads from owner alone."""
import json,os,sys,hashlib
from pathlib import Path
from uuid import uuid5,NAMESPACE_URL
ROOT=Path(__file__).resolve().parents[2]
for folder in ('agent','toolset','data-persistence','data-pipeline'):sys.path.insert(0,str(ROOT/folder))
from agent.knowledge.catalog import Catalog,canonical,digest
from agent.platform_bootstrap import apply_platform_schema
from storage.object_store import get_object_store
from storage.document_store import DOCS_DIR
import mimetypes

apply_platform_schema(os.environ['DATABASE_URL'])
base=ROOT/'datasets/finance_en_v1';rows=json.loads((base/'manifest.json').read_text())['records']
assert len(rows)==29
cat=Catalog(os.environ['DATABASE_URL'],get_object_store());records=[]
from agent.knowledge.index import embedding_fingerprint
embedding_digest=embedding_fingerprint()
for row in rows:
    content=(ROOT/row['path']).read_bytes();assert digest(content)==row['sha256']
    published=Path(DOCS_DIR)/(row['id']+'.json');prepared=base/'repairs/native_preservation_v2/prepared'/published.name
    assert digest(published.read_bytes())==digest(prepared.read_bytes())
    projection=json.loads(published.read_text());pdata=canonical(projection);ph=digest(pdata)
    vid='dv-'+uuid5(NAMESPACE_URL,'verified-corpus:'+row['id']+':'+row['sha256']).hex
    key=f'knowledge/verified-enterprise/default/{vid}/source/{Path(row["path"]).name}'
    pkey=f'knowledge/verified-enterprise/default/{vid}/projection/{ph}.json'
    mime=mimetypes.guess_type(row['path'])[0] or 'application/octet-stream'
    cat.objects.put_bytes(key,content,mime);cat.objects.put_bytes(pkey,pdata,'application/json')
    with cat.transaction() as cur:
        cur.execute("SELECT active_version FROM documents WHERE tenant_id='default' AND doc_id=%s AND deleted_at IS NULL FOR UPDATE",(row['id'],));legacy=cur.fetchone();assert legacy
        cur.execute("SELECT 1 FROM document_acl WHERE tenant_id='default' AND doc_id=%s AND subject_type='all'",(row['id'],));assert cur.fetchone(),'Only explicitly public benchmark originals are imported by this migration'
        cur.execute("INSERT INTO knowledge_bases(tenant_id,kb_id,scope,owner_id,name) VALUES('default','enterprise-default','enterprise','corpus-registration','Enterprise financial sources') ON CONFLICT DO NOTHING")
        cur.execute("INSERT INTO knowledge_documents(tenant_id,doc_id,kb_id,title,active_version,next_version,legacy,legacy_source_version) VALUES('default',%s,'enterprise-default',%s,1,2,TRUE,%s) ON CONFLICT DO NOTHING",(row['id'],projection['title'],legacy['active_version']))
        cur.execute("INSERT INTO knowledge_versions(tenant_id,doc_id,version,version_id,expected_version,status,content_hash,filename,mime_type,size_bytes,object_key,projection_key,projection_hash,parse_run_id,collection_name,embedding_model,dimension,manifest_id,chunk_count) VALUES('default',%s,1,%s,0,'active',%s,%s,%s,%s,%s,%s,%s,%s,'doc_chunks',%s,384,%s,%s) ON CONFLICT DO NOTHING",(row['id'],vid,row['sha256'],Path(row['path']).name,mime,len(content),key,pkey,ph,'legacy-parse-'+ph[:24],os.environ['LOCAL_EMBEDDING_MODEL_PATH'],'legacy-'+ph[:32],len(projection['chunks'])))
        cur.execute('UPDATE knowledge_versions SET embedding_fingerprint=%s WHERE version_id=%s',(embedding_digest,vid))
        cur.execute('SELECT content_hash,projection_hash FROM knowledge_versions WHERE version_id=%s',(vid,));registered=cur.fetchone();assert registered=={'content_hash':row['sha256'],'projection_hash':ph}
    records.append({'document_id':row['id'],'document_version_id':vid,'content_hash':row['sha256'],'projection_hash':ph})
out=ROOT/'datasets/m1_acceptance';out.mkdir(exist_ok=True)
(out/'legacy_registration.json').write_text(json.dumps({'explicit_scope':'enterprise','originals_verified':29,'records':records},indent=2))
print('Registered 29 verified English enterprise originals; personal/unknown legacy uploads were not inferred or imported.')
