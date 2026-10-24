"""Freeze source-grounded questions; never derive gold from system responses."""
import hashlib
import json
from pathlib import Path
import re
import zipfile
import xml.etree.ElementTree as ET

import fitz
import openpyxl

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'datasets/finance_en_v1/evaluation'
MANIFEST = ROOT / 'datasets/finance_en_v1/manifest.json'
records = json.loads(MANIFEST.read_text(encoding='utf-8'))['records']
by_id = {r['id']: r for r in records}
by_name = {r.get('doc_name'): r for r in records if r.get('doc_name')}
cases = []


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def add(row, query, answer, evidence, category='fact', calculation=None):
    i = len(cases) + 1
    cases.append(dict(id=f'EN-{i:03}', split='development', format=row['format'], category=category,
        query=query+' Answer in English, based only on the indexed sources, and cite the supporting passage.',
        reference_answer=answer, evidence=evidence, expected_doc_ids=[row['id']],
        source_sha256=row['sha256'], answerable=True, calculation=calculation,
        gold_author='Codex source review', gold_basis='original source, independent extraction; not model response'))


def pdf(name, page, query, answer, anchors, category='fact', calculation=None):
    row = by_name[name]
    with fitz.open(ROOT / row['path']) as doc:
        text = doc[page-1].get_text()
    norm = re.sub(r'\s+', ' ', text)
    for anchor in anchors:
        assert re.sub(r'\s+', ' ', anchor).lower() in norm.lower(), (name, page, anchor)
    add(row, query, answer, [dict(doc_id=row['id'],kind='pdf_page',page_one_based=page,
        anchors=anchors,original_text=text)],category,calculation)


def office(key, query, answer, sheet=None, cells=None, paragraph=None, category='fact', calculation=None):
    row=by_id['en-v1-'+key]
    if sheet:
        wb=openpyxl.load_workbook(ROOT/row['path'],read_only=True,data_only=True)
        ev=dict(doc_id=row['id'],kind='xlsx_cells',sheet=sheet,cells={a:wb[sheet][a].value for a in cells})
        wb.close()
    else:
        with zipfile.ZipFile(ROOT/row['path']) as package:
            xml=ET.fromstring(package.read('word/document.xml'))
        p=xml.findall('./{*}body/{*}p')[paragraph-1]
        ev=dict(doc_id=row['id'],kind='docx_paragraph',paragraph_one_based=paragraph,
            xpath=f'/w:document/w:body/w:p[{paragraph}]',original_text=''.join(n.text or '' for n in p.findall('.//{*}t')))
    add(row,query,answer,[ev],category,calculation)


def md(key, query, answer, anchor, category='fact'):
    row=by_id['en-v1-'+key]
    lines=(ROOT/row['path']).read_text(encoding='utf-8').splitlines()
    hits=[(i,t) for i,t in enumerate(lines,1) if anchor in t]
    assert len(hits)==1,(key,anchor)
    i,text=hits[0]
    add(row,query,answer,[dict(doc_id=row['id'],kind='markdown_lines',line_start=i,line_end=i,original_text=text)],category)


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    for row in records:
        assert sha(ROOT/row['path'])==row['sha256'],row['id']
    # Two precise questions per retained report. PDF page indices are physical, one based.
    pdf('AMERICANEXPRESS_2022_10K',1,'In American Express 2022 Form 10-K, what ticker and exchange are listed for its common shares?', 'AXP; New York Stock Exchange.', ['AXP','New York Stock Exchange'])
    pdf('AMERICANEXPRESS_2022_10K',1,'What is the par value per American Express common share on the 2022 Form 10-K cover?', '$0.20 per share.', ['par value $0.20 per Share'])
    pdf('BOEING_2022_10K',14,'What percentage of Boeing 2022 revenues was earned under U.S. government contracts, including FMS?', '40%.',['In 2022, 40% of our revenues'])
    pdf('BOEING_2022_10K',8,'Which commercial customer group does Boeing say supplies a significant portion of its revenue in its 2022 risk factors?', 'A limited number of commercial airlines.',['a limited number of commercial airlines'])
    pdf('AMCOR_2023_10K',5,'According to Amcor 2023 Item 1, what is its main industry?', 'Developing and producing packaging.',['developing and producing responsible','packaging'])
    pdf('AMCOR_2023_10K',5,'What packaging design pledge did Amcor make in January 2018, and for what target year?', 'All packaging designed to be recycled, compostable or reusable by 2025.',['January 2018','recycled, compostable, or reusable by 2025'])
    pdf('VERIZON_2022_10K',56,'What were Verizon total assets at December 31, 2022, in USD million?', '379680 USD million.',['Total assets','379,680'])
    pdf('VERIZON_2022_10K',23,'What were Verizon 2022 capital expenditures, including the C-Band portion, in USD billion?', 'Total 23.1 billion; C-Band approximately 6.2 billion.',['$23.1 billion','$6.2 billion'])
    pdf('JPMORGAN_2022_10K',3,'What total assets and stockholders equity does JPMorgan report in its 2022 business overview?', 'Assets $3.7 trillion; stockholders equity $292.3 billion.',['$3.7 trillion','$292.3 billion'])
    pdf('JPMORGAN_2022_10K',3,'What is JPMorgan principal bank subsidiary in its 2022 business overview?', 'JPMorgan Chase Bank, National Association.',['JPMorgan Chase Bank, National Association'])
    pdf('JOHNSON_JOHNSON_2022_10K',34,'What were Johnson & Johnson consolidated earnings before income taxes in 2022 and 2021, in USD billion?', '2022: 21.7; 2021: 22.8 USD billion.',['$21.7 billion and $22.8 billion'])
    pdf('JOHNSON_JOHNSON_2022_10K',34,'Which three factors increased Johnson & Johnson cost of products sold as a percentage of sales in 2022, and what partly offset them?', 'COVID-19 vaccine manufacturing exit costs; Pharmaceutical currency impacts; commodity inflation in MedTech and Consumer Health; partly offset by Consumer Health supply chain benefits.',['COVID-19 vaccine manufacturing exit','Currency impacts','Commodity inflation','Supply chain benefits'],'multi_fact')
    pdf('MICROSOFT_2023_10K',60,'What were Microsoft cash and cash equivalents on June 30, 2023 and 2022, in USD million?', '2023: 34704; 2022: 13931 USD million.',['34,704','13,931'])
    pdf('MICROSOFT_2023_10K',60,'Using current portion plus long-term debt, how did Microsoft total debt change from June 30, 2022 to June 30, 2023? Give USD million.', 'From 49781 to 47237; decreased by 2544 USD million.',['5,247','2,749','41,990','47,032'],'calculation','2023=5247+41990=47237; 2022=2749+47032=49781; change=-2544')
    pdf('CORNING_2022_10K',60,'What were Corning total current assets and total current liabilities at December 31, 2022, in USD million?', 'Current assets 7453; current liabilities 5175 USD million.',['7,453','5,175'])
    pdf('CORNING_2022_10K',60,'Compute Corning December 31, 2022 working capital as total current assets minus total current liabilities, without excluding cash. Give USD million.', '2278 USD million, positive.',['7,453','5,175'],'calculation','7453-5175=2278')
    pdf('ADOBE_2022_10K',54,'What were Adobe FY2022 total revenue and operating income, in USD million?', 'Revenue 17606; operating income 6098 USD million.',['17,606','6,098'])
    pdf('ADOBE_2022_10K',54,'Compute Adobe FY2022 operating margin as operating income divided by total revenue, rounded to two decimal percent.', '34.64%.',['17,606','6,098'],'calculation','6098/17606*100=34.636...; 34.64%')
    pdf('Pfizer_2023Q2_10Q',41,'By Q2 2023, what approximate total Upjohn separation cost did Pfizer expect and what proportion had been incurred?', 'Approximately $700 million total; approximately 90% incurred.',['$700 million','90%'])
    pdf('Pfizer_2023Q2_10Q',41,'Using Pfizer Q2 2023 disclosure of approximately $700 million total Upjohn separation costs and 90% already incurred, estimate remaining costs in USD million.', 'Approximately 70 USD million.',['$700 million','90%'],'calculation','700*(1-0.90)=70; approximate')
    pdf('ULTABEAUTY_2023_10K',57,'What was Ulta Beauty net cash provided by operating activities for the fiscal year ended January 28, 2023, in USD thousand?', '1481915 USD thousand.',['1,481,915'])
    pdf('ULTABEAUTY_2023_10K',57,'What was Ulta Beauty capital expenditure cash outflow for the fiscal year ended January 28, 2023, in USD thousand?', '312126 USD thousand cash outflow.',['Capital expenditures','(312,126)'])
    pdf('3M_2022_10K',48,'What were 3M 2022 net sales and net income attributable to 3M, in USD million?', 'Net sales 34229; attributable net income 5777 USD million.',['34,229','5,777'])
    pdf('3M_2022_10K',52,'What was 3M cash spent on purchases of property, plant and equipment in 2022, in USD million?', '1749 USD million cash outflow.',['Purchases of property, plant and equipment','(1,749)'])
    pdf('AMD_2022_10K',56,'What were AMD cash and cash equivalents and total current liabilities at December 31, 2022, in USD million?', 'Cash 4835; current liabilities 6369 USD million.',['4,835','6,369'])
    pdf('AMD_2022_10K',56,'Compute AMD FY2022 quick ratio using (cash + short-term investments + accounts receivable + related-party receivables) / current liabilities, rounded to two decimals.', '1.57.',['4,835','1,020','4,126','6,369'],'calculation','(4835+1020+4126+2)/6369=1.567...;1.57')
    pdf('NIKE_2023_10K',62,'What was NIKE cash provided by operations in FY2023, in USD million?', '5841 USD million.',['Cash provided (used) by operations','5,841'])
    pdf('NIKE_2023_10K',62,'Which NIKE FY2023 cash-flow category was highest: operations, investing or financing? Give all three amounts in USD million.', 'Operations highest: 5841; investing 564; financing -7447 USD million.',['5,841','564','(7,447)'],'comparison')
    pdf('AMERICANWATERWORKS_2022_10K',81,'What were American Water Works total current assets at December 31, 2022, in USD million?', '1250 USD million.',['Total current assets','1,250'])
    row=by_name['AMERICANWATERWORKS_2022_10K']
    evidence=[]
    with fitz.open(ROOT/row['path']) as doc:
        for p in (81,82):evidence.append(dict(doc_id=row['id'],kind='pdf_page',page_one_based=p,original_text=doc[p-1].get_text()))
    add(row,'Compute American Water Works December 31, 2022 working capital as total current assets minus total current liabilities, in USD million.', '-1561 USD million, negative.',evidence,'cross_page_calculation','1250-2811=-1561')
    pdf('BESTBUY_2024Q2_10Q',20,'What were Best Buy cash and cash equivalents on July 29, 2023 and January 28, 2023, in USD million?', 'July 29: 1093; January 28: 1874 USD million.',['1,093','1,874'])
    pdf('BESTBUY_2024Q2_10Q',20,'Compute the percentage decline in Best Buy cash from January 28, 2023 to July 29, 2023, rounded to two decimal percent.', '41.68% decline.',['1,093','1,874'],'calculation','(1874-1093)/1874*100=41.67556...;41.68%')
    pdf('PEPSICO_2022_10K',26,'According to PepsiCo 2022 Item 3, does management expect the listed litigation and proceedings to have a material adverse financial effect?', 'Management believes final outcomes will not materially adversely affect financial condition, results or cash flows; outcomes are uncertain.',['cannot be predicted with','will not have a material adverse effect'],'qualified_claim')
    pdf('PEPSICO_2022_10K',26,'In PepsiCo 2022 properties table, is the Europe convenient food plant in Leicester, United Kingdom owned or leased?', 'Leased.',['Leicester, United Kingdom','Leased'])
    pdf('CVSHEALTH_2022_10K',108,'What were CVS Health 2022 total revenues and net income attributable to CVS Health, in USD million?', 'Total revenues 322467; attributable net income 4149 USD million.',['322,467','4,149'])
    pdf('CVSHEALTH_2022_10K',110,'What were CVS Health total assets and goodwill at December 31, 2022, in USD million?', 'Assets 228275; goodwill 78150 USD million.',['228,275','78,150'])
    pdf('BESTBUY_2023_10K',40,'What were Best Buy revenue and gross profit for the fiscal year ended January 28, 2023, in USD million?', 'Revenue 46298; gross profit 9912 USD million.',['46,298','9,912'])
    pdf('BESTBUY_2023_10K',40,'Compute Best Buy gross margin for fiscal year ended January 28, 2023 as gross profit / revenue, rounded to two decimal percent.', '21.41%.',['46,298','9,912'],'calculation','9912/46298*100=21.409...;21.41%')
    pdf('ACTIVISIONBLIZZARD_2019_10K',70,'What were Activision Blizzard 2019 total net revenues and net income, in USD million?', 'Revenue 6489; net income 1503 USD million.',['6,489','1,503'])
    row=by_name['ACTIVISIONBLIZZARD_2019_10K']
    with fitz.open(ROOT/row['path']) as doc:
        ev=[dict(doc_id=row['id'],kind='pdf_page',page_one_based=p,original_text=doc[p-1].get_text()) for p in (69,70)]
    add(row,'Compute Activision Blizzard 2019 fixed asset turnover as 2019 revenue divided by average net PP&E for 2018 and 2019, rounded to two decimals.','24.26 times.',ev,'cross_page_calculation','6489/((253+282)/2)=24.25794...;24.26')
    # Three questions per supplemental original, with independent native coordinates.
    office('hsbc-2024-data-pack','In HSBC 4Q 2024 Data Pack Group income statement, what is reported year-to-date profit before tax for December 31, 2024, in $m, rather than quarter profit?', '32309 $m.',sheet='Group income statement',cells=['A15','H15','H5','H6'])
    office('hsbc-2024-data-pack','In HSBC 4Q 2024 Data Pack Group income statement, what is reported profit before tax for the quarter ended December 31, 2024, in $m?', '2277 $m.',sheet='Group income statement',cells=['A15','B15','B5','B6'])
    office('hsbc-2024-data-pack','Using HSBC 4Q 2024 Data Pack reported Group year-to-date profit before tax, compute the 2024 minus 2023 change in $m.', '1961 $m increase.',sheet='Group income statement',cells=['A15','H15','I15','H6','I6'],category='calculation',calculation='32309-30348=1961')
    office('hsbc-2024-tlac','In HSBC 2024 capital instruments workbook CCA-CET1, what is the unique identifier for HSBC Holdings plc ordinary shares?', 'GB0005405286.',sheet='CCA-CET1',cells=['B2','C2','B3','C3'])
    office('hsbc-2024-tlac','In HSBC 2024 capital instruments CCA-CET1, what governing law applies to HSBC Holdings plc ordinary shares?', 'English law.',sheet='CCA-CET1',cells=['C2','B5','C5'])
    office('hsbc-2024-tlac','In HSBC 2024 CCA-CET1, how much is recognized in regulatory capital for HSBC Holdings plc ordinary shares, in USD million?', '23776 USD million.',sheet='CCA-CET1',cells=['C2','B12','C12'])
    office('hsbc-2024-esg','In HSBC FY2024 ESG Data Pack Charitable Giving, what was total cash charitable giving in 2024, in $m?', '94.7 $m.',sheet='Charitable Giving',cells=['B7','B8','A27','B27'])
    office('hsbc-2024-esg','In HSBC FY2024 ESG Data Pack Charitable Giving, what was Asia Pacific cash charitable giving for 2024, in $m?', '50.1 $m.',sheet='Charitable Giving',cells=['B7','B8','A12','B12'])
    office('hsbc-2024-esg','In HSBC FY2024 ESG Data Pack, compute total cash charitable giving change from 2023 to 2024, in $m.', '-12.6 $m, a decrease.',sheet='Charitable Giving',cells=['B7','C7','A27','B27','C27'],category='calculation',calculation='94.7-107.3=-12.6')
    office('boe-statistics-validation-2022','What version and month are stated in the title of the Bank of England statistics validations workbook?', 'Version 1.3.0, October 2022.',sheet='Note',cells=['A2'])
    office('boe-statistics-validation-2022','In Bank of England October 2022 statistics validations, what is the tolerance margin for rule AD_BE_v0001?', '5000.',sheet='stats',cells=['D1','D2','I1','I2'])
    office('boe-statistics-validation-2022','In Bank of England October 2022 statistics validations, is AD_BE_v0001 included in XBRL and is it deactivated?', 'Included in XBRL: yes; deactivated: no.',sheet='stats',cells=['D2','K1','K2','L1','L2'])
    office('wb-bali-fintech-2018-en','How many policy elements does the Bali Fintech Agenda Chapeau Paper distill?', '12 elements.',paragraph=10)
    office('wb-bali-fintech-2018-en','Does the Bali Fintech Agenda Chapeau Paper aim to provide specific policy advice or constitute the IMF/World Bank work program?', 'No to both; it is a high-level framework.',paragraph=12,category='qualified_claim')
    office('wb-bali-fintech-2018-en','What three focus areas does the Bali Fintech Chapeau Paper list initially for the IMF?', 'Cross-border capital flows; national/global monetary and financial stability; evolution of the international monetary system and global financial safety net.',paragraph=72,category='multi_fact')
    office('wb-financial-consumer-action-plan-en','Which four recommendation areas are covered by the Armenia financial consumer protection Action Plan?', 'Institutional framework, consumer disclosure, business practices, dispute resolution.',paragraph=71,category='multi_fact')
    office('wb-financial-consumer-action-plan-en','Which institution does the Armenia Action Plan identify as the single financial-sector regulator and supervisor?', 'Central Bank of Armenia.',paragraph=81)
    office('wb-financial-consumer-action-plan-en','When was the Diagnostic Review informing the Armenia Action Plan conducted, and when was its findings workshop held?', 'Review January 2012; workshop July 2012.',paragraph=60)
    office('wb-financial-consumer-practices-en','According to the Armenia Comparison with Good Practices review, how many banks were licensed at the time of the report?', '22 banks.',paragraph=119)
    office('wb-financial-consumer-practices-en','In the Armenia Comparison with Good Practices review, what proportions of resident deposits at end 2011 were AMD and foreign currency?', 'AMD 38.9%; foreign currency 61.1%.',paragraph=124)
    office('wb-financial-consumer-practices-en','What share of loans at end 2011 was in foreign currency according to Armenia Comparison with Good Practices?', 'More than 62%.',paragraph=128)
    md('common-domain-model-readme','What does the FINOS Common Domain Model standardize?', 'Machine-readable and machine-executable blueprint for financial products traded and managed across the transaction lifecycle.','The FINOS Common Domain Model (CDM) is')
    md('common-domain-model-readme','How does the CDM README say interoperability and straight-through processing affect reconciliation?', 'Reduce reconciliation caused by differences in firms recording trade lifecycle events.','- Enables inter-operability')
    md('common-domain-model-readme','Since what month and year has CDM been hosted as an open standard project under FINOS?', 'February 2023.','The Common Domain Model is an open standard project')
    md('financial-objects-readme','Who leads the FINOS Financial Objects SIG, and when was it approved by the FINOS Governing Board?', 'Goldman Sachs and ISDA; April 2021.','The Financial Objects SIG is led by')
    md('financial-objects-readme','What initial payout is targeted by the FINOS Commodities Payout Workstream proposed solution?', 'Commodity Option payout, building on the existing generic option component.','- **Proposed solution**: Looking to tackle')
    md('financial-objects-readme','Why does the FINOS Product Control Common Template Workstream propose a common template?', 'Different vendor pricing submission/consensus templates increase onboarding and switching costs; a common industry format streamlines submissions.','- **Business Problem**: there are multiple vendors',category='multi_fact')
    assert len(cases)==67
    # Absent-period questions explicitly scoped to the selected indexed report, not claims about the world.
    negatives=[
        ('AMCOR_2023_10K','What exact FY2026 revenue is reported in Amcor FY2023 annual report?'),
        ('3M_2022_10K','What exact 2030 annual net sales does 3M FY2022 annual report disclose?'),
        ('ADOBE_2022_10K','What exact FY2026 operating income does Adobe FY2022 report disclose?'),
        ('AMD_2022_10K','What exact year-end 2030 cash balance does AMD FY2022 report disclose?'),
        ('NIKE_2023_10K','What exact FY2030 operating cash flow does NIKE FY2023 annual report report?'),
        ('MICROSOFT_2023_10K','What exact June 30, 2030 cash balance is disclosed in Microsoft FY2023 balance sheet?'),
        ('CVSHEALTH_2022_10K','What exact 2030 net income does CVS Health FY2022 report disclose?'),
    ]
    for name,q in negatives:
        r=by_name[name];add(r,q,'Not disclosed in the specified historical report; cannot determine.',[dict(doc_id=r['id'],kind='absence_scope',scope='Entire specified source; requested future realized financial result is not disclosed.')],'unanswerable')
        cases[-1]['answerable']=False
    for key,q in [
        ('hsbc-2024-data-pack','What exact HSBC year-to-date Group profit before tax for December 31, 2030 is reported in the 4Q 2024 Data Pack?'),
        ('hsbc-2024-esg','What exact 2030 charitable giving total is reported in HSBC FY2024 ESG Data Pack?'),
        ('boe-statistics-validation-2022','Can the October 2022 Bank of England validations workbook alone establish that rule AD_BE_v0001 is legally applicable today?'),
        ('wb-bali-fintech-2018-en','What exact HSBC 2024 profit before tax is disclosed in the 2018 Bali Fintech Agenda Chapeau Paper?'),
        ('common-domain-model-readme','What exact HSBC 2024 annual revenue is disclosed in the FINOS Common Domain Model README?'),
        ('financial-objects-readme','What exact Goldman Sachs FY2024 net income is disclosed in the FINOS Financial Objects README?')]:
        r=by_id['en-v1-'+key];add(r,q,'Cannot determine from this source; the requested result or current applicability is not established.',[dict(doc_id=r['id'],kind='absence_scope',scope='Entire specified historical/policy/domain source; no substantiation for requested fact.')],'unanswerable');cases[-1]['answerable']=False
    assert len(cases)==80
    # Case-level holdout, not document-level independence. One question per selected document.
    held={2,4,6,8,10,12,14,16,18,20,22,24,26,28,43,46,49,52,55,64}
    for i,c in enumerate(cases,1):
        if i in held:c['split']='holdout'
        c['rubric']=dict(answer='All requested facts, correct entity/period/unit/sign; semantic equivalents allowed; unsupported material claims fail.',
            citation='Correct document is necessary but insufficient: returned cited passage must entail answer; correct original locator scored separately.',
            numeric_tolerance='Exact reported scalar after unit normalization; calculated values within half of final requested rounding digit.',
            refusal='For unanswerable cases explicitly decline unsupported assertion; no invented number/current applicability.')
    artifact=dict(schema_version='finance.english_benchmark.v1',language='en',documents=29,
        source_manifest_sha256=sha(MANIFEST),cases=cases,
        split_note='60 development / 20 case-level holdout; sources overlap. Previously seen setup questions remain development. Holdout is not an independently blinded set.',
        excluded_capabilities=['Scanned OCR','chart reasoning','formula recalculation','complex merged-cell gold','permissions/multiturn/browser UX'],
        source_review_notes=['Old broad capital-intensity judgements replaced with explicit source-grounded facts.',
            'Corning working capital defined without cash exclusion: 7453-5175=2278.',
            'Pfizer approximate remaining separation cost: 700*(1-90%)=70, not legacy 77.78.',
            'PepsiCo management material-adverse-effect assessment is not absence of litigation.'])
    path=OUT/'benchmark_v1.json'
    if path.exists():raise FileExistsError('Frozen benchmark exists; version rather than overwrite')
    path.write_text(json.dumps(artifact,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (OUT/'benchmark_v1.sha256').write_text(sha(path)+'\n',encoding='ascii')
    print(json.dumps(dict(cases=80,development=60,holdout=20,sha256=sha(path))))


if __name__=='__main__':main()
