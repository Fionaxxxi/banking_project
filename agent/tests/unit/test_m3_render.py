import io
import pytest
from PIL import Image
from agent.knowledge.vision_backend import render

def test_image_crop_preserves_selected_region(tmp_path):
    image=Image.new('RGB',(1000,500),'red')
    image.paste('blue',(500,0,1000,500));path=tmp_path/'chart.png';image.save(path)
    data,pixels=render(path,1,(.5,0,1,1),10000)
    crop=Image.open(io.BytesIO(data))
    assert pixels<=10000
    assert crop.getpixel((crop.width//2,crop.height//2))==(0,0,255)

def test_pdf_budget_applied_before_rasterization(tmp_path):
    import fitz
    doc=fitz.open();page=doc.new_page(width=14000,height=14000)
    page.insert_text((100,100),'Financial chart');path=tmp_path/'large.pdf';doc.save(path)
    data,pixels=render(path,1,(0,0,1,1),10000)
    assert pixels<=10000
    assert len(data)>0

def test_page_and_region_validation(tmp_path):
    path=tmp_path/'x.png';Image.new('RGB',(10,10)).save(path)
    with pytest.raises(ValueError,match='page_unavailable'):render(path,2,(0,0,1,1))
    with pytest.raises(ValueError):render(path,1,(.8,0,.2,1))

def test_rotated_pdf_crop_uses_displayed_page(tmp_path):
    import fitz
    doc=fitz.open();page=doc.new_page(width=400,height=200)
    page.draw_rect(fitz.Rect(0,0,200,200),color=(1,0,0),fill=(1,0,0))
    page.draw_rect(fitz.Rect(200,0,400,200),color=(0,0,1),fill=(0,0,1))
    page.set_rotation(90);path=tmp_path/'rotated.pdf';doc.save(path)
    data,_=render(path,1,(0,.5,1,1))
    crop=Image.open(io.BytesIO(data))
    assert crop.getpixel((crop.width//2,crop.height//2))==(0,0,255)
