"""M0 contract checks and honest readiness reporting; no business data writes."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import socket
import subprocess

from pydantic import ValidationError
from .contracts import CONTRACTS
from .evidence_reports import read_junit, read_model_report, read_live_report
from .inventory import build_inventory
from .state_contract import validate_transition
from .gate_receipt import read_receipt

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "evals" / "upgrade"


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def source_manifest(root=ROOT):
    """Explicit source roots only; exclude secrets, generated files and business data."""
    records = []
    excluded = {"node_modules", ".venv", "venv", "__pycache__", "data", "volumes", "outputs", "dist", ".cache", ".pytest_cache", ".git", "logs", "coverage", "tmp"}
    for name in ("agent", "data-pipeline", "data-persistence", "toolset", "web", "deploy", "eval", "evals", "docs"):
        for directory, dirs, files in os.walk(root / name):
            dirs[:] = sorted(d for d in dirs if d not in excluded and not d.startswith((".", "pytest-cache-")) and not (Path(directory) / d).is_symlink())
            for name in sorted(files):
                p = Path(directory) / name
                if p.is_symlink() or p.suffix not in {".py", ".ts", ".vue", ".sql", ".md", ".json", ".yml", ".ps1", ".cjs"}:
                    continue
                if name.startswith(".") or any(s in name.lower() for s in ("secret", "credential", "token")):
                    continue
                records.append({"path": p.relative_to(root).as_posix(), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()})
    for name in ("requirements.txt", "start_project.py", "README.md", "DESIGN.md", "PRODUCT.md"):
        p = root / name
        if p.is_file():
            records.append({"path": name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()})
    return sorted(records, key=lambda r: r["path"])


def check_case(case):
    try:
        CONTRACTS[case["contract"]].model_validate(case["payload"])
        accepted = True
    except ValidationError:
        accepted = False
    return {"case_id": case["id"], "status": "pass" if accepted == case["valid"] else "fail", "layer": "L0", "kind": "contract", "expected_valid": case["valid"], "actual_valid": accepted}


def frozen_artifact_checks():
    """Checks are release prerequisites and must run even for a narrower suite."""
    results = []
    def record(identity, condition, kind):
        results.append({"case_id": identity, "status": "pass" if condition else "fail", "layer": "L0", "kind": kind})
    for name, model in CONTRACTS.items():
        frozen = json.loads((DATA / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))
        record("schema-" + name, frozen == model.model_json_schema(), "schema_drift")
    record("source-inventory", build_inventory(ROOT) == json.loads((DATA / "source_inventory.json").read_text(encoding="utf-8")), "source_inventory")
    errors = json.loads((DATA / "errors.json").read_text(encoding="utf-8"))["errors"]
    record("error-unique-codes", len(errors) == len({e["code"] for e in errors}), "error_dictionary")
    for error in errors:
        example = error["example"]
        record("error-" + error["code"], 400 <= error["http_status"] < 600 and type(error["retryable"]) is bool
               and example["error_code"] == error["code"] and example["retryable"] == error["retryable"]
               and bool(example["trace_id"]), "error_dictionary")
    for case in json.loads((DATA / "state_cases.json").read_text(encoding="utf-8")):
        record(case["id"], validate_transition(**case["input"]) == case["expected_error"], "state_specification")
    return results


def capabilities():
    packages = {name: importlib.util.find_spec(name) is not None for name in ("torch", "fitz", "psycopg", "redis", "minio", "pytest")}
    gpu = {"status": "unavailable"}
    try:
        p = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"], capture_output=True, text=True, timeout=5)
        if p.returncode == 0:
            gpu = {"status": "detected", "devices": p.stdout.strip().splitlines()}
    except (OSError, subprocess.TimeoutExpired):
        pass
    # Record presence only. Never serialize values, URLs, credentials or .env.
    config = {name: bool(os.getenv(name)) for name in ("DATABASE_URL", "REDIS_URL", "JWT_SECRET", "OBJECT_STORAGE_BACKEND", "OBJECT_STORAGE_ENDPOINT", "MILVUS_HOST", "LLM_API_BASE", "LLM_MODEL")}
    ports = {}
    for name, port in (("agent", 8000), ("postgres", 5432), ("redis", 6379), ("object_store", 9000), ("milvus", 19530)):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=.3):
                ports[name] = "tcp_open_service_identity_unverified"
        except OSError:
            ports[name] = "unreachable"
    return {"python": platform.python_version(), "os": platform.system(), "cpu_count": os.cpu_count(), "gpu": gpu, "packages": packages, "environment_keys_present": config, "loopback_probes": ports, "note": "TCP reachability does not prove authentication, configured endpoint, storage or model readiness."}


def run(output, *, suite="all", profile="local", scope="mixed", run_id="m0", regression_junit=(), integration_junit=(),
        model_report=None, live_report=None, model="qwen-plus", release_receipt=None):
    # Never reuse a report directory or touch indexes/objects/databases.
    output.mkdir(parents=True, exist_ok=False)
    cases = json.loads((DATA / "contract_cases.json").read_text(encoding="utf-8"))
    results = [check_case(c) for c in cases] if suite in {"all", "new", "security"} else []
    results.extend(frozen_artifact_checks())
    for layer, reports in (("L0", regression_junit), ("L1", integration_junit)):
        for path in reports:
            try:
                results.extend(read_junit(path, layer))
            except (OSError, ValueError) as exc:
                results.append({"case_id": "invalid-junit-" + Path(path).name, "status": "fail", "layer": layer,
                                "kind": "report_integrity", "reason": type(exc).__name__})
    for label, path, reader in (("model", model_report, lambda p: read_model_report(p, DATA / "model_cases.json", model)),
                                ("agent", live_report, lambda p: read_live_report(p, model))):
        if path is not None:
            try:
                results.extend(reader(path))
            except (OSError, ValueError, KeyError, TypeError) as exc:
                results.append({"case_id": "invalid-" + label + "-report", "status": "fail", "layer": "L2",
                                "kind": "report_integrity", "reason": type(exc).__name__})
    fixtures = json.loads((DATA / "fixtures.json").read_text(encoding="utf-8"))
    for item in fixtures:
        path = (DATA / item["path"]).resolve()
        valid = DATA.resolve() in path.parents and path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"]
        results.append({"case_id": item["id"], "kind": "fixture_integrity", "layer": "L0", "status": "pass" if valid else "fail"})
    baseline = json.loads((DATA / "baseline_cases.json").read_text(encoding="utf-8"))
    source = source_manifest()
    source_hash = hashlib.sha256(json.dumps(source, sort_keys=True).encode()).hexdigest()
    thresholds = json.loads((DATA / "thresholds.json").read_text(encoding="utf-8"))
    gate_results = None
    if release_receipt is not None:
        try:
            gate_results, thresholds = read_receipt(release_receipt, root=ROOT, source_hash=source_hash,
                fixtures_hash=hashlib.sha256((DATA / "fixtures.json").read_bytes()).hexdigest(),
                expected_cases={c["id"]: c["layer"] for c in baseline})
        except (OSError, ValueError, KeyError, TypeError) as exc:
            results.append({"case_id": "M0-RECEIPT", "status": "fail", "kind": "report_integrity", "layer": "L3", "reason": type(exc).__name__})
    # Scenarios are deliberately not marked pass merely because a test file exists.
    results.extend({"case_id": c["id"], "layer": c["layer"], "kind": "baseline", "status": "blocked", "reason": "Requires isolated deployed services, real BFF identity and recorded execution; not executed by contract runner."} for c in baseline)
    results.append({"case_id": "M0-HUMAN", "kind": "human_review", "layer": "L3", "status": "pending", "reason": "Synthetic labels and browser quality require human approval; no approval inferred."})
    results.append({"case_id": "M0-PERFORMANCE", "kind": "performance", "layer": "L2", "status": "blocked", "reason": "Absolute latency budget and paired measurements require a real model/hardware baseline."})
    if gate_results is not None:
        results = [r for r in results if r.get("kind") not in {"baseline", "human_review", "performance"}] + gate_results
    regression_pass = sum(r.get("kind") == "imported_junit" and r.get("layer") == "L0" and r["status"] == "pass" for r in results) >= 47
    integration_pass = sum(r.get("kind") == "imported_junit" and r.get("layer") == "L1" and r["status"] == "pass" for r in results) >= 8
    release_eligible = (gate_results is not None and suite == "all" and regression_pass and integration_pass
                        and all(r["status"] == "pass" for r in results))
    write_json(output / "manifest.json", {"schema_version": "knowledge.acceptance.run.v1", "run_id": run_id, "stage": "M0", "baseline": "B0-candidate", "suite": suite, "profile": profile, "scope": scope, "created_at": datetime.now(timezone.utc).isoformat(), "sources": source, "source_manifest_sha256": source_hash, "capabilities": capabilities()})
    (output / "case_results.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results), encoding="utf-8")
    counts = dict(Counter(r["status"] for r in results))
    write_json(output / "metrics.json", {"counts": counts,
        "counts_by_layer": {layer: dict(Counter(r["status"] for r in results if r.get("layer") == layer)) for layer in ("L0", "L1", "L2", "L3")},
        "local_artifacts_pass": not any(r["status"] == "fail" for r in results if r.get("layer") == "L0"),
        "release_eligible": release_eligible,
        "model_component_measured": model_report is not None and any(r.get("kind") == "real_model_component" and r["status"] == "pass" for r in results),
        "agent_http_measured": live_report is not None and any(r.get("kind") == "live_agent_http" for r in results),
        "quality_measured": release_eligible,
        "performance_measured": any(r.get("case_id") == "M0-PERFORMANCE" and r["status"] == "pass" for r in results),
        "thresholds": thresholds})
    (output / "failures.md").write_text("# M0 unresolved gates\n\n" + "\n".join(f"- {r['case_id']}: {r['status']} — {r.get('reason', 'contract or fixture mismatch')}" for r in results if r["status"] != "pass") + "\n", encoding="utf-8")
    (output / "human_review.md").write_text("# Human review\n\n"
        + ("Status: approved via matching operator receipt.\n" if any(r.get("case_id") == "M0-HUMAN" and r["status"] == "pass" for r in results)
           else "Status: user-delegated source review approved via matching receipt; independent human review is not claimed.\n" if any(r.get("case_id") == "M0-DELEGATED-REVIEW" and r["status"] == "pass" for r in results)
           else "Status: pending. Review synthetic numeric/unit labels, source permissions, browser upload, citations, research approvals and revoked history. No reviewer approval is inferred.\n"), encoding="utf-8")
    imported = [r for r in results if r.get("kind") == "imported_junit"]
    (output / "regression_delta.md").write_text("# Regression delta\n\n"
        + f"Imported component/integration cases: {len(imported)}; pass={sum(r['status'] == 'pass' for r in imported)}, fail={sum(r['status'] == 'fail' for r in imported)}, skipped={sum(r['status'] == 'skipped' for r in imported)}.\n\n"
        + ("M0 release gates passed using matching observation and review receipts. Subsequent stages still require paired non-inferiority measurement.\n" if release_eligible
           else "Imported L0/L1 and model components do not replace complete L2/L3. M0 is not released; no online non-regression or full RAG latency claim is made.\n"), encoding="utf-8")
    return 1 if counts.get("fail") else 0 if release_eligible else 2


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=["M0"], default="M0")
    parser.add_argument("--suite", choices=["regression", "new", "security", "quality", "all"], default="all")
    parser.add_argument("--profile", choices=["local", "integration", "online"], default="local")
    parser.add_argument("--scope", choices=["enterprise", "personal", "mixed"], default="mixed")
    parser.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("m0-%Y%m%dT%H%M%S%fZ"))
    parser.add_argument("--regression-junit", type=Path, action="append", default=[], help="L0 execution report; may contain test doubles")
    parser.add_argument("--integration-junit", type=Path, action="append", default=[], help="L1 isolated real-service execution report")
    parser.add_argument("--model-report", type=Path)
    parser.add_argument("--live-report", type=Path)
    parser.add_argument("--model", default="qwen-plus")
    parser.add_argument("--release-receipt", type=Path, help="Optional human/operator receipt with matching source/fixture/artifact hashes")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", args.run_id):
        parser.error("run-id must be a safe directory name (1–80 characters)")
    output = ROOT / "outputs" / "upgrade" / args.run_id
    try:
        code = run(output, suite=args.suite, profile=args.profile, scope=args.scope, run_id=args.run_id,
                   regression_junit=args.regression_junit, integration_junit=args.integration_junit,
                   model_report=args.model_report, live_report=args.live_report, model=args.model, release_receipt=args.release_receipt)
    except FileExistsError:
        parser.error("run directory exists; choose a new run-id")
    print(f"M0 report: {output}; exit={code} (1=failed, 2=blocked/pending, 0=all release gates passed)")
    return code
