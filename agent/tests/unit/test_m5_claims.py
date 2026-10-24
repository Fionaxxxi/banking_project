from agent.research.claims import verify
from agent.evidence.store import ResearchEvidence


def source(text='Revenue was USD 125 million in 2025.'):
    return ResearchEvidence(evidence_id='e1',research_id='r',task_id='t',canonical_uri='document://d',
        excerpt=text,metadata={'source':{'document_version_id':'v1'}})


def test_matching_number_still_requires_semantic_review():
    c=verify('Revenue was USD 125 million in 2025. [Evidence e1]',[source()])[0]
    assert c['structural_status']=='passed' and c['semantic_status']=='pending_review'


def test_units_and_unknown_citations_block_release():
    c=verify('Revenue was USD 125 billion in 2025. [Evidence e1] [Evidence forged]',[source()])[0]
    assert c['structural_status']=='failed' and c['unknown_citations']==['forged']
    assert 'USD 125 billion' in c['unsupported_values_or_units']


def test_uncited_financial_claim_is_reported():
    assert verify('Revenue was USD 999 million.',[])[0]['structural_status']=='failed'


def test_unbound_evidence_is_not_verified():
    e=source();e.metadata={}
    assert verify('Revenue was USD 125 million. [Evidence e1]',[e])[0]['structural_status']=='failed'


def test_number_agreement_does_not_prove_entity_or_metric():
    c=verify('Net income was USD 125 million in 2025. [Evidence e1]',[source()])[0]
    assert c['semantic_status']=='pending_review'


def test_currency_and_negative_sign_cannot_change():
    assert verify('Revenue was EUR 125 million. [Evidence e1]',[source()])[0]['structural_status']=='failed'
    assert verify('Revenue was USD -125 million. [Evidence e1]',[source()])[0]['structural_status']=='failed'


def test_percent_symbol_is_equivalent_but_basis_points_are_not():
    assert verify('LCR was 142%. [Evidence e1]',[source('LCR was 142 percent.')])[0]['structural_status']=='passed'
    assert verify('LCR was 142 bps. [Evidence e1]',[source('LCR was 142 percent.')])[0]['structural_status']=='failed'


def test_numeric_substrings_are_not_equal_values():
    assert verify('Value was 14. [Evidence e1]',[source('Value was 142.')])[0]['structural_status']=='failed'
    assert verify('Value was 125. [Evidence e1]',[source('Value was -125.')])[0]['structural_status']=='failed'


def test_execution_counts_use_the_server_evidence_set():
    e=source()
    assert verify('Retrieved 1 evidence components from 1 distinct document versions. [Evidence e1]',[e])[0]['structural_status']=='passed'
    assert verify('Retrieved 2 evidence components from 1 distinct document versions. [Evidence e1]',[e])[0]['structural_status']=='failed'
