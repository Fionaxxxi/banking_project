import sys
from pathlib import Path

import openpyxl
from openpyxl.worksheet._read_only import ReadOnlyWorksheet

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from parsers.xlsx_parser import XlsxParser


def test_blank_rows_preserve_source_coordinates_and_formulas(tmp_path, monkeypatch):
    path = tmp_path / "report.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Group's results"
    ws.append([])
    ws.append(["Metric", "Value"])
    ws.append([])
    ws.append(["Profit", 32309])
    ws.append(["Calculated", "=B4*2"])
    wb.save(path)
    wb.close()

    def reject_random_access(*args, **kwargs):
        raise AssertionError("read-only sheets must be streamed, not reopened per cell")

    monkeypatch.setattr(ReadOnlyWorksheet, "cell", reject_random_access)
    doc = XlsxParser().parse(str(path))
    table = next(block for block in doc.content_blocks if block.table_id)
    assert table.headers == ["Metric", "Value"]
    assert table.rows == [["Profit", "32309"], ["Calculated", ""]]
    profit = next(cell for cell in table.cells if cell.raw_value == "32309")
    assert profit.cell_range == "'Group''s results'!B4"
    assert profit.source_ref == profit.cell_range
    formula = next(cell for cell in table.cells if cell.formula)
    assert formula.formula == "=B4*2"
    assert formula.cell_range == "'Group''s results'!B5"
    assert formula.raw_value == ""


def test_chunk_locations_include_real_header_and_data_after_blank_rows(tmp_path):
    from pipeline.chunker import chunk_from_blocks
    path=tmp_path/'headers.xlsx'
    wb=openpyxl.Workbook();ws=wb.active;ws.title='Results'
    ws.append([]);ws.append(['Metric','Value']);ws.append([]);ws.append(['Profit',42]);wb.save(path);wb.close()
    doc=XlsxParser().parse(str(path))
    chunks=chunk_from_blocks(doc.content_blocks,'d',chunk_size=80,semantic_embedder=False)
    table=next(c for c in chunks if c.chunk_type=='table')
    assert "'Results'!A2:B2" in table.cell_range
    assert "'Results'!A4:B4" in table.cell_range
    assert table.metadata['source_cell_range']=="'Results'!A2:B4"
    assert 'Worksheet opening rows' not in table.text
