"""Real format fixtures; geometry and conservative review, without business storage."""
import io
from pathlib import Path
import fitz
import pytest
from PIL import Image
from parsing.service import ParseService
from parsing.contracts import ParseRequest
from parsing.ocr import PyMuPDFOCR


def request():
    return ParseRequest(document_id='fixture',document_version_id='v',parse_run_id='r',source_object_ref='fixture',trace_id='fixture')


def engine():
    root=Path(__file__).resolve().parents[2]
    ocr=PyMuPDFOCR(root/'models/tessdata')
    assert ocr.available(), 'Acceptance requires pinned English OCR weights'
    return ocr


def scan():
    with fitz.open() as pdf:
        p=pdf.new_page(width=600,height=400)
        p.insert_text((40,90),'ACME FINANCIAL REPORT 2025',fontsize=20)
        p.insert_text((40,160),'Cash and cash equivalents: 12,345 million dollars.',fontsize=16)
        p.insert_text((40,210),'Total liabilities: 6,789 million dollars.',fontsize=16)
        return p.get_pixmap(dpi=150).tobytes('png')


@pytest.mark.parametrize('rotation',[0,90,180,270])
def test_real_rotated_scan_amounts_and_preview_regions(tmp_path,rotation):
    path=tmp_path/'scan.pdf'
    with fitz.open() as pdf:
        p=pdf.new_page(width=600,height=400)
        p.insert_image(p.rect,stream=scan());p.set_rotation(rotation);pdf.save(path)
    doc,result=ParseService(engine()).parse(str(path),request(),preview_directory=tmp_path/'previews')
    assert all(v in doc.content for v in ('12,345','6,789'))
    assert result.processed_pages==[1] and not result.failed_pages
    assert len(result.blocks)==3
    assert [b.display_text.split(':')[0] for b in result.blocks]==['ACME FINANCIAL REPORT 2025','Cash and cash equivalents','Total liabilities']
    for block in result.blocks:
        assert block.extraction_method=='ocr' and block.regions
        x0,y0,x1,y1=block.regions[0].bbox
        assert 0<=x0<x1<=1 and 0<=y0<y1<=1


def test_real_png_uses_same_ocr_and_records_pixel_transform(tmp_path):
    path=tmp_path/'finance.png';path.write_bytes(scan())
    doc,result=ParseService(engine()).parse(str(path),request())
    assert '12,345' in doc.content and '6,789' in doc.content
    assert result.pages[0].image_transform['source_unit']=='pixel'
    assert result.figures


@pytest.mark.parametrize('extension',['docx','xlsx'])
def test_real_merged_headers_keep_spans_and_original_numbers(tmp_path,extension):
    path=tmp_path/('finance.'+extension)
    if extension=='docx':
        from docx import Document
        doc=Document();table=doc.add_table(rows=3,cols=3)
        table.cell(0,0).text='Metric';table.cell(0,1).merge(table.cell(0,2)).text='USD millions'
        for c,t in zip(table.rows[1].cells,['Period','2025','2024']):c.text=t
        for c,t in zip(table.rows[2].cells,['Cash','1,234','987']):c.text=t
        doc.save(path)
    else:
        from openpyxl import Workbook
        wb=Workbook();wb.active.title='Empty'
        ws=wb.create_sheet('Finance');ws.append(['Metric','USD millions',None]);ws.merge_cells('B1:C1')
        ws.append(['Period','2025','2024']);ws.append(['Cash','1,234','987']);wb.save(path)
    _,result=ParseService().parse(str(path),request())
    table=result.tables[0]
    assert any(c.raw_text=='USD millions' and c.column_span==2 for c in table.cells)
    amount=next(c for c in table.cells if c.raw_text=='1,234')
    assert amount.normalized_value=='1234' and amount.source_ref
    assert table.header_row_count==2


@pytest.mark.parametrize('kind,code',[('encrypted','encrypted_document'),('corrupt','corrupt_document')])
def test_real_failed_pdf_never_becomes_accepted(tmp_path,kind,code):
    from parsing.isolation import parse_isolated,ParseProcessError
    path=tmp_path/'failed.pdf'
    if kind=='encrypted':
        with fitz.open() as pdf:
            pdf.new_page();pdf.save(path,encryption=fitz.PDF_ENCRYPT_AES_256,owner_pw='fixture-owner',user_pw='fixture-user')
    else:path.write_bytes(b'%PDF-corrupt fixture')
    with pytest.raises(ParseProcessError,match=code):parse_isolated(path,request(),tmp_path/'previews')


def test_real_ocr_table_always_requires_review(tmp_path):
    path=tmp_path/'table.pdf'
    with fitz.open() as original:
        p=original.new_page(width=600,height=400)
        for y,values in zip([90,150,210],[('Metric','2025'),('Cash','1234'),('Debt','5678')]):
            p.insert_text((40,y),values[0],fontsize=20);p.insert_text((350,y),values[1],fontsize=20)
        png=p.get_pixmap(dpi=150).tobytes('png')
        with fitz.open() as pdf:
            p=pdf.new_page(width=600,height=400);p.insert_image(p.rect,stream=png);pdf.save(path)
    _,result=ParseService(engine()).parse(str(path),request())
    assert result.tables and all(t.acceptance=='review' for t in result.tables)
    assert result.acceptance=='needs_review'


def test_real_xlsx_cell_budget_stops_before_materialization(tmp_path):
    from openpyxl import Workbook
    from parsing.isolation import parse_isolated,ParseProcessError
    from parsing.contracts import ParseBudget
    path=tmp_path/'oversized.xlsx';wb=Workbook();wb.active['ZZ10000']='far cell';wb.save(path)
    req=request().model_copy(update={'budget':ParseBudget(max_cells=100)})
    with pytest.raises(ParseProcessError,match='parse_cell_budget_exceeded'):parse_isolated(path,req,tmp_path/'previews')


def test_real_image_pixel_budget_stops_before_ocr(tmp_path):
    from parsing.isolation import parse_isolated,ParseProcessError
    from parsing.contracts import ParseBudget
    path=tmp_path/'oversized.png';path.write_bytes(scan())
    req=request().model_copy(update={'budget':ParseBudget(max_page_pixels=10000)})
    with pytest.raises(ParseProcessError,match='parse_image_pixel_budget_exceeded'):parse_isolated(path,req,tmp_path/'previews')


def test_real_cross_page_tables_keep_original_cell_provenance(tmp_path):
    path=tmp_path/'continued.pdf'
    with fitz.open() as pdf:
        for top in (620,100):
            p=pdf.new_page()
            p.insert_text((50,top-20),'Income statement USD millions',fontsize=11)
            for y in (top,top+30,top+60,top+90):p.draw_line((40,y),(400,y))
            for x in (40,230,400):p.draw_line((x,top),(x,top+90))
            for ri,row in enumerate([('Metric','2025'),('Cash','1234'),('Debt','5678')]):
                for x,value in zip((50,240),row):p.insert_text((x,top+20+30*ri),value)
        pdf.save(path)
    _,result=ParseService().parse(str(path),request())
    assert len(result.tables)==2 and len(result.table_continuations)==1
    link=result.table_continuations[0];assert link['status']=='accepted'
    assert [r['page_number'] for r in link['regions']]==[1,2]
    assert len(link['cells'])==10 and len(link['repeated_header_source_cells'])==2
    assert all(len(t.cells)==6 for t in result.tables)


def test_real_borderless_table_uses_text_fallback(tmp_path):
    path=tmp_path/'borderless.pdf'
    with fitz.open() as pdf:
        p=pdf.new_page()
        for y,row in zip((100,140,180,220),[('Metric','Amount'),('Cash','1234'),('Debt','5678'),('Profit','890')]):
            for x,value in zip((50,250),row):p.insert_text((x,y),value)
        pdf.save(path)
    _,result=ParseService().parse(str(path),request())
    assert result.tables and any(c.raw_text=='1234' for t in result.tables for c in t.cells)
    assert any(d.get('backend')=='pymupdf-text' and d.get('selected',0)>0 for d in result.pages[0].diagnostics)


def test_real_exif_jpeg_is_transposed_before_ocr(tmp_path):
    path=tmp_path/'oriented.jpg';original=Image.open(io.BytesIO(scan())).convert('RGB')
    exif=Image.Exif();exif[274]=6
    original.rotate(90,expand=True).save(path,quality=95,exif=exif)
    doc,result=ParseService(engine()).parse(str(path),request())
    assert '12,345' in doc.content and '6,789' in doc.content
    transform=result.pages[0].image_transform
    assert transform['original_orientation']==6 and tuple(transform['corrected_size'])==original.size


def test_real_native_header_and_scanned_body_merge_without_duplicate(tmp_path):
    path=tmp_path/'mixed.pdf'
    with fitz.open() as pdf:
        p=pdf.new_page(width=600,height=400);p.insert_image(p.rect,stream=scan())
        p.insert_text((40,90),'ACME FINANCIAL REPORT 2025',fontsize=20);pdf.save(path)
    doc,result=ParseService(engine()).parse(str(path),request())
    assert doc.content.count('ACME FINANCIAL REPORT 2025')==1
    assert '12,345' in doc.content and '6,789' in doc.content
    assert {b.extraction_method for b in result.blocks}=={'native','ocr'}
    assert any(d.get('duplicates_removed',0)>0 for d in result.pages[0].diagnostics)
