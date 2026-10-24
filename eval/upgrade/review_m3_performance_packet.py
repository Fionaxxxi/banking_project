"""Print unreviewed answers; reuse source reading only for byte-identical passages."""
import argparse,json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'datasets/finance_en_v1/evaluation'
def rows(path):return [json.loads(l) for l in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []
def sha(record):return hashlib.sha256(json.dumps(record,sort_keys=True).encode()).hexdigest()
def signature(cite):return hashlib.sha256(json.dumps({k:cite.get(k) for k in ('doc_id','chunk_id','title','snippet')},sort_keys=True).encode()).hexdigest()
def main():
    p=argparse.ArgumentParser();p.add_argument('--run-name',required=True,choices=['en_m3_performance_qwen37preview','en_m3_control_qwen37preview_m2','en_m3_performance_qwen38_remaining','en_m3_performance_qwen37_final2']);args=p.parse_args()
    known={}
    for folder,phase in [('en_m3_candidate_qwenmax','quality'),('en_m3_performance_qwen37preview','performance'),('en_m3_control_qwen37preview_m2','performance'),('en_m3_performance_qwen38_remaining','performance'),('en_m3_performance_qwen37_final2','performance')]:
        directory=BASE/'runs'/folder;review_path=directory/(phase+'_adjudications.json')
        if not review_path.exists():continue
        reviews=json.loads(review_path.read_text(encoding='utf-8'))
        for r in rows(directory/(phase+'_raw.jsonl')):
            v=reviews.get(r['request_id'])
            if not v or v['record_sha256']!=sha(r) or not v['answer_correct']:continue
            for i in v['supporting_citation_indices']:
                c=r['response']['citations'][i-1];known[signature(c)]=dict(run=folder,request_id=r['request_id'],record_sha256=sha(r),citation_index=i)
    directory=BASE/'runs'/args.run_name;review_path=directory/'performance_adjudications.json'
    reviews=json.loads(review_path.read_text(encoding='utf-8')) if review_path.exists() else {}
    cases={c['id']:c for c in json.loads((BASE/'benchmark_v1.json').read_text(encoding='utf-8'))['cases']}
    for rid,r in {r['request_id']:r for r in rows(directory/'performance_raw.jsonl')}.items():
        if reviews.get(rid,{}).get('record_sha256')==sha(r):continue
        print('\n'+rid+' GOLD '+cases[r['case_id']]['reference_answer']+'\nANSWER '+r.get('response',{}).get('answer','')+'\nSTATUS '+r.get('response',{}).get('status','error'))
        for i,c in enumerate(r.get('response',{}).get('citations',[]),1):
            proof=known.get(signature(c))
            print('CITE',i,c['doc_id'],c['chunk_id'],'TITLE',c['title'],'SOURCE SHA',signature(c))
            if proof:print('BYTE-IDENTICAL TO PREVIOUSLY READ SOURCE:',json.dumps(proof))
            else:print('NEW SOURCE PASSAGE:\n'+c['snippet'])
if __name__=='__main__':main()
