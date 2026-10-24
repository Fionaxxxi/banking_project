"""Fail-closed M6 gate. Missing evidence is a failed gate, never a skip."""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--stage',choices=['M6'],required=True)
    parser.add_argument('--run-id',required=True)
    args=parser.parse_args()
    if not args.run_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in args.run_id):
        parser.error('run-id must contain only letters, digits, hyphens and underscores')
    protocol=ROOT/'evals/upgrade/m6/frozen_protocol.json'
    frozen=json.loads(protocol.read_text(encoding='utf-8'))
    evidence=ROOT/'datasets/m6_acceptance'
    checks=[];hashes={}
    for name in frozen['required_evidence']:
        path=evidence/(name+'.json')
        passed=False;reason='missing evidence'
        if path.exists():
            raw=path.read_bytes();hashes[path.relative_to(ROOT).as_posix()]=hashlib.sha256(raw).hexdigest()
            receipt=json.loads(raw)
            passed=(receipt.get('passed') is True
                    and receipt.get('protocol_sha256')==hashlib.sha256(protocol.read_bytes()).hexdigest()
                    and bool(receipt.get('checks'))
                    and all(c.get('passed') is True for c in receipt['checks']))
            reason='verified receipt' if passed else 'receipt failed, empty, or bound to another protocol'
        checks.append({'name':name,'passed':passed,'detail':reason})
    accepted=all(c['passed'] for c in checks)
    # Bind the final raw attempts, screenshots and runtime receipts too. A later
    # operator must not enable traffic from receipts whose backing files changed.
    for path in sorted(evidence.rglob('*')):
        if path.is_file() and path.suffix.lower() in {'.json','.jsonl','.xml','.png','.md'}:
            hashes[path.relative_to(ROOT).as_posix()]=hashlib.sha256(path.read_bytes()).hexdigest()
    report=dict(stage='M6',created_at=datetime.now(timezone.utc).isoformat(),
                release_eligible=accepted,checks=checks,artifact_sha256=hashes,
                protocol_sha256=hashlib.sha256(protocol.read_bytes()).hexdigest(),
                broad_release_eligible=False,
                note='Gate receipts are necessary; broad release additionally requires paired CI review and an explicit rollout scope.')
    report['acceptance_scope']='Controlled development acceptance and restricted gray eligibility only; not broad release or production SLA.'
    report['release_constraints']=[
        'Current model qwen3.8-max; quality history is model-segmented, not80questions rerun on one model.',
        'Only8unique questions repeated3times in matched performance; fact/citation2pp noninferiority remains unproven.',
        'Original29documents remain legacy retrieval projections; no full-corpus V2 reingestion or business Wiki publication.',
        'Wiki at most8sources/library; M6 offline Wiki thinking=false, request timeout120s bounded1-180s.',
        'Post-measurement changes confined to2offline Wiki files, explicitly reviewed; no byte-identical final-source timing claim.',
        'Concurrency max observed76.7seconds; descriptive characterization, not an accepted concurrency latency SLA.',
        'Final deployment direct retrieval; enterprise/personal online Wiki, versioned memory and Research V5 flags disabled.'
    ]
    target=ROOT/'outputs/upgrade'/args.run_id
    target.mkdir(parents=True,exist_ok=False)
    (target/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'release_eligible':accepted,'passed':sum(c['passed'] for c in checks),'required':len(checks)}))
    return 0 if accepted else 1

if __name__=='__main__':
    raise SystemExit(main())
