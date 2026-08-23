import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "data-pipeline"))

from parsers.csv_parser import CsvParser


def test_csv_parser_preserves_table_shape_and_metadata(tmp_path):
    path = tmp_path / "metrics.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerows([["指标", "2025", "单位"], ["收入", "100", "亿元"]])
    doc = CsvParser().parse(str(path))
    table = doc.content_blocks[0]
    assert table.table_id == "csv:1"
    assert table.headers == ["指标", "2025", "单位"]
    assert table.rows == [["收入", "100", "亿元"]]
    assert doc.metadata["source_type"] == "csv"
