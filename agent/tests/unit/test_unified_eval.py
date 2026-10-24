from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "deploy"))

import unified_eval


pytestmark = pytest.mark.no_storage


def _case() -> dict:
    return {
        "id": "nsfr",
        "category": "financial",
        "question": "Why NSFR?",
        "required_facts": [
            {"id": "horizon", "aliases": ["一年期", "one-year"]},
            {"id": "risk", "aliases": ["期限错配", "maturity mismatch"]},
        ],
        "forbidden_phrases": ["无法回答"],
        "expected_titles": ["Basel NSFR"],
        "min_citations": 1,
        "min_fact_coverage": 1.0,
    }


def test_score_payload_requires_facts_and_expected_source() -> None:
    payload = {
        "status": "success",
        "answer": "NSFR采用一年期视角以减少期限错配。[1]",
        "citations": [{"title": "Basel NSFR", "doc_id": "doc-1"}],
    }

    result = unified_eval.score_payload(_case(), payload, True)

    assert result["passed"] is True
    assert result["fact_coverage"] == 1.0
    assert result["source_accuracy"] == 1.0


def test_score_payload_rejects_refusal_even_with_citation() -> None:
    payload = {
        "status": "success",
        "answer": "无法回答一年期与期限错配的关系。[1]",
        "citations": [{"title": "Basel NSFR", "doc_id": "doc-1"}],
    }

    result = unified_eval.score_payload(_case(), payload, True)

    assert result["passed"] is False
    assert result["forbidden_hits"] == ["无法回答"]
    assert result["checks"]["forbidden_phrases"] is False


def test_aggregate_stage_metrics_reports_tail_latency() -> None:
    rows = [
        {"performance_metrics": {"client_total_ms": 100, "agent_runtime_ms": 80, "llm_by_stage": {"answer": {"total_ms": 50}}}},
        {"performance_metrics": {"client_total_ms": 300, "agent_runtime_ms": 220, "llm_by_stage": {"answer": {"total_ms": 150}}}},
    ]

    stages = unified_eval.aggregate_stage_metrics(rows)

    assert stages["client_total_ms"]["p50_ms"] == 100
    assert stages["client_total_ms"]["p95_ms"] == 300
    assert stages["llm:answer"]["avg_ms"] == 100


def test_baseline_comparison_detects_quality_and_latency_regression(tmp_path: Path) -> None:
    summary = {
        "quality": {"pass_rate": 0.8, "fact_coverage": 0.85, "citation_source_accuracy": 0.9},
        "security": {"leakage_rate": 0.0},
        "performance": {"p95_total_ms": 1300},
    }
    baseline = {
        "snapshot": {
            "quality.pass_rate": 0.9,
            "quality.fact_coverage": 0.9,
            "quality.citation_source_accuracy": 0.9,
            "security.leakage_rate": 0.0,
            "performance.p95_total_ms": 1000,
        }
    }
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(baseline), encoding="utf-8")

    result = unified_eval.compare_baseline(
        summary,
        path,
        {"max_baseline_p95_regression_ratio": 0.1},
    )

    assert result["available"] is True
    assert result["passed"] is False
    failed = {row["metric"] for row in result["metrics"] if not row["passed"]}
    assert "quality.pass_rate" in failed
    assert "performance.p95_total_ms" in failed


def test_project_golden_dataset_matches_unified_contract() -> None:
    dataset = json.loads(
        (ROOT / "evals" / "bank_agent_golden_v1.json").read_text(encoding="utf-8")
    )

    unified_eval.validate_dataset(dataset)

    assert len(unified_eval.select_cases(dataset, "smoke")) >= 5
    assert len(unified_eval.select_cases(dataset, "full")) >= 8

def test_temporary_eval_acl_is_explicit_and_fully_reversible(tmp_path: Path) -> None:
    store = unified_eval.PermissionStore(str(tmp_path / "authz.sqlite3"))
    store.upsert_user(unified_eval.EVAL_SUBJECT, "Evaluator", tenant_id="default")
    cases = [{
        "id": "architecture",
        "expected_titles": ["API_CONTRACT"],
        "expected_doc_ids": ["doc-api"],
    }]

    grants = unified_eval.grant_temporary_eval_access(store, cases)

    assert store.allowed_doc_ids(unified_eval.EVAL_SUBJECT, "default") == {"doc-api"}
    unified_eval.revoke_temporary_eval_access(store, grants)
    assert store._all("SELECT * FROM document_acl") == []
    assert store._all("SELECT * FROM documents") == []
