"""Private native parser process, invoked only by trusted ingestion workers."""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).parents[1]))
from parsing.contracts import ParseRequest
from parsing.service import ParseService
from parsing.ocr import PyMuPDFOCR, TesseractOCR


def main():
    p = argparse.ArgumentParser()
    for name in ('source', 'request', 'output', 'previews'):
        p.add_argument('--'+name, required=True)
    p.add_argument('--tessdata')
    p.add_argument('--page', type=int)
    args = p.parse_args()
    request = ParseRequest.model_validate_json(Path(args.request).read_text(encoding='utf-8'))
    engine = PyMuPDFOCR(args.tessdata) if args.tessdata else TesseractOCR()
    service = ParseService(engine, isolate_pages=args.page is None, page_only=args.page)
    try:
        if args.page is not None:
            pages, blocks, total = service._pdf(Path(args.source), request, Path(args.previews), time.monotonic())
            data = dict(pages=[p.model_dump(mode='json') for p in pages], blocks=[b.model_dump(mode='json') for b in blocks],
                        pixels=sum(p.text_quality.get('rendered_pixels', 0) for p in pages))
        else:
            document, result = service.parse(args.source, request, preview_directory=Path(args.previews))
            data = dict(document=document.model_dump(mode='json'), result=result.model_dump(mode='json'))
    except Exception as exc:
        code=str(exc) if str(exc) in {'encrypted_document','parse_expansion_budget_exceeded','parse_cell_budget_exceeded','parse_image_pixel_budget_exceeded','unsupported_animated_image'} else ('corrupt_document' if type(exc).__name__ in {'FileDataError','EmptyFileError','BadZipFile','UnidentifiedImageError'} else 'parser_process_failed')
        data=dict(error_code=code)
    Path(args.output).write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
