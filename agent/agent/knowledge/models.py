from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid')


class SourceSelection(Strict):
    mode: Literal['enterprise_only','personal_only','attachment_only','mixed']='enterprise_only'
    enterprise_knowledge_base_ids: list[str]=Field(default_factory=list)
    personal_knowledge_base_ids: list[str]=Field(default_factory=list)
    attachment_ids: list[str]=Field(default_factory=list)

    @model_validator(mode='after')
    def scope(self):
        groups=[self.enterprise_knowledge_base_ids,self.personal_knowledge_base_ids,self.attachment_ids]
        if any(len(g)!=len(set(g)) or any(not x.strip() for x in g) for g in groups):raise ValueError('invalid source IDs')
        if self.mode=='mixed':
            if sum(bool(g) for g in groups)<2:raise ValueError('mixed requires explicit scopes')
        else:
            n=['enterprise_only','personal_only','attachment_only'].index(self.mode)
            if any(g for i,g in enumerate(groups) if i!=n) or (n>0 and not groups[n]):raise ValueError('explicit private selection required')
        return self


class LibraryCreate(Strict):
    name: str=Field(min_length=1,max_length=160)
    source_scope: Literal['enterprise','personal','attachment']='personal'
    idempotency_key: str=Field(min_length=1,max_length=150)
    context_id: str | None=None
    expires_at_ms: int | None=None

    @model_validator(mode='after')
    def attachment(self):
        if self.source_scope=='attachment':
            if not self.context_id or self.expires_at_ms is None:raise ValueError('attachment context and TTL required')
        elif self.context_id is not None or self.expires_at_ms is not None:raise ValueError('persistent library has no TTL')
        return self


class SourceRef(Strict):
    tenant_id: str
    knowledge_base_id: str
    source_scope: Literal['enterprise','personal','attachment']
    owner_user_id: str
    document_id: str
    document_version_id: str
    content_hash: str=Field(pattern=r'^[a-f0-9]{64}$')
    projection_hash: str=Field(pattern=r'^[a-f0-9]{64}$')
    parse_run_id: str
    manifest_id: str
    version: int=Field(ge=1)
    expires_at_ms: int | None=None
    attachment_context_id: str | None=None

    @model_validator(mode='after')
    def source_boundary(self):
        if self.source_scope!='enterprise' and not self.owner_user_id:raise ValueError('private owner required')
        if self.source_scope=='attachment':
            if not self.attachment_context_id or self.expires_at_ms is None:raise ValueError('attachment context and TTL required')
        elif self.attachment_context_id is not None or self.expires_at_ms is not None:raise ValueError('persistent source cannot expire as attachment')
        return self


class Dependency(Strict):
    schema_version: Literal['knowledge.dependency.v1']='knowledge.dependency.v1'
    artifact_id: str
    sources: list[SourceRef]=Field(min_length=1)

    @model_validator(mode='after')
    def closure(self):
        if len({s.tenant_id for s in self.sources})!=1:raise ValueError('cross-tenant dependency')
        if len({s.document_version_id for s in self.sources})!=len(self.sources):raise ValueError('duplicate dependency')
        return self


class AuthorizedManifest(Strict):
    schema_version: Literal['knowledge.authorized_manifest.v1']='knowledge.authorized_manifest.v1'
    manifest_id: str=Field(min_length=1)
    actor_user_id: str=Field(min_length=1)
    tenant_id: str=Field(min_length=1)
    sources: list[SourceRef]
    expires_at_ms: int=Field(ge=1)

    @model_validator(mode='after')
    def boundary(self):
        if any(source.tenant_id!=self.tenant_id or (source.source_scope!='enterprise' and source.owner_user_id!=self.actor_user_id) for source in self.sources):raise ValueError('manifest identity mismatch')
        if len({source.document_id for source in self.sources})!=len(self.sources):raise ValueError('duplicate manifest source')
        return self


def validate_evidence_binding(doc_id,chunk_id,source,evidence_id,dependency):
    import hashlib
    if doc_id!=source.document_id or dependency.sources!=[source]:raise ValueError('evidence source mismatch')
    expected=hashlib.sha256((source.document_version_id+':'+source.projection_hash+':'+chunk_id).encode()).hexdigest()
    if evidence_id!=expected:raise ValueError('evidence identity mismatch')
