"""Native-first table routing and conservative continuation links."""
from copy import deepcopy
from parsing.quality import normalize


def ocr_table(lines,page_number,width,height):
    """Geometric OCR candidate only; always requires structural review."""
    from models.document import ContentBlock,BlockType,CellIR
    from parsing.contracts import Region
    # OCR engines may emit each table column as a separate text block. Rebuild
    # rows from token baselines instead of trusting engine block/line IDs.
    aligned=[]
    tokens=[w for line in lines for w in line.get('tokens',[])]
    for word in sorted(tokens,key=lambda w:w['bbox'][1]+w['bbox'][3]/2):
        x,y,w,h=word['bbox'];center=y+h/2
        row=next((row for row in aligned if abs(center-row[0])<=min(h,row[1])*.5),None)
        if row is None:aligned.append([center,h,[word]])
        else:row[2].append(word)
    rows=[]
    for _,_,tokens in aligned:
        words=sorted(tokens,key=lambda w:w['bbox'][0])
        if not words:continue
        height_estimate=sorted(w['bbox'][3] for w in words)[len(words)//2]
        groups=[]
        for word in words:
            if not groups or word['bbox'][0]-(groups[-1][-1]['bbox'][0]+groups[-1][-1]['bbox'][2])>max(width*.035,height_estimate*1.5):groups.append([])
            groups[-1].append(word)
        if len(groups)>=2:rows.append(groups)
    if len(rows)<3:return None
    columns=len(rows[0])
    if any(len(row)!=columns for row in rows):return None
    values=[' '.join(w['text'] for w in group) for row in rows[1:] for group in row[1:]]
    if sum(normalize(v)[1] in {'number','percent'} for v in values)<max(2,len(values)*.7):return None
    matrix=[[' '.join(w['text'] for w in group) for group in row] for row in rows]
    cells=[];boxes=[]
    for ri,row in enumerate(rows):
        for ci,group in enumerate(row):
            x0=min(w['bbox'][0] for w in group)/width;y0=min(w['bbox'][1] for w in group)/height
            x1=max(w['bbox'][0]+w['bbox'][2] for w in group)/width;y1=max(w['bbox'][1]+w['bbox'][3] for w in group)/height
            region=Region(page_number=page_number,bbox=(max(0,x0),max(0,y0),min(1,x1),min(1,y1)))
            boxes.append(region.bbox)
            cells.append(CellIR(cell_id=f'ocr:{ri}:{ci}',row_index=ri,column_index=ci,raw_value=matrix[ri][ci],
                source_ref=f'page:{page_number}:ocr-row:{ri}:column:{ci}',metadata={'region':region.model_dump()}))
    bbox=(min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes))
    return ContentBlock(block_type=BlockType.TABLE,headers=matrix[0],rows=matrix[1:],cells=cells,page_number=page_number,
        metadata={'extraction_method':'ocr','source_regions':[Region(page_number=page_number,bbox=bbox).model_dump()],'table_backend':'ocr-alignment-candidate'})


def native_tables(page, diagnostics):
    primary = list(page.find_tables())
    diagnostics.append(dict(code='table_backend', backend='pymupdf-lines', candidates=len(primary)))
    if primary:
        return primary
    try:
        candidates = list(page.find_tables(strategy='text', min_words_vertical=3, min_words_horizontal=2))
        accepted = []
        for table in candidates:
            rows = [r for r in table.extract() if any(str(c or '').strip() for c in r)]
            values = [str(v or '').strip() for r in rows[1:] for v in r[1:] if str(v or '').strip()]
            ratio = sum(normalize(v)[1] in {'number', 'percent'} for v in values)/max(1,len(values))
            if len(rows) >= 3 and min(map(len, rows)) >= 2 and ratio >= .7:
                accepted.append(table)
        diagnostics.append(dict(code='table_backend', backend='pymupdf-text', candidates=len(candidates), selected=len(accepted)))
        return accepted
    except Exception as exc:
        diagnostics.append(dict(code='table_fallback_failed', backend='pymupdf-text', error_type=type(exc).__name__))
        return []


def spans(table, ri, ci):
    geometry = table.rows
    rect = geometry[ri].cells[ci]
    if not rect:
        return 1, 1
    # Only actual geometry justifies a span, never an empty value alone.
    xs = sorted({round(r[0], 2) for row in geometry for r in row.cells if r} |
                {round(r[2], 2) for row in geometry for r in row.cells if r})
    ys = sorted({round(r[1], 2) for row in geometry for r in row.cells if r} |
                {round(r[3], 2) for row in geometry for r in row.cells if r})
    columns = max(1, sum(rect[0]-.01 <= x < rect[2]-.01 for x in xs))
    rows = max(1, sum(rect[1]-.01 <= y < rect[3]-.01 for y in ys))
    return rows, columns


def continuation_links(tables):
    """Keep original tables immutable; publish explicit compatible associations.

    A link is not an inferred new value or a replacement for original cell IDs.
    """
    links = []
    ordered = sorted((t for t in tables if t.regions), key=lambda t:(t.regions[0].page_number,t.regions[0].bbox[1]))
    for left, right in zip(ordered, ordered[1:]):
        a,b=left.regions[-1],right.regions[0]
        if b.page_number!=a.page_number+1 or a.bbox[3]<.8 or b.bbox[1]>.2:
            continue
        headers = lambda t: tuple((c.row_index,c.column_index,c.raw_text.casefold()) for c in t.cells if c.row_index<t.header_row_count)
        reasons=[]
        if left.column_count!=right.column_count:reasons.append('column_count_changed')
        if headers(left)!=headers(right):reasons.append('headers_or_period_changed')
        if left.units!=right.units:reasons.append('unit_changed')
        if left.caption!=right.caption:reasons.append('caption_changed')
        if abs(a.bbox[0]-b.bbox[0])>.025 or abs(a.bbox[2]-b.bbox[2])>.025:reasons.append('column_layout_changed')
        # A missing caption/unit is insufficient to prove a continuation.
        if not left.caption or not right.caption or not left.units or not right.units:reasons.append('continuation_identity_unconfirmed')
        links.append(dict(source_table_ids=[left.table_id,right.table_id],status='review' if reasons else 'accepted',
                          reasons=reasons,regions=[a.model_dump(),b.model_dump()],
                          cells=[c.cell_id for c in left.cells]+[c.cell_id for c in right.cells if c.row_index>=right.header_row_count],
                          repeated_header_source_cells=[c.cell_id for c in right.cells if c.row_index<right.header_row_count]))
    return links
