"""Rechunk source-only candidate documents without changing the frozen gold."""
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'data-pipeline'))
from models.document import ContentBlock
from pipeline.chunker import chunk_from_blocks
B=ROOT/'datasets/finance_en_v1'
V=B/'repairs/native_preservation_v2'

def main():
    rows=json.loads((B/'manifest.json').read_text(encoding='utf8'))['records']
    assert len(list((V/'prepared').glob('*.json')))==29
    for row in rows:
        path=V/'prepared'/(row['id']+'.json')
        d=json.loads(path.read_text(encoding='utf8'))
        assert hashlib.sha256((ROOT/row['path']).read_bytes()).hexdigest()==row['sha256']
        if row['format']=='pdf':
            blocks=[ContentBlock.model_validate(x) for x in d['content_blocks']]
            chunks=chunk_from_blocks(blocks,row['id']+'-native-v2',chunk_size=1800,semantic_embedder=False)
            for c in chunks:c.parent_text=c.parent_text[:8000]
            d['chunks']=[c.model_dump(mode='json') for c in chunks]
        assert d['chunks']
        path.write_text(json.dumps(d,ensure_ascii=False),encoding='utf8')
    sources=['data-pipeline/parsers/pdf_parser.py','data-pipeline/pipeline/chunker.py','eval/upgrade/finalize_native_candidate.py']
    (V/'preparation_receipt.json').write_text(json.dumps({'source_manifest_sha256':hashlib.sha256((B/'manifest.json').read_bytes()).hexdigest(),'code_sha256':{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in sources},'documents':29,'gold_used_in_preparation':False,'prepared_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (V/'prepared').glob('*.json')}},indent=2)+'\n',encoding='utf8')
    print('29 candidate source documents finalized; hashes recorded.')

if __name__=='__main__':main()
