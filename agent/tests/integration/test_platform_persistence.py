import os
from uuid import uuid4

import pytest

pytestmark=pytest.mark.skipif(not os.getenv("TEST_POSTGRES_DSN"),reason="TEST_POSTGRES_DSN not configured")


def test_postgres_auth_chat_and_memory_are_tenant_isolated():
    import psycopg
    from agent.authz.postgres_store import PostgresPermissionStore
    from agent.memory.long_term import MemoryNamespace
    from agent.memory.postgres_store import PostgresLongTermMemoryStore
    from agent.platform_bootstrap import apply_platform_schema
    from storage.chat_history_store import PostgresChatHistoryStore

    dsn=os.environ["TEST_POSTGRES_DSN"];apply_platform_schema(dsn);suffix=uuid4().hex;tenant=f"tenant-{suffix}";user=f"user-{suffix}";doc=f"doc-{suffix}"
    auth=PostgresPermissionStore(dsn);auth.upsert_user(user,"Tester",tenant_id=tenant);auth.set_document_acl(doc,tenant,"Private","users",[user])
    assert auth.allowed_doc_ids(user,tenant)=={doc};assert auth.allowed_doc_ids("other",tenant)==set()
    chat=PostgresChatHistoryStore(dsn);trace=f"trace-{suffix}";chat.add_record(trace,"q","a","success",12,"s1",tenant_id=tenant,user_id=user)
    assert chat.get_session_messages("s1",tenant_id=tenant,user_id=user)[-1]["content"]=="a"
    memory=PostgresLongTermMemoryStore(dsn);namespace=MemoryNamespace(tenant,user,"s1");fact_id=memory.remember(namespace,"关注 LCR",category="metric")
    assert any(row["id"]==fact_id for row in memory.list_facts(namespace));assert memory.list_facts(MemoryNamespace(tenant,"other","s1"))==[]
    with psycopg.connect(dsn) as conn,conn.cursor() as cur:
        cur.execute("DELETE FROM memory_facts WHERE tenant_id=%s",(tenant,));cur.execute("DELETE FROM session_summaries WHERE tenant_id=%s",(tenant,));cur.execute("DELETE FROM chat_history WHERE tenant_id=%s",(tenant,));cur.execute("DELETE FROM document_acl WHERE tenant_id=%s",(tenant,));cur.execute("DELETE FROM documents WHERE tenant_id=%s",(tenant,));cur.execute("DELETE FROM users WHERE tenant_id=%s",(tenant,));cur.execute("DELETE FROM departments WHERE tenant_id=%s",(tenant,))
