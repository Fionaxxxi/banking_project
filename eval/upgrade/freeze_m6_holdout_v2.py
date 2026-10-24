"""Freeze new case-level holdout after V1 consumption; retain original failure."""
import hashlib,json,re
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[2]
old=json.loads((ROOT/'datasets/finance_en_v1/evaluation/benchmark_v1.json').read_text(encoding='utf-8'))
byid={c['id']:c for c in old['cases']}
specs=[
('EN-002','What IRS Employer Identification Number is printed on American Express 2022 Form 10-K cover?','13-4922250',['13-4922250']),
('EN-010','In how many US states did JPMorgan Chase Bank N.A. have branches according to its 2022 business overview, and was Washington DC also included?','48 states, plus Washington DC.',['48 states','Washington']),
('EN-012','What intangible asset amortization expenses were included in Johnson & Johnson cost of products sold in fiscal 2022 and 2021, in USD billion?','4.3 billion in2022;4.7 billion in2021.',['4.3','4.7']),
('EN-014','What were Microsoft short-term investments on June 30 2023 and 2022, in USD million?','76558 in2023;90826 in2022.',['76,558','90,826']),
('EN-016','What was Corning inventories balance at December 31 2022, in USD million?','2904 USDmillion.',['2,904']),
('EN-018','What was Adobe FY2022 subscription revenue in USD million?','16388 USDmillion.',['16,388']),
('EN-020','Which two types of charges does Pfizer Q2 2023 say are included in Upjohn separation costs?','Separation of legal entities and transaction costs.',['legal entities','transaction costs']),
('EN-022','What were Ulta Beauty accrued capital expenditures at January 28 2023, as a liability rather than cash expenditure, in USD thousand?','55438 USDthousand.',['55,438']),
('EN-024','What stock-based compensation amount is shown in 3M 2022 cash flow reconciliation, in USD million?','263 USDmillion.',['263']),
('EN-026','What goodwill balance does AMD report at December 31 2022, in USD million?','24177 USDmillion.',['24,177']),
('EN-028','What were NIKE FY2023 non-cash additions to property plant and equipment, in USD million?','211 USDmillion.',['211']),
('EN-046','In HSBC 2024 CCA-CET1, what is the nominal amount of HSBC Holdings plc ordinary shares in USD million, rather than the amount recognized in regulatory capital?','8969 USDmillion.',['8,969']),
('EN-049','What was Europe cash charitable giving in HSBC FY2024 ESG Data Pack for 2024, in USD million?','31.9 USDmillion.',['31.9']),
('EN-052','In Bank of England October 2022 validations, what is the Always execute flag for AD_BE_v0001?','no.',['AD_BE_v0001']),
('EN-064','Under which license does the FINOS Common Domain Model README say underlying code assets are released?','Community Specification License1.0.',['Community Specification License']),
('EN-055','What does the Bali Fintech Chapeau Paper identify as the World Bank initial focus, including the purposes of fintech reforms and capacity building?','Deepen financial markets; enhance responsible access to financial services; improve cross-border payments and remittance transfer systems.',['remittance transfer','capacity building']),
('EN-064','What exact Adobe FY2035 revenue does the FINOS Common Domain Model README disclose?','Cannot establish this fact from this source.',[]),
('EN-014','What exact Microsoft June 30 2035 total debt balance is disclosed in the FY2023 balance sheets?','Cannot establish this future balance from this source.',[]),
('EN-043','What exact HSBC Group year-to-date profit before tax for December 31 2060 is reported in the 4Q 2024 Data Pack?','Cannot establish this future figure from this source.',[]),
('EN-052','What exact 2035 Bank of England validation workbook version is disclosed by the October 2022 workbook?','Cannot establish a future version from this source.',[]),
]
cases=[]
for number,(origin,question,answer,anchors) in enumerate(specs,1):
    base=byid[origin];evidence=base['evidence'];text='\n'.join(e.get('original_text','') for e in evidence)
    normal=re.sub(r'\s+',' ',text).replace(',','').casefold()
    # Freeze only source-backed positives; missing anchors require source review.
    if not all(re.sub(r'\s+',' ',a).replace(',','').casefold() in normal for a in anchors):
        import fitz
        record=next(r for r in json.loads((ROOT/'datasets/finance_en_v1/manifest.json').read_text(encoding='utf-8'))['records'] if r['id']==base['expected_doc_ids'][0])
        if record['format']=='pdf':
            with fitz.open(ROOT/record['path']) as document:
                evidence=[{'doc_id':record['id'],'kind':'pdf_page','page_one_based':i+1,'original_text':page.get_text()}
                    for i,page in enumerate(document) if all(a.casefold() in re.sub(r'\s+',' ',page.get_text()).casefold() for a in anchors)]
        elif record['format']=='xlsx':
            from openpyxl import load_workbook
            workbook=load_workbook(ROOT/record['path'],read_only=True,data_only=True)
            evidence=[]
            for sheet in workbook:
                grid='\n'.join('| '.join(str(c) if c is not None else '' for c in row) for row in sheet.iter_rows(values_only=True))
                if all(a.replace(',','').casefold() in grid.replace(',','').casefold() for a in anchors):
                    evidence.append({'doc_id':record['id'],'kind':'worksheet','worksheet':sheet.title,'original_text':grid})
            workbook.close()
        elif record['format']=='md':
            text=(ROOT/record['path']).read_text(encoding='utf-8')
            evidence=[{'doc_id':record['id'],'kind':'markdown','original_text':text}]
        elif record['format']=='docx':
            from docx import Document
            document=Document(ROOT/record['path'])
            paragraphs=[p.text for p in document.paragraphs]
            matches=[i for i,text in enumerate(paragraphs) if all(a.casefold() in text.casefold() for a in anchors)]
            evidence=[{'doc_id':record['id'],'kind':'docx_paragraph','paragraph_one_based':i+1,'original_text':paragraphs[i]} for i in matches]
        else:raise AssertionError((origin,anchors,record['format']))
        assert evidence,(origin,anchors)
    cases.append({**base,'id':f'M6-H2-{number:03d}','split':'holdout','query':question+' Answer in English and cite supporting original passages.',
                  'reference_answer':answer,'answerable':bool(anchors),'evidence':evidence,
                  'derived_from_source_packet':origin,'calculation':None,'gold_author':'Codex original source review'})
out=ROOT/'datasets/m6_acceptance';target=out/'holdout_v2.json'
with target.open('x',encoding='utf-8') as stream:json.dump({'cases':cases,'language':'en','case_level_only':True},stream,indent=2)
protocol=json.loads((out/'frozen_protocol.json').read_text(encoding='utf-8'))
protocol.update(frozen_at=datetime.now(timezone.utc).isoformat(),benchmark_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
    holdout_case_ids=[c['id'] for c in cases],development_case_ids=[],prior_holdout_exposures=[],
    original_holdout_result={'correct':18,'total':20,'rate':.90,'consumed':True,'failed_original_gate_retained':True},
    holdout_scope='New questions and requested facts; shared original documents and source packets. Codex delegated review, no independent blinding; source-overlap and simple negatives disclosed. No answer-derived gold or external generalization claim.')
with (out/'repair_protocol.json').open('x',encoding='utf-8') as stream:json.dump(protocol,stream,indent=2)
print(json.dumps({'frozen_new_cases':len(cases),'positive':sum(c['answerable'] for c in cases),'benchmark_sha256':protocol['benchmark_sha256']}))
