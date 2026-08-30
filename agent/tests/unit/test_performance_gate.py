from __future__ import annotations
import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "deploy"))
import performance_gate

pytestmark = pytest.mark.no_storage

BASELINE = {"baseline_id": "load-10", "concurrency": 10, "success_rate": 1.0, "p95_ms": 1000.0, "throughput_rps": 2.0}


def test_performance_gate_passes_within_regression_budget() -> None:
    report = {"passed": True, "stages": [{"concurrency": 10, "success_rate": 1.0, "p95_ms": 1100.0, "throughput_rps": 1.8}]}
    result = performance_gate.evaluate_report(report, BASELINE)
    assert result["passed"] is True


@pytest.mark.parametrize("field,value", [("success_rate", 0.99), ("p95_ms", 1200.0), ("throughput_rps", 1.6)])
def test_performance_gate_rejects_each_regression(field: str, value: float) -> None:
    stage = {"concurrency": 10, "success_rate": 1.0, "p95_ms": 1000.0, "throughput_rps": 2.0}
    stage[field] = value
    result = performance_gate.evaluate_report({"passed": True, "stages": [stage]}, BASELINE)
    assert result["passed"] is False
    assert any(not row["passed"] for row in result["checks"] if row["name"] == field)


def test_performance_gate_requires_unique_baseline_stage() -> None:
    with pytest.raises(ValueError, match="expected one"):
        performance_gate.evaluate_report({"passed": True, "stages": []}, BASELINE)