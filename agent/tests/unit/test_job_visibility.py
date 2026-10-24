from types import SimpleNamespace
from unittest.mock import patch
from agent.api.job_routes import _can_read
from agent.authz.context import current_access_context
from agent.authz.models import AccessContext


def test_job_visibility_and_cancel_require_ownership_or_current_acl():
    job=SimpleNamespace(tenant_id='t',job_type='document_ingestion',resource_id='d',payload={'user_id':'alice'})
    token=current_access_context.set(AccessContext(user_id='bob',tenant_id='t'))
    try:
        with patch('agent.api.job_routes.permission_store.can_access_document',return_value=False):
            assert not _can_read(job)
        with patch('agent.api.job_routes.permission_store.can_access_document',return_value=True):
            assert _can_read(job)
            assert not _can_read(job,manage=True)
        current_access_context.set(AccessContext(user_id='alice',tenant_id='t'))
        assert _can_read(job,manage=True)
        current_access_context.set(AccessContext(user_id='alice',tenant_id='other',roles={'admin'}))
        assert not _can_read(job,manage=True)
    finally:
        current_access_context.reset(token)
