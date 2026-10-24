"""Pinned synthetic English financial OCR gold; no business database access."""
import argparse,hashlib,json,re,sys,importlib.metadata
from pathlib import Path
import fitz
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'data-pipeline'))
from parsing.contracts import ParseRequest
from parsing.service import ParseService
from parsing.ocr import PyMuPDFOCR

GOLD=['ACME FINANCIAL REPORT 2025','Cash and cash equivalents: 12,345 million dollars.','Total liabilities: 6,789 million dollars.']
def normalized(s):return re.sub(r'\s+',' ',s).strip().casefold()
def distance(a,b):
    row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        new=[i]
        for j,y in enumerate(b,1):new.append(min(new[-1]+1,row[j]+1,row[j-1]+(x!=y)))
        row=new
    return row[-1]

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    ocr=PyMuPDFOCR(ROOT/'models/tessdata');assert ocr.available()
    specification=dict(text=GOLD,rotations=[0,90,180,270],max_character_error_rate=.02,min_region_recall=1,max_duplicates=0,scope='synthetic English financial scans; not representative of all scanned financial reports')
    (args.output/'frozen_gold.json').write_text(json.dumps(specification,indent=2),encoding='utf-8')
    checks=[];metrics=[]
    with fitz.open() as original:
        page=original.new_page(width=600,height=400)
        for text,y,size in zip(GOLD,[90,160,210],[20,16,16]):page.insert_text((40,y),text,fontsize=size)
        native=[b[:4] for b in page.get_text('blocks')];png=page.get_pixmap(dpi=150).tobytes('png')
    for rotation in specification['rotations']:
        folder=args.output/str(rotation);folder.mkdir();source=folder/'scan.pdf'
        with fitz.open() as pdf:
            page=pdf.new_page(width=600,height=400);page.insert_image(page.rect,stream=png);page.set_rotation(rotation)
            boxes=[fitz.Rect(b)*page.rotation_matrix for b in native];size=page.rect
            expected=[(b.x0/size.width,b.y0/size.height,b.x1/size.width,b.y1/size.height) for b in boxes];pdf.save(source)
        req=ParseRequest(document_id='gold',document_version_id='v',parse_run_id='gold-'+str(rotation),source_object_ref='fixture',trace_id='gold')
        doc,result=ParseService(ocr).parse(str(source),req,preview_directory=folder/'previews')
        (folder/'result.json').write_text(result.model_dump_json(indent=2),encoding='utf-8')
        observed=[normalized(b.display_text) for b in result.blocks];text=normalized(' '.join(observed));gold=normalized(' '.join(GOLD))
        cer=distance(gold,text)/len(gold)
        centers=[((r.bbox[0]+r.bbox[2])/2,(r.bbox[1]+r.bbox[3])/2) for b in result.blocks for r in b.regions]
        recall=sum(any(a<=x<=c and b<=y<=d for x,y in centers) for a,b,c,d in expected)/len(expected)
        duplicates=len(observed)-len(set(observed))
        passed=cer<=specification['max_character_error_rate'] and recall>=specification['min_region_recall'] and duplicates==0 and result.acceptance=='accepted'
        metrics.append(dict(rotation=rotation,character_error_rate=cer,region_recall=recall,duplicate_blocks=duplicates,expected_regions=expected))
        checks.append(dict(name='real-gold-rotation-'+str(rotation),passed=passed))
    report=dict(checks=checks,metrics=metrics,isolated=True,business_store_used=False,dependency_versions={name:importlib.metadata.version(name) for name in ('PyMuPDF','Pillow','pydantic')},model_sha256=hashlib.sha256((ROOT/'models/tessdata/eng.traineddata').read_bytes()).hexdigest(),gold_sha256=hashlib.sha256((args.output/'frozen_gold.json').read_bytes()).hexdigest())
    (args.output/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report))
    return 0 if all(c['passed'] for c in checks) else 2
if __name__=='__main__':raise SystemExit(main())
