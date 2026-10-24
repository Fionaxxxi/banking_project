"""Bind tool evidence to server-authorized immutable leaves before model use."""
from fastapi import HTTPException
from agent.knowledge.catalog import digest
from agent.knowledge.models import SourceRef,Dependency


def bind_evidence(evidence, manifest):
    if manifest is None:
        return evidence
    from agent.schemas.tool_execution import EvidenceV2
    sources={source['document_id']:source for source in manifest['sources']}
    result=[]
    for item in evidence:
        source=sources.get(item.doc_id)
        if source is None:
            raise HTTPException(409,'unverified_evidence')
        ref=SourceRef.model_validate(source)
        if item.source is not None and item.source!=ref:
            raise HTTPException(409,'source_changed')
        identity=digest((ref.document_version_id+':'+ref.projection_hash+':'+item.chunk_id).encode())
        payload=item.model_dump()
        payload.update(schema_version='knowledge.evidence.v2',source=ref,evidence_id=identity,
                       dependency=Dependency(artifact_id='evidence:'+identity,sources=[ref]))
        result.append(EvidenceV2.model_validate(payload))
    return result
