import json
from tool_layer.search_tool import SearchTool


def test_concatenated_company_title_matches_spaced_question(tmp_path):
    for key, title in [("a", "AMERICANEXPRESS_2022_10K"), ("b", "JPMORGAN_2022_10K")]:
        (tmp_path / (key + ".json")).write_text(json.dumps({"title": title}), encoding="utf8")
    tool = SearchTool(documents_dir=str(tmp_path), backend=object())
    assert tool._apply_explicit_source_scope("What are American Express common shares?", {}) == {"doc_ids": ["a"]}
    assert tool._apply_explicit_source_scope("Compare cash for all companies", {}) == {}
    assert tool._apply_explicit_source_scope("American Express", {"doc_ids": ["b"]}) == {"doc_ids": ["b"]}


def test_explicit_workbook_name_does_not_require_the_unknown_version(tmp_path):
    for key,title in [('validation','Risk Control Validations v2.3.4 October 2025'),('other','Treasury Results 2025')]:
        (tmp_path/(key+'.json')).write_text(json.dumps({'title':title}),encoding='utf-8')
    tool=SearchTool(documents_dir=str(tmp_path),backend=object())
    question='What version and month appear in the Risk Control Validations workbook title?'
    assert tool._apply_explicit_source_scope(question,{})=={'doc_ids':['validation']}
    assert tool._apply_explicit_source_scope(question,{'doc_ids':['other']})=={'doc_ids':['other']}


def test_explicit_report_qualifier_distinguishes_same_issuer(tmp_path):
    for key,title in [('finance','HSBC 4Q 2024 Data Pack'),('esg','HSBC ESG Datapack 2024'),('capital','HSBC Capital and TLAC Instruments 2024')]:
        (tmp_path/(key+'.json')).write_text(json.dumps({'title':title}),encoding='utf8')
    tool=SearchTool(documents_dir=str(tmp_path),backend=object())
    assert tool._apply_explicit_source_scope('In HSBC FY2024 ESG Data Pack Charitable Giving, what was total cash giving?',{})=={'doc_ids':['esg']}
    assert set(tool._apply_explicit_source_scope('HSBC results',{})['doc_ids'])=={'finance','esg','capital'}
    assert tool._apply_explicit_source_scope('HSBC ESG',{'doc_ids':['finance']})=={'doc_ids':['finance']}


def test_locations_are_copied_without_inference():
    tool = SearchTool(backend=object())
    meta = tool._chunk_metadata({"chunks": [{"index": 2, "page_start": 60, "page_end": 60}]}, 2)
    assert meta["page_start"] == 60
    assert tool._chunk_metadata({}, 0)["page_start"] is None


def test_short_issuer_names_do_not_match_inside_other_words(tmp_path):
    for key,title in [('amd','AMD_2022_10K'),('3m','3M_2022_10K')]:
        (tmp_path/(key+'.json')).write_text(json.dumps({'title':title}),encoding='utf8')
    tool=SearchTool(documents_dir=str(tmp_path),backend=object())
    assert tool._apply_explicit_source_scope('Explain Camden revenue of 3 million dollars',{}) == {}


def test_readme_explicit_acronym_can_identify_source(tmp_path):
    (tmp_path/'cdm.json').write_text(json.dumps({'title':'FINOS common-domain-model README.md','content':'The Common Domain Model (CDM) is a blueprint.'}),encoding='utf8')
    tool=SearchTool(documents_dir=str(tmp_path),backend=object())
    assert tool._apply_explicit_source_scope('What does the CDM README say?',{}) == {'doc_ids':['cdm']}


def test_document_format_and_filing_type_use_real_source_metadata():
    from tool_layer.search_tool import _matches_filters
    document={'title':'ISSUER_2022_10K','metadata':{'source_format':'pdf','filename':'report.pdf'}}
    assert _matches_filters({}, {'doc_type':'pdf'}, document)
    assert _matches_filters({}, {'doc_type':'10-K'}, document)
    assert not _matches_filters({}, {'doc_type':'docx'}, document)


def test_local_worksheet_basis_comes_from_nearest_original_section():
    document={'chunks':[{'index':8,'table_id':'sheet:Income','cell_range':"'Income'!A1:K1; 'Income'!A51:K81"}],
        'content_blocks':[{'table_id':'sheet:Income','cells':[
            {'cell_range':"'Income'!A46",'raw_value':'Constant currency ($m)'},
            {'cell_range':"'Income'!A53",'raw_value':'Profit before tax'},
            {'cell_range':"'Income'!H53",'raw_value':'32309'}]}]}
    metadata=SearchTool._chunk_metadata(document,8)
    assert metadata['local_section']=='Constant currency ($m)'
    assert metadata['local_section_range']=="'Income'!A46"
