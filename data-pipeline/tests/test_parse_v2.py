import subprocess
import fitz
import pytest
from pydantic import ValidationError
from parsing.contracts import ParseRequest, ParseBudget, Region, CellV2
from parsing.quality import normalize, assess_cells
from parsing.service import ParseService, page_region
from parsing.chunks import chunk_parsed_document


def request(**budget):
    return ParseRequest(document_id='doc', document_version_id='version', parse_run_id='run',
                        source_object_ref='internal-object', trace_id='trace', budget=ParseBudget(**budget))


class MissingOCR:
    name = 'missing-test-backend'
    def available(self): return False


def pdf_file(tmp_path, texts, rotation=0):
    path = tmp_path/'report.pdf'
    with fitz.open() as pdf:
        for text in texts:
            page = pdf.new_page()
            if text:
                page.insert_text((40, 100), text)
            page.set_rotation(rotation)
        pdf.save(path)
    return path


def test_native_text_preview_and_chunk_location(tmp_path):
    text = 'Enterprise cash and cash equivalents were 12,345 million at year end. Source facts are preserved.'
    path = pdf_file(tmp_path, [text], 90)
    doc, result = ParseService(MissingOCR()).parse(str(path), request(), preview_directory=tmp_path/'previews')
    assert result.acceptance == 'accepted'
    assert result.processed_pages == [1] and result.failed_pages == []
    assert result.pages[0].rotation == 90
    assert (tmp_path/'previews'/result.pages[0].preview_ref).is_file()
    assert text in doc.content
    assert result.blocks[0].regions[0].native_bbox is not None
    chunks = chunk_parsed_document(doc, result, semantic_embedder=False)
    assert chunks[0].metadata['source_regions'][0]['page_number'] == 1
    assert chunks[0].metadata['source_spans'][0]['unit'] == 'unicode_code_point'


def test_every_budget_skipped_page_is_accounted_for(tmp_path):
    path = pdf_file(tmp_path, ['A valid financial statement with enough native content for reliable extraction.']*3)
    _, result = ParseService(MissingOCR()).parse(str(path), request(max_pages=1))
    assert result.total_pages == 3 and result.processed_pages == [1] and result.failed_pages == [2, 3]
    assert result.coverage_status == 'partial' and result.acceptance == 'needs_review'
    assert len(result.pages) == 3


def test_header_only_native_text_does_not_hide_scan_or_missing_ocr(tmp_path):
    path = pdf_file(tmp_path, ['Header'])
    _, result = ParseService(MissingOCR()).parse(str(path), request())
    assert result.acceptance == 'needs_review'
    assert any(d['code'] == 'ocr_backend_unavailable' for d in result.pages[0].diagnostics)


def test_ocr_timeout_is_diagnostic_not_success(tmp_path):
    class Slow(MissingOCR):
        def available(self): return True
        def recognize(self, png, timeout): raise subprocess.TimeoutExpired('ocr', timeout)
    path = pdf_file(tmp_path, ['Header'])
    _, result = ParseService(Slow()).parse(str(path), request())
    assert result.acceptance == 'needs_review'
    assert any(d['code'] == 'ocr_timeout' for d in result.pages[0].diagnostics)


def test_empty_ocr_is_not_accepted(tmp_path):
    class Empty(MissingOCR):
        def available(self): return True
        def recognize(self, png, timeout): return []
    _, result = ParseService(Empty()).parse(str(pdf_file(tmp_path, ['Header'])), request())
    assert result.acceptance == 'needs_review'


@pytest.mark.parametrize('rotation', [0, 90, 180, 270])
def test_crop_and_rotation_map_to_preview(rotation):
    with fitz.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        page.set_cropbox(fitz.Rect(40, 50, 540, 750))
        page.set_rotation(rotation)
        region = page_region(page, (20, 30, 120, 80))
        displayed = fitz.Rect(20, 30, 120, 80)*page.rotation_matrix
        assert region.bbox == pytest.approx((displayed.x0/page.rect.width, displayed.y0/page.rect.height,
                                             displayed.x1/page.rect.width, displayed.y1/page.rect.height))


@pytest.mark.parametrize('bbox', [(0, 0, 2, 1), (.5, .5, .2, .9), (0, 0, 0, 1), (0, 0, float('nan'), 1)])
def test_invalid_regions_rejected(bbox):
    with pytest.raises(ValidationError): Region(page_number=1, bbox=bbox)


@pytest.mark.parametrize('raw,value,kind', [('1,234', '1234', 'number'), ('(2,345.50)', '-2345.50', 'number'), ('12.5%', '12.5', 'percent'), ('$25.00', '25.00', 'number')])
def test_original_numbers_normalize_without_overwriting(raw, value, kind):
    assert normalize(raw) == (value, kind, None)


def test_ambiguous_numbers_and_formulas_are_not_accepted_values():
    assert normalize('1,23')[0] is None
    assert normalize('=SUM(A1:A2)', formula=True) == (None, 'formula', 'formula_result_not_verified')


def test_invalid_spans_are_rejected_not_averaged_into_a_score():
    cell = CellV2(cell_id='c', row_index=0, column_index=0, row_span=5000000,
                  raw_text='100', value_type='number', source_ref='R1C1')
    assert assess_cells([cell], 1, 1)['acceptance'] == 'rejected'


def test_text_has_no_fabricated_table_quality_score(tmp_path):
    path = tmp_path/'facts.md'
    path.write_text('Annual cash was 100 million.', encoding='utf-8')
    _, result = ParseService(MissingOCR()).parse(str(path), request())
    assert result.coverage_status == 'not_paginated' and result.total_pages is None
    assert result.tables == [] and result.blocks[0].location_status == 'native_anchor'


def test_xlsx_raw_formula_missing_cache_is_reviewed_not_guessed(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Finance'
    ws.append(['Metric', 'Amount'])
    ws.append(['Cash', 1200])
    ws.append(['Total', '=SUM(B2:B2)'])
    path = tmp_path/'finance.xlsx'
    wb.save(path)
    _, result = ParseService(MissingOCR()).parse(str(path), request())
    table = result.tables[0]
    assert table.acceptance == 'review'
    formula = next(c for c in table.cells if c.value_type == 'formula')
    assert formula.normalized_value is None and formula.source_ref == "'Finance'!B3"
    assert result.total_pages is None


def test_cell_geometry_and_original_text_survive_native_table(tmp_path):
    path = tmp_path/'table.pdf'
    with fitz.open() as pdf:
        page = pdf.new_page()
        for y in (100, 130, 160): page.draw_line((40, y), (300, y))
        for x in (40, 170, 300): page.draw_line((x, 100), (x, 160))
        for x, y, text in [(50, 120, 'Metric'), (180, 120, 'Amount'), (50, 150, 'Cash'), (180, 150, '1,234')]:
            page.insert_text((x, y), text)
        pdf.save(path)
    _, result = ParseService(MissingOCR()).parse(str(path), request())
    assert len(result.tables) == 1
    table = result.tables[0]
    assert table.acceptance == 'accepted'
    cell = next(c for c in table.cells if c.raw_text == '1,234')
    assert cell.normalized_value == '1234' and cell.region.page_number == 1
    assert cell.region.native_bbox is not None
