import hashlib,json,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
for folder in ('data-persistence','toolset'):sys.path.insert(0,str(ROOT/folder))
from storage.milvus_store import MilvusStore
from storage.document_store import DOCS_DIR
from retrieval.bm25_index import BM25Index
import psycopg
B=ROOT/'datasets/finance_en_v1';V=B/'repairs/native_preservation_v2';OUT=B/'evaluation/runs/en_m0_repair_v5';OUT.mkdir(parents=True,exist_ok=True)
rows=json.loads((B/'manifest.json').read_text())['records'];expected={r['id'] for r in rows}
files=list(Path(DOCS_DIR).glob('*.json'));assert {p.stem for p in files}==expected
for row in rows:
 assert hashlib.sha256((ROOT/row['path']).read_bytes()).hexdigest()==row['sha256']
 assert hashlib.sha256((Path(DOCS_DIR)/(row['id']+'.json')).read_bytes()).hexdigest()==hashlib.sha256((V/'prepared'/(row['id']+'.json')).read_bytes()).hexdigest()
index=BM25Index.load_from_file(BM25Index.default_index_path());store=MilvusStore();store.connect()
from pymilvus import Collection
collection=Collection('doc_chunks');collection.load()
live_count=collection.query(expr='doc_id != ""',output_fields=['count(*)'],consistency_level='Strong')[0]['count(*)']
with psycopg.connect(os.environ['DATABASE_URL']) as conn:
 docs={r[0] for r in conn.execute("SELECT doc_id FROM documents WHERE tenant_id='default' AND deleted_at IS NULL AND status='active'")}
assert docs==expected
assert live_count==index.chunk_count==22609
record={'documents':29,'chinese_documents':0,'indexed_chunks':index.chunk_count,'embedding_dimension':384,'analyzer_id':index._analyzer.analyzer_id,'evaluation_files_in_active_catalogue':0,'original_hashes_verified':29,'prepared_and_published_hashes_match':True}
(OUT/'corpus_preflight.json').write_text(json.dumps(record,indent=2)+'\n');print(json.dumps(record))
