"""M2 opt-in parser; never mutates legacy originals or active indexes."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import subprocess
import time

from models.document import Document, ContentBlock, BlockType, CellIR
from parsing.contracts import ParseRequest, ParseResult, PageIR, Region, ParsedBlock, CellV2, TableArtifact
from parsing.quality import normalize, assess_cells, text_quality
from parsing.ocr import TesseractOCR, duplicate


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def page_region(page, bbox):
    import fitz
    native = fitz.Rect(bbox)
    rect = (native * page.rotation_matrix) & page.rect
    if rect.is_empty:
        return None
    return Region(page_number=page.number+1, bbox=(rect.x0/page.rect.width, rect.y0/page.rect.height,
                  rect.x1/page.rect.width, rect.y1/page.rect.height), native_bbox=tuple(native))


def table_artifact(block, request, backend):
    matrix = ([block.headers] if block.headers else []) + block.rows
    columns = max(map(len, matrix), default=0)
    tid = block.table_id
    old_cells = {(c.row_index, c.column_index): c for c in block.cells}
    cells = []
    covered = set()
    for ri, row in enumerate(matrix):
        for ci, raw in enumerate(row):
            if (ri,ci) in covered:
                continue
            old = old_cells.get((ri, ci))
            value, kind, error = normalize(raw, bool(old and old.formula))
            source = old.source_ref if old and old.source_ref else f'{tid}:R{ri}:C{ci}'
            if old is None and ri==0 and block.metadata.get('header_cell_range'):
                from openpyxl.utils import get_column_letter
                import re
                address=block.metadata['header_cell_range']
                match=re.search(r'!([A-Z]+)(\d+)',address)
                if match:source=address.rsplit('!',1)[0]+'!'+get_column_letter(ci+1)+match[2]
            region = old.metadata.get('region') if old else None
            rs,cs = old.metadata.get('span',(1,1)) if old else (1,1)
            if old is None and ri==0:rs,cs=block.metadata.get('header_spans',{}).get(str(ci),(rs,cs))
            covered.update((r,c) for r in range(ri,ri+rs) for c in range(ci,ci+cs))
            cells.append(CellV2(cell_id=f'{tid}:r{ri}:c{ci}', row_index=ri, column_index=ci,row_span=rs,column_span=cs,
                raw_text=raw, normalized_value=value, value_type=kind, normalization_error=error,
                row_header_path=[row[0]] if row and ci else [],
                column_header_path=[block.headers[ci]] if block.headers and ci < len(block.headers) else [],
                region=region, source_ref=source))
    quality = assess_cells(cells, len(matrix), columns, any(len(r) != columns for r in matrix))
    if block.metadata.get('extraction_method')=='ocr':
        quality['warnings'].append('ocr_table_requires_review')
        if quality['acceptance']=='accepted':quality['acceptance']='review'
    if backend == 'pymupdf' and any(c.region is None for c in cells):
        quality['warnings'].append('missing_cell_geometry')
        if quality['acceptance'] == 'accepted':
            quality['acceptance'] = 'review'
    header_count=int(bool(block.headers))
    if header_count and len(matrix)>=3 and any(c.row_index==0 and c.column_span>1 for c in cells):
        header_count=2
        quality['header_method']='native_span_two_level'
    for cell in cells:
        cell.column_header_path=[header.raw_text for header in cells if header.row_index<header_count and
            header.column_index<=cell.column_index<header.column_index+header.column_span and header.raw_text]
    return TableArtifact(table_id=tid, document_version_id=request.document_version_id, parser_name=backend,
        cells=cells, row_count=len(matrix), column_count=columns, header_row_count=header_count,
        regions=block.metadata.get('source_regions', []),caption=block.metadata.get('caption'),units=[block.unit] if block.unit else [],
        quality_evidence=quality, acceptance=quality['acceptance'])


class ParseService:
    def __init__(self, ocr=None, *, isolate_pages=False, page_only=None):
        self.ocr = ocr if ocr is not None else TesseractOCR()
        self.isolate_pages, self.page_only = isolate_pages, page_only

    def parse(self, file_path: str, request: ParseRequest, *, preview_directory: Path | None = None):
        """Trusted worker API. File/output paths never come from a public request."""
        start = time.monotonic()
        path = Path(file_path)
        content_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        pages, blocks, diagnostics = [], [], []
        total = None
        backend = path.suffix.lower().lstrip('.')
        if backend in {'png','jpg','jpeg','webp'}:
            import tempfile,fitz,io
            from PIL import Image,ImageOps
            with Image.open(path) as original:
                if getattr(original,'n_frames',1)!=1:raise ValueError('unsupported_animated_image')
                if original.width*original.height>request.budget.max_page_pixels:raise ValueError('parse_image_pixel_budget_exceeded')
                orientation=original.getexif().get(274,1);original_size=original.size
                image=ImageOps.exif_transpose(original).convert('RGB');buffer=io.BytesIO();image.save(buffer,format='PNG')
            with tempfile.TemporaryDirectory(prefix='image-parse-') as directory:
                pdfpath=Path(directory)/'image.pdf'
                with fitz.open() as pdf:
                    page=pdf.new_page(width=image.width*72/request.budget.dpi,height=image.height*72/request.budget.dpi)
                    page.insert_image(page.rect,stream=buffer.getvalue());pdf.save(pdfpath)
                pages,blocks,total=self._pdf(pdfpath,request,preview_directory,start)
            for page in pages:
                page.image_transform=dict(operation='exif_transpose',original_orientation=orientation,original_size=original_size,corrected_size=image.size,source_unit='pixel')
                for region in page.image_regions:region.native_bbox=None
            document=Document.from_file_path(str(path),'',content_blocks=blocks)
            backend='image-ocr'
        elif backend == 'pdf':
            backend = 'pymupdf'
            pages, blocks, total = self._pdf(path, request, preview_directory, start)
            from parsers.pdf_parser import PDFParser
            sizes = sorted(b.level/100 for b in blocks if b.block_type == BlockType.PARAGRAPH and b.level > 0)
            median = sizes[len(sizes)//2] if sizes else 11
            for block in blocks:
                if block.block_type == BlockType.PARAGRAPH and block.metadata.get('extraction_method') != 'ocr':
                    PDFParser._promote_to_heading(block, median)
            document = Document.from_file_path(str(path), '', content_blocks=blocks)
        else:
            from parsing.office import preflight,merged_spans
            preflight(path,request.budget.max_cells)
            from parsers.registry import parse_file
            document = parse_file(str(path))
            if isinstance(document, list):
                if len(document) != 1:
                    raise ValueError('multiple_documents_require_explicit_ingestion')
                document = document[0]
            merged_spans(document,path)
            blocks = document.content_blocks
            if not blocks and document.content:
                blocks = [ContentBlock(block_type=BlockType.PARAGRAPH, text=document.content)]
        parsed_blocks, tables = [], []
        section_path=[]
        for order, block in enumerate(blocks):
            if block.block_type==BlockType.HEADING:
                section_path=section_path[:max(0,(block.level or 1)-1)]+[block.text]
            block.section_path=list(section_path)
            block.block_id = f'{request.document_version_id}:{request.parse_run_id}:block:{order}'
            if block.block_type == BlockType.TABLE:
                block.table_id = f'{request.document_version_id}:{request.parse_run_id}:table:{len(tables)}'
                tables.append(table_artifact(block, request, backend))
                block.metadata['table_acceptance'] = tables[-1].acceptance
            regions = block.metadata.get('source_regions', [])
            anchor = block.metadata.get('source_cell_range') or (f'block:{order}' if total is None else None)
            parsed_blocks.append(ParsedBlock(block_id=block.block_id, block_type=block.block_type.value,
                display_text=block.to_markdown(), index_text=block.to_markdown(), reading_order=order,
                section_path=block.section_path, regions=regions, native_anchor=anchor,
                location_status='available' if regions else ('native_anchor' if anchor else 'unavailable'),
                extraction_method=block.metadata.get('extraction_method', 'native'),
                table_id=block.table_id or None))
        failed = [p.page_number for p in pages if p.status in {'failed', 'budget_exceeded'}]
        processed = [p.page_number for p in pages if p.page_number not in failed]
        review = bool(failed or any(p.status == 'needs_review' for p in pages) or any(t.acceptance!='accepted' for t in tables))
        acceptance = 'failed' if not parsed_blocks else ('needs_review' if review else 'accepted')
        sources = list(sorted(Path(__file__).parent.glob('*.py')))
        # Include reused parser helpers, not just the new orchestration module.
        sources.extend(sorted((Path(__file__).parents[1]/'parsers').glob('*.py')))
        import importlib.metadata
        versions = {}
        for dependency in ('PyMuPDF', 'python-docx', 'openpyxl', 'pydantic','Pillow'):
            try:
                versions[dependency] = importlib.metadata.version(dependency)
            except importlib.metadata.PackageNotFoundError:
                versions[dependency] = 'unavailable'
        config = dict(profile=request.parser_profile, budget=request.budget.model_dump(), ocr=self.ocr.name,
                      ocr_language=getattr(self.ocr, 'language', None), ocr_model_fingerprint=getattr(self.ocr, 'model_fingerprint', None),
                      usable_character_minimum=40, minimum_ocr_confidence=.5)
        from parsing.tables import continuation_links
        result = ParseResult(document_id=request.document_id, document_version_id=request.document_version_id,
            parse_run_id=request.parse_run_id, content_hash=content_hash,
            parser_fingerprint=fingerprint(dict(sources={str(p.relative_to(Path(__file__).parents[1])): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}, dependencies=versions)),
            config_fingerprint=fingerprint(config),
            pages=pages, blocks=parsed_blocks, tables=tables, table_continuations=continuation_links(tables),total_pages=total,
            figures=[dict(figure_id=f'{request.document_version_id}:{request.parse_run_id}:page:{p.page_number}:figure:{i}',regions=[r.model_dump()],caption=None,preview_ref=p.preview_ref,interpretation=None) for p in pages for i,r in enumerate(p.image_regions)],
            processed_pages=processed, failed_pages=failed,
            coverage_status=('partial' if failed else 'complete') if total is not None else 'not_paginated',
            acceptance=acceptance, diagnostics=diagnostics, elapsed_ms=(time.monotonic()-start)*1000)
        document.doc_id = request.document_id
        document.content_blocks = blocks
        document.content = '\n\n'.join(b.to_markdown() for b in blocks if not b.is_empty)
        document.metadata['parse_result_v2'] = result.model_dump(mode='json')
        return document, result

    def _pdf(self, path, request, previews, start):
        import fitz
        from parsers.pdf_parser import PDFParser
        pages, blocks, pixels = [], [], 0
        budget = request.budget
        with fitz.open(path) as pdf:
            if pdf.needs_pass:
                raise ValueError('encrypted_document')
            total = len(pdf)
            for page in pdf:
                if self.page_only is not None and page.number+1 != self.page_only:
                    continue
                info = PageIR(page_number=page.number+1, width_pt=page.rect.width, height_pt=page.rect.height,
                    rotation=page.rotation, cropbox=tuple(page.cropbox), native_to_preview=tuple(page.rotation_matrix), status='processed')
                pages.append(info)
                if page.number >= budget.max_pages or time.monotonic()-start >= budget.timeout_seconds:
                    info.status = 'budget_exceeded'
                    info.diagnostics.append(dict(code='parse_budget_exceeded'))
                    continue
                if self.isolate_pages:
                    from parsing.isolation import extract_page
                    try:
                        remaining = budget.timeout_seconds-(time.monotonic()-start)
                        if budget.max_total_pixels-pixels<10000:
                            info.status='budget_exceeded';info.diagnostics.append(dict(code='total_pixel_budget_exceeded'));continue
                        child_request = request.model_copy(deep=True)
                        child_request.budget.max_total_pixels = max(10000, budget.max_total_pixels-pixels)
                        data = extract_page(path, child_request, previews, page.number+1,
                            min(remaining, budget.page_timeout_seconds), getattr(self.ocr, 'tessdata', None))
                        pages[-1] = PageIR.model_validate(data['pages'][0])
                        blocks.extend(ContentBlock.model_validate(b) for b in data['blocks'])
                        pixels += data['pixels']
                    except subprocess.TimeoutExpired:
                        info.status = 'failed'
                        info.diagnostics.append(dict(code='page_timeout'))
                    except Exception as exc:
                        info.status = 'failed'
                        info.diagnostics.append(dict(code='page_worker_failed', error_type=type(exc).__name__))
                    continue
                page_blocks = []
                try:
                    native = page.get_text('dict', flags=fitz.TEXT_PRESERVE_WHITESPACE)
                    for raw in native.get('blocks', []):
                        if raw.get('type') != 0:
                            continue
                        block = PDFParser._block_to_content_block(raw)
                        region = page_region(page, raw['bbox'])
                        if block and region:
                            block.page_number = page.number+1
                            block.metadata.update(source_regions=[region.model_dump()], extraction_method='native',font_size_pt=block.level/100)
                            page_blocks.append(block)
                    images = [fitz.Rect(i['bbox']) for i in page.get_image_info()]
                    image_regions=[r for rect in images if (r:=page_region(page,rect))]
                    info.image_regions=image_regions
                    coverage=min(1,sum((r.bbox[2]-r.bbox[0])*(r.bbox[3]-r.bbox[1]) for r in image_regions))
                    quality = text_quality('\n'.join(b.text for b in page_blocks), coverage)
                    info.text_quality = quality
                    try:
                        from parsing.tables import native_tables, spans
                        for ti, table in enumerate(native_tables(page,info.diagnostics)):
                            block = PDFParser._table_to_content_block(table)
                            if not block:
                                info.diagnostics.append(dict(code='table_extraction_empty', table_index=ti))
                                continue
                            region = page_region(page, table.bbox)
                            block.page_number = page.number+1
                            block.metadata['source_regions'] = [region.model_dump()] if region else []
                            # Caption/unit are copied only from adjacent original text.
                            above=[b for b in page_blocks if b.metadata.get('source_regions') and
                                   0<=table.bbox[1]-b.metadata['source_regions'][0]['native_bbox'][3]<=65]
                            if above:
                                import re
                                block.metadata['caption']=above[-1].text
                                unit=re.search(r'\b(?:USD|GBP|EUR|dollars|pounds)\s+(?:millions?|billions?|thousands?)\b',above[-1].text,re.I)
                                if unit:block.unit=unit[0]
                            geometry = table.rows
                            matrix = ([block.headers] if block.headers else []) + block.rows
                            block.cells = []
                            for ri, row in enumerate(matrix):
                                for ci, raw in enumerate(row):
                                    rect = geometry[ri].cells[ci] if ri < len(geometry) and ci < len(geometry[ri].cells) else None
                                    cr = page_region(page, rect) if rect else None
                                    block.cells.append(CellIR(cell_id=f'p{page.number+1}:t{ti}:r{ri}:c{ci}',
                                        row_index=ri, column_index=ci, raw_value=raw,
                                        source_ref=f'page:{page.number+1}:table:{ti}:row:{ri}:column:{ci}',
                                        metadata={'region': cr.model_dump(),'span':spans(table,ri,ci)} if cr else {}))
                            page_blocks.append(block)
                    except Exception as exc:
                        info.diagnostics.append(dict(code='table_backend_failed', error_type=type(exc).__name__))
                    needs_ocr = bool(quality['ocr_reasons'])
                    render_pixels = int(page.rect.width*budget.dpi/72+1)*int(page.rect.height*budget.dpi/72+1)
                    if previews is not None or needs_ocr:
                        if render_pixels > budget.max_page_pixels or pixels+render_pixels > budget.max_total_pixels:
                            info.status = 'needs_review'
                            info.diagnostics.append(dict(code='render_pixel_budget_exceeded'))
                        else:
                            pix = page.get_pixmap(dpi=budget.dpi, alpha=False)
                            pixels += pix.width*pix.height
                            info.text_quality['rendered_pixels'] = pix.width*pix.height
                            png = pix.tobytes('png')
                            if previews is not None:
                                previews.mkdir(parents=True, exist_ok=True)
                                name = f'{request.parse_run_id}-page-{page.number+1}.png'
                                # Trusted worker-generated artifact name, independent of filename.
                                name = hashlib.sha256(name.encode()).hexdigest()+'.png'
                                (previews/name).write_bytes(png)
                                info.preview_ref, info.preview_status = name, 'available'
                            if needs_ocr:
                                self._ocr_page(page, png, pix.width, pix.height, page_blocks, info, request, start)
                except Exception as exc:
                    info.status = 'failed'
                    info.diagnostics.append(dict(code='page_parse_failed', error_type=type(exc).__name__))
                # Logical reading order follows the unrotated text frame. Preview
                # geometry stays rotated: sorting preview y would reverse or
                # interleave lines on 90/180/270-degree pages.
                for block in page_blocks:
                    regions=block.metadata.get('source_regions',[])
                    if regions and page.rotation:
                        a,b,c,d=regions[0]['bbox']
                        rect=fitz.Rect(a*page.rect.width,b*page.rect.height,c*page.rect.width,d*page.rect.height)*page.derotation_matrix
                        frame=page.rect*page.derotation_matrix
                        block.metadata['reading_bbox']=((rect.x0-frame.x0)/frame.width,(rect.y0-frame.y0)/frame.height,(rect.x1-frame.x0)/frame.width,(rect.y1-frame.y0)/frame.height)
                from parsing.layout import reading_order
                page_blocks=reading_order(page_blocks)
                blocks.extend(page_blocks)
        return pages, blocks, total

    def _ocr_page(self, page, png, width, height, blocks, info, request, start):
        if not self.ocr.available():
            info.status = 'needs_review'
            info.diagnostics.append(dict(code='ocr_backend_unavailable', backend=self.ocr.name))
            return
        timeout = min(request.budget.page_timeout_seconds, request.budget.timeout_seconds-(time.monotonic()-start))
        if timeout <= 0:
            info.status = 'needs_review'
            info.diagnostics.append(dict(code='ocr_budget_exceeded'))
            return
        try:
            from parsing.layout import merge_regions
            from PIL import Image
            import io
            boxes=[]
            for image in page.get_image_info():
                region=page_region(page,image['bbox'])
                if region:boxes.append(region.bbox)
            for block in blocks:
                if text_quality(block.text)['abnormal_ratio']>.03:
                    boxes.extend(r['bbox'] for r in block.metadata.get('source_regions',[]))
            boxes=merge_regions(boxes) or [(0,0,1,1)]
            image=Image.open(io.BytesIO(png)).convert('RGB');words=[];ocr_started=time.monotonic()
            for a,b,c,d in boxes:
                import math
                x0,y0=max(0,math.floor(a*width)),max(0,math.floor(b*height))
                x1,y1=min(width,math.ceil(c*width)),min(height,math.ceil(d*height))
                cropped=image.crop((x0,y0,x1,y1));buffer=io.BytesIO();cropped.save(buffer,format='PNG')
                if page.rotation:
                    buffer=io.BytesIO();cropped.rotate(page.rotation,expand=True).save(buffer,format='PNG')
                remaining=timeout-(time.monotonic()-ocr_started)
                if remaining<=0:raise subprocess.TimeoutExpired('ocr',timeout)
                for word in self.ocr.recognize(buffer.getvalue(),remaining):
                    def restore(box):
                        x,y,w,h=box;cw,ch=cropped.size
                        if page.rotation==90:x,y,w,h=cw-y-h,x,h,w
                        elif page.rotation==180:x,y=cw-x-w,ch-y-h
                        elif page.rotation==270:x,y,w,h=y,ch-x-w,h,w
                        return (x+x0,y+y0,w,h)
                    word['bbox']=restore(word['bbox'])
                    for token in word.get('tokens',[]):token['bbox']=restore(token['bbox'])
                    words.append(word)
            info.diagnostics.append(dict(code='ocr_regions',attempted_regions=boxes,backend=self.ocr.name))
            native = [(b.text, r['bbox']) for b in blocks for r in b.metadata.get('source_regions', []) if b.block_type != BlockType.TABLE and text_quality(b.text)['abnormal_ratio']<=.03]
            added, duplicates = 0, 0
            for word in words:
                x, y, w, h = word['bbox']
                bbox = (max(0,x/width), max(0,y/height), min(1,(x+w)/width), min(1,(y+h)/height))
                confidence = word.get('confidence')
                if (confidence is not None and confidence < .5) or w <= 0 or h <= 0:
                    continue
                if duplicate(word['text'], bbox, native):
                    duplicates += 1
                    continue
                # Replacement requires recovered geometry to contain the entire
                # unreliable native block; a small OCR line cannot erase a page.
                for old in list(blocks):
                    if text_quality(old.text)['abnormal_ratio']<=.03:continue
                    for old_region in old.metadata.get('source_regions',[]):
                        a,b,c,d=old_region['bbox']
                        if bbox[0]<=a and bbox[1]<=b and bbox[2]>=c and bbox[3]>=d and text_quality(word['text'])['abnormal_ratio']==0:
                            blocks.remove(old)
                            info.diagnostics.append(dict(code='low_quality_native_replaced',original_text=old.text,original_region=old_region))
                            break
                region = Region(page_number=page.number+1, bbox=bbox)
                blocks.append(ContentBlock(block_type=BlockType.PARAGRAPH, text=word['text'], page_number=page.number+1,
                    metadata=dict(source_regions=[region.model_dump()], extraction_method='ocr', ocr_confidence=confidence,
                                  confidence_status='unavailable' if confidence is None else 'backend_reported')))
                added += 1
            after = text_quality('\n'.join(b.text for b in blocks if b.block_type != BlockType.TABLE))
            from parsing.tables import ocr_table
            candidate=ocr_table(words,page.number+1,width,height)
            if candidate:
                blocks.append(candidate)
                info.diagnostics.append(dict(code='ocr_table_candidate_requires_review',backend='ocr-alignment-candidate'))
            info.diagnostics.append(dict(code='ocr_completed' if words else 'ocr_empty', backend=self.ocr.name,
                                         added_blocks=added, duplicates_removed=duplicates, quality_after=after))
            if not words or after['usable_characters'] < 40 or after['abnormal_ratio'] > .03:
                info.status = 'needs_review'
        except subprocess.TimeoutExpired:
            info.status = 'needs_review'
            info.diagnostics.append(dict(code='ocr_timeout', backend=self.ocr.name))
        except Exception as exc:
            info.status = 'needs_review'
            info.diagnostics.append(dict(code='ocr_failed', backend=self.ocr.name, error_type=type(exc).__name__))
