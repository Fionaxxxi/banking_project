$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '../..')
$baseFiles = @('-f', 'deploy/docker-compose.production.yml', '-f', 'deploy/docker-compose.finance-en.yml', '-f', 'deploy/docker-compose.m2.yml')
& docker exec deploy-agent-1 python /app/eval/upgrade/run_m2_candidate.py --phase performance --run-name en_m2_performance_qwenmax --resume-profile-change --accept-source-change agent/agent/runtime/runner.py
if ($LASTEXITCODE -ne 0) { throw 'M2 candidate performance execution failed; retained outputs must be inspected' }
# Do not switch to the control unless all candidate samples actually succeeded.
& docker exec deploy-agent-1 python -c "import json,pathlib; p=pathlib.Path('/app/datasets/finance_en_v1/evaluation/runs/en_m2_performance_qwenmax/performance_raw.jsonl'); r={v['request_id']:v for v in map(json.loads,p.read_text().splitlines())}; assert len(r)==24 and all(v.get('response',{}).get('status')=='success' for v in r.values())"
if ($LASTEXITCODE -ne 0) { throw 'Candidate incomplete; control was not activated' }
& docker exec deploy-agent-1 python -c "import json,pathlib,hashlib; p=pathlib.Path('/app/datasets/finance_en_v1/evaluation/runs/en_m2_performance_qwenmax'); r={v['request_id']:v for v in map(json.loads,(p/'performance_raw.jsonl').read_text().splitlines())}; a=json.loads((p/'performance_adjudications.json').read_text()); assert set(a)==set(r) and all(a[k]['answer_correct'] is True and a[k]['record_sha256']==hashlib.sha256(json.dumps(v,sort_keys=True).encode()).hexdigest() for k,v in r.items())"
if ($LASTEXITCODE -ne 0) { throw 'Candidate semantic review incomplete; control was not activated' }
try {
    & docker compose @baseFiles -f deploy/docker-compose.m2-qwenmax-m1-control.yml up -d --no-deps agent
    if ($LASTEXITCODE -ne 0) { throw 'M1 control activation failed' }
    & docker exec deploy-agent-1 python /app/eval/upgrade/run_m2_qwenmax_control.py --thinking off
    if ($LASTEXITCODE -ne 0) { throw 'M1 matched control failed; retained outputs require explicit retry' }
}
finally {
    & docker compose @baseFiles up -d --no-deps agent
    if ($LASTEXITCODE -ne 0) { throw 'M2 restoration failed' }
    & docker cp deploy/docker-compose.finance-en.yml deploy-agent-1:/app/deploy/docker-compose.finance-en.yml
    if ($LASTEXITCODE -ne 0) { throw 'M2 compose snapshot restore failed' }
}
