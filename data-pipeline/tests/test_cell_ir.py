import csv
from parsers.csv_parser import CsvParser


def test_csv_emits_cell_level_ir(tmp_path):
    path = tmp_path / "a.csv"
    with path.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows([["指标", "值"], ["收入", "100"]])
    table = CsvParser().parse(str(path)).content_blocks[0]
    assert len(table.cells) == 2
    assert table.cells[0].column_key == "指标"
    assert table.cells[1].raw_value == "100"
