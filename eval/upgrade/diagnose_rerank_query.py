import sys,json
from pathlib import Path
for d in ('agent','toolset','data-pipeline','data-persistence'):sys.path.insert(0,'/app/'+d)
from retrieval.reranker import CrossEncoderReranker
p=Path('/app/datasets/finance_en_v1/repairs/native_preservation_v2');d=json.loads((p/'prepared/fb-v1-americanexpress-2022-10k.json').read_text()); rows=[d['chunks'][i] for i in (4,1686)]
r=CrossEncoderReranker(str(p/'reranker_model'),revision=None)
qs=['In American Express 2022 Form 10-K, what ticker and exchange are listed for its common shares?','what ticker and exchange are listed for its common shares?','What is the trading symbol and stock exchange for common shares?']
for q in qs:
 for prefix in ('','Source: AMERICANEXPRESS 2022 10K.\n'):
  print(q,repr(prefix),[(x['chunk_index'],x['score']) for x in r.rerank(q,[{'chunk_index':c['index'],'chunk_text':prefix+c['text']} for c in rows],2)],flush=True)
