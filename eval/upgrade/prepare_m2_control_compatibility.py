"""Apply the same canonical table-query constraint to the isolated M1 control.

The accepted M1 archive is immutable. This named common correction is disclosed,
and only semantically failed control requests are retried. No M2 parser features
are introduced into the control.
"""
import hashlib,json,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
def sha(data):return hashlib.sha256(data).hexdigest()
def main():
    name='agent/agent/runtime/runner.py';target=ROOT/'.tmp/m2-m1-control'/name
    archive=ROOT/'outputs/upgrade/m1-final-20261022-qwen37/source_snapshot.zip'
    with zipfile.ZipFile(archive) as z:original=z.read(name)
    assert target.read_bytes()==original,'Control correction is one-time and fenced'
    text=original.decode();start=text.index('    def _apply_execution_constraints(');end=text.index('    def _execute_tool(',start)
    block=text[start:end];assert block.count('if tool_name == "search_documents":')==1
    block=block.replace('if tool_name == "search_documents":','if tool_name in {"search_documents", "search_tables"}:').replace('            constrained["mode"] = mode','        if tool_name == "search_documents":\n            constrained["mode"] = mode')
    updated=(text[:start]+block+text[end:]).encode()
    protocol=dict(frozen_before_control_retries=True,accepted_M1_archive_sha256=sha(archive.read_bytes()),common_correction=name,original_sha256=sha(original),corrected_sha256=sha(updated),reason='qwen-max dropped HSBC from table search in candidate and immutable M1 controls; the same canonical entity/period/reporting-basis constraint is shared in both arms.',retry_policy='Only semantically failed HSBC requests; all original controls, timings and profiles retained.',interpretation='Cumulative repaired development performance comparison against M1 with a disclosed common query-constraint correction; not an untouched-M1 or model-only causal experiment.')
    (ROOT/'evals/upgrade/m2/qwenmax_control_compatibility_protocol.json').write_text(json.dumps(protocol,indent=2),encoding='utf-8')
    target.write_bytes(updated)
    p=ROOT/'datasets/m2_acceptance/m1-control-manifest.json'
    backup=p.with_name('m1-control-manifest-original.json');assert not backup.exists();backup.write_bytes(p.read_bytes())
    manifest=json.loads(p.read_text());manifest['common_correction']=protocol;manifest['files'][name]=sha(updated);p.write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print('Isolated M1 control common query-constraint correction prepared; accepted archive unchanged')
if __name__=='__main__':main()
