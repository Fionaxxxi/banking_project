"""Import bounded JUnit evidence without promoting test doubles to online proof."""
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET


def read_junit(path, layer):
    path = Path(path)
    data = path.read_bytes()
    if len(data) > 10 * 1024 * 1024 or b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        raise ValueError("unsafe or oversized JUnit report")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError("malformed JUnit XML") from exc
    if root.tag not in {"testsuites", "testsuite"}:
        raise ValueError("not a JUnit report")
    results = []
    identities = set()
    for case in root.iter("testcase"):
        identity = f"{case.get('classname', '')}::{case.get('name', '')}"
        if not case.get("name") or identity in identities:
            raise ValueError("missing or duplicate JUnit test identity")
        identities.add(identity)
        status = "fail" if case.find("failure") is not None or case.find("error") is not None else "skipped" if case.find("skipped") is not None else "pass"
        results.append({"case_id": identity, "kind": "imported_junit", "layer": layer,
                        "status": status, "report_sha256": hashlib.sha256(data).hexdigest(),
                        "reason": "Imported execution evidence; does not replace real model/browser/human gates."})
    if not results:
        # Pytest collection failures may only have suite-level errors.
        raise ValueError("JUnit contains no executed testcase records")
    declared = list(root.iter("testsuite"))
    declared_failures = sum(int(s.get("failures", "0")) + int(s.get("errors", "0")) for s in declared)
    if declared_failures and not any(r["status"] == "fail" for r in results):
        raise ValueError("JUnit suite failure count contradicts testcase records")
    return results


def read_model_report(path, cases_path, expected_model):
    from .model_baseline import grade, PROMPT_VERSION, SYSTEM_PROMPT
    raw = Path(path).read_bytes()
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError("oversized model report")
    report = json.loads(raw)
    cases = json.loads(Path(cases_path).read_text(encoding="utf-8"))
    expected = {c["id"]: c for c in cases}
    if report.get("schema_version") != "knowledge.model_baseline.v1" or report.get("requested_model") != expected_model:
        raise ValueError("wrong model report schema or model")
    if report.get("cases_sha256") != hashlib.sha256(Path(cases_path).read_bytes()).hexdigest():
        raise ValueError("model cases changed since execution")
    if report.get("prompt_version") != PROMPT_VERSION or report.get("prompt_sha256") != hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest():
        raise ValueError("model prompt changed since execution")
    records = {}
    for result in report["results"]:
        key = result["case_id"]
        if key not in expected or key in records:
            raise ValueError("unknown or duplicate model case")
        status = result.get("status")
        if status not in {"pass", "fail", "blocked"}:
            raise ValueError("unknown model case status")
        if status == "pass" and (result.get("actual_model") != expected_model or not all(grade(result.get("response"), expected[key]).values())):
            raise ValueError("model pass contradicts observations")
        records[key] = {"case_id": key, "kind": "real_model_component", "layer": "L2", "status": status,
                        "model": expected_model, "elapsed_ms": result.get("elapsed_ms"), "usage": result.get("usage", {}),
                        "report_sha256": hashlib.sha256(raw).hexdigest()}
    return [records.get(key, {"case_id": key, "kind": "real_model_component", "layer": "L2", "status": "skipped",
                             "reason": "not executed in supplied report"}) for key in expected]


def read_live_report(path, expected_model):
    raw = Path(path).read_bytes()
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("oversized Agent report")
    report = json.loads(raw)
    if report.get("schema_version") != "knowledge.live_agent_baseline.v1" or report.get("model") != expected_model:
        raise ValueError("wrong Agent schema or model")
    records = report.get("results", [])
    expected = {"HTTP-READY", "HTTP-AUTH", "HTTP-ACL-BOB", "HTTP-ACL-TENANT", "HTTP-IDENTITY", "HTTP-SOURCE", "HTTP-QA", "HTTP-MULTITURN"}
    if len(records) != len({r["case_id"] for r in records}) or {r["case_id"] for r in records} != expected:
        raise ValueError("Agent report must account for every frozen case")
    for result in records:
        if result.get("status") not in {"pass", "fail", "blocked"}:
            raise ValueError("unknown Agent case status")
        if result["case_id"] in {"HTTP-QA", "HTTP-MULTITURN"} and result["status"] == "pass":
            body = result.get("response", {})
            wanted = "1,234" if result["case_id"] == "HTTP-QA" else "1,000"
            citations = body.get("citations", [])
            if body.get("status") != "success" or wanted not in body.get("answer", "") or not citations or any(c.get("doc_id") != "m0-financial" for c in citations):
                raise ValueError("Agent pass contradicts answer/citation observations")
    return [{"case_id": r["case_id"], "kind": "live_agent_http", "layer": "L2", "status": r["status"],
             "elapsed_ms": r.get("elapsed_ms"), "report_sha256": hashlib.sha256(raw).hexdigest(),
             "reason": "Real Agent HTTP observation. Failed QA must be inspected for unsupported amounts and missing citations; see the original report."
                       if r["status"] == "fail" else "Real Agent HTTP observation; no BFF/browser proof inferred."} for r in records]
