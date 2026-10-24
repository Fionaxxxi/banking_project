"""Finalize exact-identifier lexical projection after candidate vector publication."""
import hashlib,json,shutil,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
for name in ('data-persistence','toolset'):sys.path.insert(0,str(ROOT/name))
from retrieval.bm25_index import BM25Index
from storage.document_store import DOCS_DIR
V=ROOT/'datasets/finance_en_v1/repairs/native_preservation_v2'
assert (V/'installation_report.json').exists()
index=BM25Index();index.build_from_documents(str(V/'prepared'));target=Path(BM25Index.default_index_path());temporary=target.with_suffix('.native-v3.tmp');index.save(str(temporary));temporary.replace(target)
shutil.copy2(target,V/'staged_bm25.pkl')
(V/'lexical_receipt.json').write_text(json.dumps({'analyzer_id':index._analyzer.analyzer_id,'chunks':index.chunk_count,'index_sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'source_prepared_hashes':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (V/'prepared').glob('*.json')}},indent=2)+'\n',encoding='utf8')
print('Published exact-identifier lexical projection:',index.chunk_count,'chunks')
