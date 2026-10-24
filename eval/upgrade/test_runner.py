"""Run with python -m unittest discover -s eval/upgrade -p test_*.py."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from upgrade.runner import DATA, check_case, run
from upgrade.contracts import CONTRACTS
from upgrade.evidence_reports import read_junit, read_model_report, read_live_report
from upgrade.model_baseline import grade, PROMPT_VERSION, SYSTEM_PROMPT
import hashlib
from upgrade.inventory import build_inventory
from upgrade.state_contract import validate_transition
from upgrade.runner import ROOT, frozen_artifact_checks
from upgrade.gate_receipt import read_receipt
from datetime import datetime, timezone


class AcceptanceTests(unittest.TestCase):
    def test_frozen_cases(self):
        for case in json.loads((DATA / "contract_cases.json").read_text(encoding="utf-8")):
            with self.subTest(case=case["id"]):
                self.assertEqual(check_case(case)["status"], "pass")

    def test_schema_drift(self):
        for name, model in CONTRACTS.items():
            self.assertEqual(model.model_json_schema(), json.loads((DATA / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8")))

    def test_error_dictionary(self):
        errors = json.loads((DATA / "errors.json").read_text(encoding="utf-8"))["errors"]
        self.assertEqual(len(errors), len({e["code"] for e in errors}))
        for error in errors:
            self.assertIn(error["http_status"], range(400, 600))
            self.assertEqual(error["example"]["error_code"], error["code"])
            self.assertEqual(error["example"]["retryable"], error["retryable"])
            if error["code"] in {"permission_denied", "schema_incompatible", "idempotency_conflict"}:
                self.assertFalse(error["retryable"])

    def test_inventory_and_frozen_artifacts(self):
        results = frozen_artifact_checks()
        self.assertTrue(results)
        self.assertTrue(all(r["status"] == "pass" for r in results))
        inventory = build_inventory(ROOT)
        self.assertIn("/api/documents/upload", {r["path"] for r in inventory["routes"]})
        self.assertIn("document_versions", {t["name"] for t in inventory["tables"]})

    def test_final_state_guards(self):
        args = dict(current="ready", target="active", expected_generation=2,
                    current_generation=2, authorized=True, tombstoned=False,
                    quality_accepted=True, manifest_committed=True)
        self.assertIsNone(validate_transition(**args))
        for key, value, error in (("authorized", False, "permission_denied"),
                                  ("tombstoned", True, "source_invalidated"),
                                  ("expected_generation", 1, "version_conflict"),
                                  ("manifest_committed", False, "publication_not_ready")):
            with self.subTest(key=key):
                self.assertEqual(validate_transition(**dict(args, **{key: value})), error)

    def test_junit_statuses_and_hostile_xml(self):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "junit.xml"
            report.write_text('<testsuite tests="3" failures="1"><testcase name="ok"/><testcase name="bad"><failure/></testcase><testcase name="skip"><skipped/></testcase></testsuite>')
            self.assertEqual([r["status"] for r in read_junit(report, "L1")], ["pass", "fail", "skipped"])
            for payload in ('<!DOCTYPE a><testsuite/>', '<testsuite/>', '<testsuite>', '<testsuite><testcase name="same"/><testcase name="same"/></testsuite>'):
                report.write_text(payload)
                with self.assertRaises(ValueError):
                    read_junit(report, "L1")

    def test_model_grader_preserves_raw_numeric_spelling(self):
        case = {"expected": {"raw_value": "1,234", "unit": "CNY 10,000", "period": "2025", "status": "supported"}, "citation_id": "E-1"}
        answer = dict(case["expected"], citation_id="E-1")
        self.assertTrue(all(grade(json.dumps(answer), case).values()))
        answer["raw_value"] = 1234
        self.assertFalse(grade(json.dumps(answer), case)["exact_value"])
        self.assertFalse(grade("not JSON", case)["structured"])

    def test_model_report_is_regraded_and_pinned_to_prompt(self):
        cases_path = DATA / "model_cases.json"
        case = json.loads(cases_path.read_text(encoding="utf-8"))[0]
        report = {"schema_version": "knowledge.model_baseline.v1", "requested_model": "qwen-plus",
                  "cases_sha256": hashlib.sha256(cases_path.read_bytes()).hexdigest(),
                  "prompt_version": PROMPT_VERSION, "prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
                  "results": [{"case_id": case["id"], "status": "pass", "actual_model": "qwen-plus",
                               "response": json.dumps(dict(case["expected"], citation_id=case["citation_id"]))}]}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "model.json"
            path.write_text(json.dumps(report))
            results = read_model_report(path, cases_path, "qwen-plus")
            self.assertEqual(results[0]["status"], "pass")
            self.assertTrue(any(r["status"] == "skipped" for r in results))
            report["results"][0]["response"] = '{}'
            path.write_text(json.dumps(report))
            with self.assertRaises(ValueError):
                read_model_report(path, cases_path, "qwen-plus")
            report["results"][0]["status"] = "blocked"
            report["prompt_sha256"] = "0" * 64
            path.write_text(json.dumps(report))
            with self.assertRaises(ValueError):
                read_model_report(path, cases_path, "qwen-plus")

    def test_live_report_missing_case_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "live.json"
            path.write_text(json.dumps({"schema_version": "knowledge.live_agent_baseline.v1", "model": "qwen-plus", "results": []}))
            with self.assertRaises(ValueError):
                read_live_report(path, "qwen-plus")

    def test_receipt_rejects_stale_or_changed_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            evidence = root / "outputs/upgrade/test/evidence.json"
            evidence.parent.mkdir(parents=True)
            evidence.write_text('{"synthetic_test":true}')
            reference = {"path": "outputs/upgrade/test/evidence.json", "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest()}
            receipt = {"schema_version": "knowledge.m0.release_receipt.v1", "source_manifest_sha256": "source-test",
                "fixtures_manifest_sha256": "fixture-test", "baseline_cases": [{"case_id": "B0-test", "artifact": reference, "assertions": {"synthetic": True}}],
                "human_review": {"reviewer": "synthetic-unit-test-reviewer", "reviewed_at": datetime.now(timezone.utc).isoformat(), "decision": "approved", "artifact": reference},
                "performance": {"sample_size": 20, "direct_rag_p95_ms": 1000, "artifact": reference},
                "thresholds": {"status": "frozen", "direct_rag_p95_absolute_ms": 2000, "safety_negative_cases_required_pass_rate": 1.0,
                    "deterministic_regression_required_pass_rate": 1.0, "published_lineage_required_rate": 1.0,
                    "fact_citation_max_drop_percentage_points": 2, "direct_rag_p95_max_baseline_ratio": 1.15}}
            path = root / "receipt.json"
            path.write_text(json.dumps(receipt))
            kwargs = dict(root=root, source_hash="source-test", fixtures_hash="fixture-test", expected_cases={"B0-test": "L3"})
            records, _ = read_receipt(path, **kwargs)
            self.assertTrue(all(r["status"] == "pass" for r in records))
            with self.assertRaises(ValueError):
                read_receipt(path, **dict(kwargs, source_hash="changed-source"))
            evidence.write_text("changed")
            with self.assertRaises(ValueError):
                read_receipt(path, **kwargs)

    @patch("upgrade.runner.capabilities", return_value={"probe": "test"})
    @patch("upgrade.runner.source_manifest", return_value=[])
    def test_missing_online_baseline_blocks_release(self, *_):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "report"
            self.assertEqual(run(out), 2)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertFalse(metrics["release_eligible"])
            self.assertEqual(metrics["counts"]["blocked"], 7)
            self.assertNotIn("fail", metrics["counts"])
            with self.assertRaises(FileExistsError):
                run(out)

    @patch("upgrade.runner.capabilities", return_value={})
    @patch("upgrade.runner.source_manifest", return_value=[])
    def test_contract_failure_is_nonzero(self, *_):
        with tempfile.TemporaryDirectory() as temp, patch("upgrade.runner.check_case", return_value={"case_id": "bad", "status": "fail"}):
            self.assertEqual(run(Path(temp) / "report"), 1)


if __name__ == "__main__":
    unittest.main()
