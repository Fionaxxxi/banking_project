from __future__ import annotations

from pathlib import Path

import psycopg


def apply_platform_schema(database_url: str) -> None:
    """Idempotent startup migration for the current deployment bundle."""
    if not database_url:
        return
    root = Path(__file__).resolve().parents[2]
    with psycopg.connect(database_url) as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext('bank-agent-platform-schema-v2'))")
        for filename in ("001_research.sql", "002_platform.sql", "003_knowledge.sql", "004_parse_quality.sql", "005_multimodal.sql", "006_wiki.sql", "007_online_governance.sql"):
            sql = (root / "deploy" / "postgres" / filename).read_text(encoding="utf-8")
            cur.execute(sql)
