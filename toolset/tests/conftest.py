import sys
from pathlib import Path
import pytest

# Add toolset folder to sys.path to allow importing tool_layer and agent_layer packages
toolset_dir = Path(__file__).resolve().parent.parent
project_root = toolset_dir.parent
for source_dir in (
    toolset_dir,
    project_root / "agent",
    project_root / "data-pipeline",
    project_root / "data-persistence",
):
    if str(source_dir) not in sys.path:
        sys.path.insert(0, str(source_dir))


@pytest.fixture(autouse=True)
def isolate_toolset_unit_tests_from_persistent_acl(monkeypatch):
    """Fake-backend tests must not depend on documents left in the developer ACL DB."""
    try:
        from agent.authz.store import permission_store
    except ImportError:
        yield
        return
    monkeypatch.setattr(permission_store, "allowed_doc_ids_fail_closed", lambda _user, _tenant: None)
    yield
