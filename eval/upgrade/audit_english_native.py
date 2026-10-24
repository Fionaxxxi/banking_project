"""Check frozen original evidence and input hashes independently of answer generation."""
import hashlib
import json
from pathlib import Path
import re
import zipfile
import xml.etree.ElementTree as ET

import fitz
import openpyxl

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'datasets/finance_en_v1/evaluation'


def norm(text):return re.sub(r'\s+', '', str(text)).lower()


def main():
    path=BASE/'benchmark_v1.json'
    assert hashlib.sha256(path.read_bytes()).hexdigest()==(BASE/'benchmark_v1.sha256').read_text().strip()
    data=json.loads(path.read_text(encoding='utf-8'))
    records=json.loads((ROOT/'datasets/finance_en_v1/manifest.json').read_text(encoding='utf-8'))['records']
    results=[]
    for row in records:
        original=ROOT/row['path']
        assert hashlib.sha256(original.read_bytes()).hexdigest()==row['sha256']
        prepared=json.loads((ROOT/'datasets/finance_en_v1/repairs/native_preservation_v2/prepared'/f'{row["id"]}.json').read_text(encoding='utf-8'))
        text=norm(prepared['content'])
        blocks=norm(json.dumps(prepared['content_blocks'],ensure_ascii=False))
        chunk_text=norm('\n'.join(c['text'] for c in prepared['chunks']))
        selected=[c for c in data['cases'] if c['answerable'] and c['split']=='development' and row['id'] in c['expected_doc_ids']]
        for case in selected:
            checks=[]
            for ev in case['evidence']:
                if ev['kind']=='pdf_page':
                    with fitz.open(original) as doc:actual=doc[ev['page_one_based']-1].get_text()
                    assert actual==ev['original_text']
                    anchors=ev.get('anchors',[])
                    checks.append(dict(kind=ev['kind'],original_verified=True,anchors=len(anchors),
                        parsed_content_anchor_presence=sum(norm(a) in text for a in anchors),
                        parsed_blocks_anchor_presence=sum(norm(a) in blocks for a in anchors),
                        indexed_chunk_anchor_presence=sum(norm(a) in chunk_text for a in anchors)))
                elif ev['kind']=='docx_paragraph':
                    with zipfile.ZipFile(original) as z:xml=ET.fromstring(z.read('word/document.xml'))
                    paragraph=xml.findall('./{*}body/{*}p')[ev['paragraph_one_based']-1]
                    actual=''.join(n.text or '' for n in paragraph.findall('.//{*}t'))
                    assert actual==ev['original_text']
                    checks.append(dict(kind=ev['kind'],original_verified=True,full_paragraph_present_in_parsed_content=norm(actual) in text))
                elif ev['kind']=='xlsx_cells':
                    wb=openpyxl.load_workbook(original,read_only=True,data_only=True)
                    assert all(wb[ev['sheet']][a].value==v for a,v in ev['cells'].items())
                    wb.close()
                    cells={c['cell_range']:c['raw_value'] for b in prepared['content_blocks'] for c in b.get('cells',[])}
                    source_prefix="'"+ev['sheet'].replace("'","''")+"'!"
                    meaningful={a:v for a,v in ev['cells'].items() if v is not None}
                    checks.append(dict(kind=ev['kind'],original_verified=True,nonempty_gold_cells=len(meaningful),
                        parsed_cells_matching_value_and_coordinate=sum(cells.get(source_prefix+a)==str(v).strip() for a,v in meaningful.items())))
                elif ev['kind']=='markdown_lines':
                    actual='\n'.join(original.read_text(encoding='utf-8').splitlines()[ev['line_start']-1:ev['line_end']])
                    assert actual==ev['original_text']
                    checks.append(dict(kind=ev['kind'],original_verified=True,full_line_present_in_parsed_content=norm(actual) in text))
            results.append(dict(case_id=case['id'],doc_id=row['id'],checks=checks))
    report=dict(original_hashes_verified=len(records),answerable_gold_evidence_verified=len(results),
        coverage_note='Text/cell presence diagnostics only; not complete semantic parsing accuracy. Absence cases reviewed by source scope separately.',cases=results)
    (ROOT/'datasets/finance_en_v1/repairs/native_preservation_v2/gold_input_audit.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(dict(originals=len(records),answerable_cases=len(results),all_evidence_verified=True)))


if __name__=='__main__':main()
