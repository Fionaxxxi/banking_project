import pytest
from pipeline.wiki.compiler import bind,compile_pages,parse_proposals
from agent.knowledge.wiki_contracts import WikiBuildRequest


def fixture():
    s={'document_id':'bank-uk','version':1}
    text='Meridian Bank UK defines Liquidity coverage ratio (LCR) as liquid assets divided by net cash outflows in 2025.'
    e={'a':dict(text=text,source=s)}
    c=dict(page_type='concept',name='Liquidity coverage ratio',qualifier='2025',aliases=['LCR'],evidence_id='a',support_quote=text)
    return c,e


def test_exact_offsets_and_facts_preserved():
    c,e=fixture();v=bind(c,e)
    assert e['a']['text'][v['offset_start']:v['offset_end']]==c['support_quote']
    p=compile_pages([c],e,{})['pages'][0]
    assert p['claims'][0]['text']==c['support_quote'] and not p['citation_authority']


@pytest.mark.parametrize('change',[
    {'support_quote':'Liquidity coverage ratio is always required to exceed 300 percent.'},
    {'aliases':['cash reserve']},{'name':'Different Bank'},{'qualifier':'2026'},
    {'evidence_id':'forged'},{'page_type':'comparison'},{'owner_id':'other'},
])
def test_unsupported_proposals_cannot_publish(change):
    c,e=fixture()
    with pytest.raises(ValueError):bind(dict(c,**change),e)


def test_same_name_without_boundary_stays_distinct():
    c,e=fixture();d=dict(c,evidence_id='b',qualifier='');c['qualifier']=''
    e['b']=dict(e['a'],source={'document_id':'bank-us','version':1})
    r=compile_pages([c,d],e,{})
    assert len(r['pages'])==3 and len(r['ambiguous_aliases']['lcr'])==2


def test_same_date_does_not_merge_different_entities():
    c,e=fixture();e['b']=dict(e['a'],source={'document_id':'other-bank','version':1})
    assert len(compile_pages([c,dict(c,evidence_id='b')],e,{})['pages'])==3


def test_repair_only_drops_unsupported_alias_once():
    c,e=fixture();c['aliases']=['LCR','invented alias'];r=compile_pages([c],e,{})
    assert r['pages'][0]['aliases']==['LCR'] and r['repair_rounds']==1


def test_fingerprint_includes_model_and_source_version():
    c,e=fixture();a=compile_pages([c],e,{'model':'a'})
    b=compile_pages([c],e,{'model':'b'})
    assert a['pages'][0]['input_hash']!=b['pages'][0]['input_hash']
    e['a']['source']['version']=2
    assert a['pages'][0]['input_hash']!=compile_pages([c],e,{'model':'a'})['pages'][0]['input_hash']


@pytest.mark.parametrize('raw',['{"candidates":{},"x":1}','{"candidates":[] ,"authority":true}','[]','not json'])
def test_invalid_model_envelope(raw):
    with pytest.raises(ValueError):parse_proposals(raw)


def test_no_supported_claims_is_failure():
    with pytest.raises(ValueError):compile_pages([],{}, {})


@pytest.mark.parametrize('extra',[{'scope':'enterprise'},{'owner_id':'other'},{'max_pages':100},{'complete_source_list':False},{'remote_processing_allowed':False}])
def test_request_cannot_forge_scope_or_budget(extra):
    with pytest.raises(ValueError):WikiBuildRequest.model_validate({**dict(knowledge_base_id='a',idempotency_key='a',remote_processing_allowed=True),**extra})
