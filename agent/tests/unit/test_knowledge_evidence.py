import copy
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from agent.knowledge.models import SourceRef,AuthorizedManifest,SourceSelection
from agent.knowledge.evidence import bind_evidence
from agent.schemas.tool_execution import Evidence,EvidenceV2
from agent.schemas.chat import ChatRequest,CitationV2


def source():
    return SourceRef(tenant_id='tenant',knowledge_base_id='kb',source_scope='personal',owner_user_id='alice',document_id='doc',document_version_id='version',content_hash='a'*64,projection_hash='b'*64,parse_run_id='parse',manifest_id='manifest',version=1).model_dump()


def evidence():
    return Evidence(doc_id='doc',chunk_id='chunk',title='Bank report',content='Income was USD 731 million.',score=.9,retrieval_query='Income',retrieval_mode='hybrid')


def test_legacy_adapter_preserves_unscoped_evidence():
    items=[evidence()]
    assert bind_evidence(items,None) is items


def test_tool_evidence_v2_binds_real_leaf_and_stable_identity():
    items=bind_evidence([evidence()],{'sources':[source()]})
    assert isinstance(items[0],EvidenceV2)
    assert items[0].source.document_version_id=='version'
    assert items[0].dependency.sources==[items[0].source]
    assert bind_evidence([evidence()],{'sources':[source()]})[0].evidence_id==items[0].evidence_id


def test_foreign_tool_evidence_never_reaches_model_observation():
    item=evidence();item.doc_id='foreign'
    with pytest.raises(HTTPException):bind_evidence([item],{'sources':[source()]})


@pytest.mark.parametrize('field,value',[('doc_id','foreign'),('chunk_id','tampered'),('evidence_id','f'*64)])
def test_v2_contract_rejects_inconsistent_identity(field,value):
    item=bind_evidence([evidence()],{'sources':[source()]})[0].model_dump()
    item[field]=value
    with pytest.raises(ValidationError):EvidenceV2.model_validate(item)


def test_manifest_rejects_cross_tenant_and_foreign_owner():
    payload=dict(manifest_id='request',actor_user_id='alice',tenant_id='tenant',expires_at_ms=9999999999999,sources=[source()])
    AuthorizedManifest.model_validate(payload)
    for field,value in [('tenant_id','other'),('actor_user_id','bob')]:
        changed={**payload,field:value}
        with pytest.raises(ValidationError):AuthorizedManifest.model_validate(changed)


def test_selection_cannot_silently_drop_private_sources():
    with pytest.raises(ValidationError):SourceSelection(mode='personal_only')
    with pytest.raises(ValidationError):SourceSelection(mode='enterprise_only',attachment_ids=['attachment'])
    with pytest.raises(ValidationError):SourceSelection(mode='mixed',personal_knowledge_base_ids=['kb'])


def test_chat_does_not_accept_forged_owner_or_manifest():
    for field in ('owner_user_id','authorized_manifest','tenant_id'):
        with pytest.raises(ValidationError):ChatRequest(query='Income?',**{field:'forged'})


def test_citation_v2_cannot_claim_a_different_dependency():
    item=bind_evidence([evidence()],{'sources':[source()]})[0]
    payload=dict(citation_id=1,title=item.title,doc_id=item.doc_id,chunk_id=item.chunk_id,source=item.source,evidence_id=item.evidence_id,dependency=item.dependency)
    CitationV2.model_validate(payload)
    changed=copy.deepcopy(payload);changed['dependency']=item.dependency.model_dump();changed['dependency']['sources'][0]['projection_hash']='c'*64
    with pytest.raises(ValidationError):CitationV2.model_validate(changed)


def test_feature_rollback_cannot_disable_deployment_catalog_guard(monkeypatch):
    from agent.knowledge.runtime import enabled
    monkeypatch.setenv('KNOWLEDGE_V2_ENABLED','false')
    monkeypatch.setenv('KNOWLEDGE_CATALOG_REQUIRED','true')
    assert enabled()


def test_catalog_source_scope_preserves_named_issuer_and_intersects_acl():
    from agent.knowledge.runtime import legacy_search_filters
    class Tool:
        def _apply_explicit_source_scope(self,query,filters):
            assert 'doc_ids' not in filters and 'doc_id' not in filters
            return {**filters,'doc_ids':['issuer','unauthorized']}
    result=legacy_search_filters(Tool(),'Issuer ticker',{'doc_ids':['issuer','other'],'doc_type':'pdf'},['issuer','other'])
    assert result=={'doc_type':'pdf','doc_ids':['issuer']}
    assert legacy_search_filters(Tool(),'Issuer ticker',{},['other'])['doc_ids']==[]


def test_catalog_source_scope_keeps_authorized_set_for_unnamed_queries():
    from agent.knowledge.runtime import legacy_search_filters
    class Tool:
        def _apply_explicit_source_scope(self,query,filters):return filters
    assert legacy_search_filters(Tool(),'What is revenue?',{},['one','two'])['doc_ids']==['one','two']
