"""Validate operator-supplied release evidence. Never manufacture human approval."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path


def read_receipt(path, *, root, source_hash, fixtures_hash, expected_cases):
    receipt = json.loads(Path(path).read_text(encoding="utf-8"))
    allowed = {"schema_version", "source_manifest_sha256", "fixtures_manifest_sha256", "baseline_cases",
               "human_review", "performance", "thresholds"}
    delegated = receipt.get("schema_version") == "knowledge.m0.release_receipt.v2"
    if delegated:
        allowed = (allowed - {"human_review"}) | {"quality_review", "quality"}
    if set(receipt) != allowed or receipt["schema_version"] not in {"knowledge.m0.release_receipt.v1", "knowledge.m0.release_receipt.v2"}:
        raise ValueError("invalid release receipt schema")
    if receipt["source_manifest_sha256"] != source_hash or receipt["fixtures_manifest_sha256"] != fixtures_hash:
        raise ValueError("release receipt is stale")
    root = Path(root).resolve()
    def artifact(reference):
        path = (root / reference["path"]).resolve()
        allowed_root = (root / "outputs/upgrade").resolve()
        if allowed_root not in path.parents or not path.is_file():
            raise ValueError("release evidence must be under outputs/upgrade")
        if hashlib.sha256(path.read_bytes()).hexdigest() != reference["sha256"]:
            raise ValueError("release evidence hash mismatch")
        return path
    cases = receipt["baseline_cases"]
    if len(cases) != len(expected_cases) or {c["case_id"] for c in cases} != set(expected_cases):
        raise ValueError("all baseline cases must be covered exactly once")
    results = []
    for case in cases:
        artifact(case["artifact"])
        checks = case["assertions"]
        if not isinstance(checks, dict) or not checks or any(type(v) is not bool for v in checks.values()):
            raise ValueError("baseline assertions must be explicit booleans")
        status = "pass" if all(checks.values()) else "fail"
        results.append({"case_id": case["case_id"], "status": status, "kind": "baseline", "layer": expected_cases[case["case_id"]],
                        "reason": "Operator-supplied observation receipt; artifact hash verified."})
    review = receipt["quality_review"] if delegated else receipt["human_review"]
    if delegated:
        if review.get("mode") != "user_delegated_agent":
            raise ValueError("delegated review mode must be explicit")
        authorization = json.loads(artifact(review["authorization"]).read_text(encoding="utf-8"))
        if authorization.get("source") != "user_message" or authorization.get("instruction") != "标准依据由你来判定是否回答正确，溯源是否准确等，现在开始正式测试集和质量／性能基线的建立":
            raise ValueError("explicit user delegation evidence is required")
        quality = json.loads(artifact(receipt["quality"]).read_text(encoding="utf-8"))
        q = quality["quality"]["overall"]
        valid_quality = (quality["quality"]["complete"] is True and q["reviewed"] == 59
            and q["answerable_correct"] == q["answerable"] == 46
            and q["correct_refusals"] == q["unanswerable"] == 13
            and q["strict_grounded_correct"] == 59)
        if receipt["thresholds"].get("paired_confidence_interval_required"):
            comparison=quality.get("paired_comparison", {})
            valid_quality = (valid_quality and comparison.get("primary_cases")==59
                and comparison.get("candidate_quality_sha256")==hashlib.sha256(json.dumps(quality['quality'],sort_keys=True).encode()).hexdigest()
                and comparison.get("replicates",0)>=10000
                and comparison.get("citation_noninferiority_pass") is True
                and len(comparison.get("supporting_citation_precision_delta_ci95_pp",[]))==2
                and comparison["supporting_citation_precision_delta_ci95_pp"][0]>=-receipt["thresholds"]["fact_citation_max_drop_percentage_points"])
        results.append({"case_id":"M0-QUALITY", "kind":"quality", "layer":"L3", "status":"pass" if valid_quality else "fail"})
    if not isinstance(review.get("reviewer"), str) or not isinstance(review.get("reviewed_at"), str):
        raise ValueError("quality review is not completed")
    reviewed_at = datetime.fromisoformat(review["reviewed_at"].replace("Z", "+00:00"))
    if not review["reviewer"].strip() or reviewed_at.tzinfo is None or reviewed_at > datetime.now(timezone.utc):
        raise ValueError("requires named reviewer and actual timestamp")
    artifact(review["artifact"])
    results.append({"case_id": "M0-DELEGATED-REVIEW" if delegated else "M0-HUMAN", "kind": "delegated_quality_review" if delegated else "human_review", "layer": "L3",
                    "status": "pass" if review["decision"] == "approved" else "pending"})
    performance = receipt["performance"]
    artifact(performance["artifact"])
    thresholds = receipt["thresholds"]
    valid = (thresholds["status"] == "frozen" and type(performance["sample_size"]) is int
             and performance["sample_size"] >= 20
             and type(performance["direct_rag_p95_ms"]) in {int, float}
             and 0 < performance["direct_rag_p95_ms"] <= thresholds["direct_rag_p95_absolute_ms"]
             and thresholds["safety_negative_cases_required_pass_rate"] == 1.0
             and thresholds["deterministic_regression_required_pass_rate"] == 1.0
             and thresholds["published_lineage_required_rate"] == 1.0
             and 0 <= thresholds["fact_citation_max_drop_percentage_points"] <= 2
             and 1 <= thresholds["direct_rag_p95_max_baseline_ratio"] <= 1.15)
    if delegated:
        summary = json.loads(artifact(performance["artifact"]).read_text(encoding="utf-8"))
        measured = summary["performance"]
        valid = (valid and measured["complete"] is True and measured["recorded"] == performance["sample_size"]
            and measured["semantically_reviewed"] == measured["recorded"]
            and measured["correct_answer_latency"] is not None
            and measured["correct_answer_latency"]["n"] == measured["recorded"]
            and measured["transport_errors"] == 0
            and measured["all_responses"]["p95_ms"] == performance["direct_rag_p95_ms"]
            and performance["direct_rag_p95_ms"] <= thresholds["baseline_p95_ms"] * thresholds["direct_rag_p95_max_baseline_ratio"])
    results.append({"case_id": "M0-PERFORMANCE", "kind": "performance", "layer": "L2", "status": "pass" if valid else "blocked"})
    return results, thresholds
