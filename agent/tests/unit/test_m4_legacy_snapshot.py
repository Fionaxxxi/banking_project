from contextlib import contextmanager
import json
from fastapi import HTTPException
import pytest
from agent.knowledge import wiki_service
from agent.knowledge.catalog import canonical,digest


def test_legacy_bytes_changed_between_guard_and_read_are_rejected(monkeypatch,tmp_path):
    from storage import document_store
    from agent.knowledge import runtime
    old={'chunks':[{'chunk_id':'c','text':'Original supported financial source text.'}]}
    path=tmp_path/'source.json';path.write_text(json.dumps(old))
    monkeypatch.setattr(document_store,'DOCS_DIR',str(tmp_path))
    def changed_after_guard(*args):path.write_text(json.dumps({'chunks':[{'chunk_id':'c','text':'Unverified replacement text.'}]}))
    monkeypatch.setattr(runtime,'verify_legacy_projection',changed_after_guard)
    class Cat:
        @contextmanager
        def transaction(self):yield None
        def version(self,*args):return {},{},{'projection_key':''}
        def validate_sources(self,*args):pass
    source=dict(document_id='source',manifest_id='legacy-fixture',projection_hash=digest(canonical(old)))
    with pytest.raises(HTTPException) as error:wiki_service.evidence(Cat(),None,[source])
    assert error.value.status_code==409 and error.value.detail=='wiki_legacy_projection_changed_during_read'
