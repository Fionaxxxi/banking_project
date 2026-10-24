"""Isolated real English scan OCR, never connects to a business knowledge base."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import fitz

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/p) for p in ('data-pipeline', 'toolset', 'data-persistence')]
from parsing.service import ParseService
from parsing.contracts import ParseRequest
from parsing.ocr import PyMuPDFOCR


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tessdata', type=Path, default=ROOT/'models/tessdata')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    with fitz.open() as native:
        page = native.new_page(width=600, height=400)
        page.insert_text((40, 100), 'ACME FINANCIAL REPORT 2025', fontsize=20)
        page.insert_text((40, 160), 'Cash and cash equivalents: 12,345 million dollars.', fontsize=16)
        page.insert_text((40, 210), 'Total liabilities: 6,789 million dollars.', fontsize=16)
        png = page.get_pixmap(dpi=150).tobytes('png')
        with fitz.open() as scan:
            page = scan.new_page(width=600, height=400)
            page.insert_image(page.rect, stream=png)
            scan.save(args.output/'scan.pdf')
    request = ParseRequest(document_id='m2-scan-fixture', document_version_id='m2-scan-v1',
        parse_run_id='m2-real-ocr', source_object_ref='isolated-fixture', trace_id='m2-real-ocr')
    document, result = ParseService(PyMuPDFOCR(args.tessdata)).parse(str(args.output/'scan.pdf'), request,
                                                                                preview_directory=args.output/'previews')
    checks = [dict(name='real_ocr_amounts', passed=all(v in document.content for v in ('12,345', '6,789'))),
              dict(name='explicit_ocr_origin', passed=bool(result.blocks) and all(b.extraction_method == 'ocr' for b in result.blocks)),
              dict(name='all_ocr_regions', passed=bool(result.blocks) and all(b.regions for b in result.blocks)),
              dict(name='page_coverage', passed=result.processed_pages == [1] and not result.failed_pages),
              dict(name='no_fabricated_table', passed=not result.tables),
              dict(name='ocr_backend_completed', passed=any(d['code'] == 'ocr_completed' for d in result.pages[0].diagnostics))]
    (args.output/'parse-result.json').write_text(result.model_dump_json(indent=2), encoding='utf-8')
    models = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in args.tessdata.glob('*.traineddata')}
    report = dict(checks=checks, model_sha256=models, isolated=True, business_store_used=False,
                  acceptance=result.acceptance, parser_fingerprint=result.parser_fingerprint,
                  limitations='Synthetic single-page English scan only; not full M2 acceptance.')
    (args.output/'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(dict(passed=sum(c['passed'] for c in checks), total=len(checks), report=str(args.output/'report.json'))))
    return 0 if all(c['passed'] for c in checks) else 2


if __name__ == '__main__':
    raise SystemExit(main())
