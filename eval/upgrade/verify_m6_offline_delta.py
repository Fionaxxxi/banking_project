"""Explicitly disclose and bound the offline-only change after RAG measurement."""
import ast,difflib,hashlib,json,zipfile,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'datasets/m6_acceptance'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
plan=json.loads((OUT/'performance-plan.json').read_text(encoding='utf-8'))
changed={p:{'measured':h,'final':sha(ROOT/p)} for p,h in plan['candidate_source_sha256'].items() if sha(ROOT/p)!=h}
allowed={'agent/agent/knowledge/wiki_backend.py','agent/agent/knowledge/wiki_service.py'}
assert set(changed)==allowed,'Unreviewed measured-source drift'
patches=[]
with zipfile.ZipFile(ROOT/'outputs/upgrade/m5-final-20261023-qwen37-v2/source_snapshot.zip') as archive:
    for p in sorted(allowed):
        before=archive.read(p);after=(ROOT/p).read_bytes()
        assert hashlib.sha256(before).hexdigest()==changed[p]['measured']
        patches.extend(difflib.unified_diff(before.decode().splitlines(True),after.decode().splitlines(True),fromfile='measured/'+p,tofile='final/'+p))
        old=ast.parse(before);new=ast.parse(after)
        if p.endswith('wiki_service.py'):
            unchanged=lambda tree:[ast.dump(node,include_attributes=False) for node in tree.body if not isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) or node.name not in {'submit','run'}]
            assert unchanged(old)==unchanged(new),'Online Wiki navigation/authorization code changed'
for p in (ROOT/'agent/agent').rglob('*.py'):
    if p.name=='wiki_service.py':continue
    assert 'wiki_backend' not in p.read_text(encoding='utf-8'),'Unexpected online caller of offline provider'
test=OUT/'combined-offline-profile-final.xml';suites=list(ET.parse(test).getroot().iter('testsuite'))
counts={k:sum(int(s.get(k,0)) for s in suites) for k in ['tests','failures','errors','skipped']}
assert counts==dict(tests=558,failures=0,errors=0,skipped=0)
diff=OUT/'post_measurement_offline_fix.diff';diff.write_text(''.join(patches),encoding='utf-8')
result={'passed':True,'changed_files':changed,'diff_sha256':sha(diff),'unit_receipt_sha256':sha(test),
        'performance_executed_before_offline_only_fix':True,
        'reviewer':'Codex source review plus AST equality and complete deterministic regression',
        'scope':'Only offline Wiki submission configuration and provider invocation changed. Online RAG implementation, retrieval, original corpus, model and thinking remain unchanged.',
        'limits':'This is a disclosed post-measurement noninterference review, not a claim that timing was rerun against byte-identical final sources. Original measured hashes remain immutable.'}
(OUT/'performance_source_delta.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps({'reviewed_offline_files':len(changed),'deterministic_tests':counts['tests']}))
