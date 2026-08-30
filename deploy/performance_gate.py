from __future__ import annotations
import argparse
import json
from pathlib import Path
from typing import Any


def compare_stage(current: dict[str, Any], baseline: dict[str, Any], *, max_p95_regression: float = 0.15, min_throughput_ratio: float = 0.85) -> dict[str, Any]:
    current_success = float(current.get("success_rate", 0.0))
    baseline_success = float(baseline.get("success_rate", 0.0))
    current_p95 = float(current.get("p95_ms", 0.0))
    baseline_p95 = float(baseline.get("p95_ms", 0.0))
    current_rps = float(current.get("throughput_rps", 0.0))
    baseline_rps = float(baseline.get("throughput_rps", 0.0))
    checks = [
        {"name": "success_rate", "actual": current_success, "threshold": baseline_success, "operator": ">=", "passed": current_success >= baseline_success},
        {"name": "p95_ms", "actual": current_p95, "threshold": round(baseline_p95 * (1 + max_p95_regression), 2), "operator": "<=", "passed": baseline_p95 > 0 and current_p95 <= baseline_p95 * (1 + max_p95_regression)},
        {"name": "throughput_rps", "actual": current_rps, "threshold": round(baseline_rps * min_throughput_ratio, 4), "operator": ">=", "passed": baseline_rps > 0 and current_rps >= baseline_rps * min_throughput_ratio},
    ]
    return {"passed": all(row["passed"] for row in checks), "concurrency": int(current.get("concurrency", 0)), "checks": checks}


def find_stage(report: dict[str, Any], concurrency: int) -> dict[str, Any]:
    matches = [row for row in report.get("stages", []) if int(row.get("concurrency", 0)) == concurrency]
    if len(matches) != 1:
        raise ValueError(f"expected one concurrency={concurrency} stage, found {len(matches)}")
    return matches[0]


def evaluate_report(report: dict[str, Any], baseline: dict[str, Any], *, max_p95_regression: float = 0.15, min_throughput_ratio: float = 0.85) -> dict[str, Any]:
    concurrency = int(baseline["concurrency"])
    stage = find_stage(report, concurrency)
    result = compare_stage(stage, baseline, max_p95_regression=max_p95_regression, min_throughput_ratio=min_throughput_ratio)
    result.update({"schema_version": "1.0", "baseline_id": baseline.get("baseline_id", ""), "source_report_passed": bool(report.get("passed"))})
    result["passed"] = bool(result["passed"] and report.get("passed"))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare an online-load report with a stable performance baseline")
    parser.add_argument("--report", required=True)
    parser.add_argument("--baseline", default="evals/baselines/online-load-10-baseline.json")
    parser.add_argument("--max-p95-regression", type=float, default=0.15)
    parser.add_argument("--min-throughput-ratio", type=float, default=0.85)
    parser.add_argument("--output", default="")
    args = parser.parse_args()
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    result = evaluate_report(report, baseline, max_p95_regression=args.max_p95_regression, min_throughput_ratio=args.min_throughput_ratio)
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered, encoding="utf-8")
    print(rendered)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())