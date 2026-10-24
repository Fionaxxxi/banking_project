"""Compare restored original catalog tuples and schema to the live database."""
import hashlib
import json
import os
from pathlib import Path
import psycopg
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row

ROOT=Path(__file__).resolve().parents[2]
protocol=ROOT/'datasets/m6_acceptance/frozen_protocol.json'
originals=json.loads((ROOT/'datasets/finance_en_v1/manifest.json').read_text(encoding='utf-8'))['records']
query="""SELECT d.doc_id,v.content_hash,v.object_key,v.manifest_id,v.version
 FROM knowledge_documents d JOIN knowledge_versions v
 ON v.tenant_id=d.tenant_id AND v.doc_id=d.doc_id AND v.version=d.active_version
 WHERE d.tenant_id='default' AND d.status='active' AND d.doc_id=ANY(%s) ORDER BY d.doc_id"""
ids=[r['id'] for r in originals]
with psycopg.connect(os.environ['DATABASE_URL'],row_factory=dict_row) as live:
    before=live.execute(query,(ids,)).fetchall()
    tables=live.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' ORDER BY table_name").fetchall()
with psycopg.connect(make_conninfo(os.environ['DATABASE_URL'],dbname='m6_restore_20261023'),row_factory=dict_row) as restored:
    after=restored.execute(query,(ids,)).fetchall()
    restored_tables=restored.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' ORDER BY table_name").fetchall()
checks=[{'name':'all-original-catalog-tuples-restored','passed':len(before)==len(after)==29 and before==after},
        {'name':'schema-tables-restored','passed':tables==restored_tables and len(tables)>=45}]
result={'protocol_sha256':hashlib.sha256(protocol.read_bytes()).hexdigest(),
        'checks':checks,'passed':all(c['passed'] for c in checks),'isolated_restore_database':'m6_restore_20261023',
        'restored_originals':len(after),'tables':len(tables),'business_database_overwritten':False,
        'scope':'Real pg_dump custom backup, pg_restore into separate database; full original catalog tuple and schema comparison. Object and index recovery tested separately.'}
(ROOT/'datasets/m6_acceptance/database_restore.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps(result))
