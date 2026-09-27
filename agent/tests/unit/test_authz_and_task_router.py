from agent.authz import AccessContext, PolicyEngine, ResourcePolicy
from agent.routing import TaskRouter


def test_policy_is_deny_by_default_and_tenant_scoped():
    engine = PolicyEngine()
    ctx = AccessContext(user_id="u1", tenant_id="t1", permissions={"read"}, allowed_resource_ids={"doc-1"})
    assert engine.decide(ctx, "read", ResourcePolicy(resource_id="doc-1", tenant_id="t1")).allowed is True
    assert engine.decide(ctx, "read", ResourcePolicy(resource_id="doc-2", tenant_id="t1")).allowed is False
    assert engine.decide(ctx, "read", ResourcePolicy(resource_id="doc-1", tenant_id="t2")).allowed is False


def test_policy_wildcard_permission_satisfies_required_tool_permission():
    engine = PolicyEngine()
    ctx = AccessContext(user_id="admin", tenant_id="default", permissions={"*"}, roles={"admin"})
    policy = ResourcePolicy(
        resource_id="tool:search_documents",
        tenant_id="default",
        required_permissions={"tool:search_documents"},
    )

    assert engine.decide(ctx, "execute", policy).allowed is True


def test_router_escalates_formal_and_structured_tasks():
    router = TaskRouter()
    assert router.route("写一份行业调研报告", formal_report=True).level == "research"
    assert router.route("比较两个方案的优缺点").level == "standard_chat"
    assert router.route("今天的天气").level == "direct"
