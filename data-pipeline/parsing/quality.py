"""Interpretable quality evidence, not a probability of correctness."""
from decimal import Decimal, InvalidOperation
import re
import unicodedata


def normalize(raw, formula=False):
    if formula:
        return None, 'formula', 'formula_result_not_verified'
    text = raw.strip()
    if not text:
        return None, 'empty', None
    value = text.replace('\u00a0', '').replace('−', '-')
    kind = 'percent' if value.endswith('%') else 'number'
    value = value.removesuffix('%').strip()
    if value.startswith('(') and value.endswith(')'):
        value = '-' + value[1:-1].strip()
    # Symbols remain in raw_text; no guessed currency/unit/scale conversion.
    value = re.sub(r'^([+-]?)[£$€]\s*', r'\1', value)
    if ',' in value and not re.fullmatch(r'[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?', value):
        return None, 'text', 'ambiguous_number_separators'
    value = value.replace(',', '')
    if not re.fullmatch(r'[-+]?\d+(?:\.\d+)?', value):
        return None, 'text', 'not_unambiguous_numeric_literal'
    try:
        return str(Decimal(value)), kind, None
    except InvalidOperation:
        return None, 'text', 'invalid_decimal'


def text_quality(text, image_coverage=0.0):
    useful = sum(ch.isalnum() for ch in text)
    bad = sum(ch == '\ufffd' or (unicodedata.category(ch) == 'Cc' and ch not in '\n\r\t') for ch in text)
    ratio = bad / max(1, len(text))
    reasons = []
    if useful == 0:
        reasons.append('empty_text')
    elif useful < 40:
        reasons.append('low_character_count')
    if ratio > .03:
        reasons.append('abnormal_characters')
    if image_coverage >= .25:
        reasons.append('image_regions_require_inspection')
    return dict(usable_characters=useful, abnormal_ratio=round(ratio, 5), image_coverage=round(image_coverage, 5), ocr_reasons=reasons)


def assess_cells(cells, rows, columns, ragged=False):
    warnings = []
    occupied = set()
    for cell in cells:
        if not cell.source_ref:
            warnings.append('missing_cell_provenance')
        if cell.row_index + cell.row_span > rows or cell.column_index + cell.column_span > columns:
            warnings.append('span_out_of_bounds')
            continue
        for r in range(cell.row_index, cell.row_index + cell.row_span):
            for c in range(cell.column_index, cell.column_index + cell.column_span):
                if (r, c) in occupied:
                    warnings.append('overlapping_cells')
                occupied.add((r, c))
    if ragged:
        warnings.append('ragged_rows')
    if any(c.value_type == 'formula' and c.normalized_value is None for c in cells):
        warnings.append('unverified_formula')
    if not cells or not rows or not columns:
        warnings.append('empty_table')
    coverage = len(occupied) / (rows * columns) if rows and columns else 0
    if coverage < 1:
        warnings.append('incomplete_cell_coverage')
    acceptance = 'rejected' if {'overlapping_cells', 'span_out_of_bounds', 'empty_table'} & set(warnings) else ('review' if warnings else 'accepted')
    return dict(acceptance=acceptance, warnings=sorted(set(warnings)), rectangular_coverage=coverage,
                nonempty_ratio=sum(bool(c.raw_text.strip()) for c in cells)/max(1, len(cells)),
                score_semantics='structural_checks_only_not_correctness_probability')
