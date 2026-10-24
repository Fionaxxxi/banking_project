import hashlib
import json
from datetime import datetime, timezone
import pytest
from upgrade.gate_receipt import read_receipt


def receipt(tmp_path, *, correct=46, correct_performance=24):
    out=tmp_path/'outputs/upgrade/review';out.mkdir(parents=True)
    def artifact(name,payload):
        p=out/name;p.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf8')
        return {'path':p.relative_to(tmp_path).as_posix(),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
    proof=artifact('observations.json',{'synthetic_test':True})
    authorization=artifact('authorization.json',{'source':'user_message','instruction':'标准依据由你来判定是否回答正确，溯源是否准确等，现在开始正式测试集和质量／性能基线的建立'})
    summary=artifact('summary.json',{'quality':{'complete':True,'overall':{'reviewed':59,'answerable':46,'answerable_correct':correct,'unanswerable':13,'correct_refusals':13,'strict_grounded_correct':correct+13}},'performance':{'complete':True,'recorded':24,'semantically_reviewed':24,'correct_answer_latency':{'n':correct_performance},'transport_errors':0,'all_responses':{'p95_ms':1000}}})
    d={'schema_version':'knowledge.m0.release_receipt.v2','source_manifest_sha256':'source','fixtures_manifest_sha256':'fixtures','baseline_cases':[{'case_id':'B0-test','artifact':proof,'assertions':{'observed':True}}],'quality_review':{'mode':'user_delegated_agent','reviewer':'Codex synthetic test','reviewed_at':datetime.now(timezone.utc).isoformat(),'decision':'approved','artifact':proof,'authorization':authorization},'quality':summary,'performance':{'sample_size':24,'direct_rag_p95_ms':1000,'artifact':summary},'thresholds':{'status':'frozen','direct_rag_p95_absolute_ms':1200,'baseline_p95_ms':1000,'safety_negative_cases_required_pass_rate':1.0,'deterministic_regression_required_pass_rate':1.0,'published_lineage_required_rate':1.0,'fact_citation_max_drop_percentage_points':2,'direct_rag_p95_max_baseline_ratio':1.15}}
    return d

def run(tmp_path,d):
    p=tmp_path/'receipt.json';p.write_text(json.dumps(d),encoding='utf8')
    return read_receipt(p,root=tmp_path,source_hash='source',fixtures_hash='fixtures',expected_cases={'B0-test':'L3'})[0]

def test_explicit_agent_review_is_not_mislabelled_human(tmp_path):
    rows=run(tmp_path,receipt(tmp_path))
    assert all(r['status']=='pass' for r in rows)
    assert any(r['kind']=='delegated_quality_review' for r in rows)
    assert not any(r['kind']=='human_review' for r in rows)

def test_missing_user_delegation_rejected(tmp_path):
    d=receipt(tmp_path);d['quality_review']['mode']='automatic'
    with pytest.raises(ValueError):run(tmp_path,d)

def test_real_quality_failure_blocks_release(tmp_path):
    rows=run(tmp_path,receipt(tmp_path,correct=45))
    assert next(r for r in rows if r['case_id']=='M0-QUALITY')['status']=='fail'

def test_fast_wrong_answers_do_not_pass_performance_gate(tmp_path):
    rows=run(tmp_path,receipt(tmp_path,correct_performance=23))
    assert next(r for r in rows if r['case_id']=='M0-PERFORMANCE')['status']=='blocked'


def test_frozen_paired_interval_cannot_be_omitted(tmp_path):
    d=receipt(tmp_path);d['thresholds']['paired_confidence_interval_required']=True
    assert next(r for r in run(tmp_path,d) if r['case_id']=='M0-QUALITY')['status']=='fail'
