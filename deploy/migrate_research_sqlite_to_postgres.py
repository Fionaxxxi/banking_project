"""Idempotently migrate Deep Research state from SQLite to PostgreSQL."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
from pathlib import Path

from agent.research.production import PostgresResearchStore
from agent.research.schemas import ResearchJob


def migrate(sqlite_path: Path, dsn: str) -> dict[str, int]:
    if not sqlite_path.is_file():
        raise FileNotFoundError(f"SQLite research database not found: {sqlite_path}")
    source = sqlite3.connect(str(sqlite_path))
    source.row_factory = sqlite3.Row
    target = PostgresResearchStore(dsn)
    source_tag = hashlib.sha256(str(sqlite_path.resolve()).encode()).hexdigest()[:16]
    counts = {"jobs": 0, "events": 0, "checkpoints": 0}

    with target._connect() as conn, conn.cursor() as cur:
        for row in source.execute("select id,payload from research_jobs order by id"):
            job = ResearchJob.model_validate_json(row["payload"])
            payload = json.dumps(json.loads(job.model_dump_json()), ensure_ascii=False)
            cur.execute(
                "insert into research_jobs(id,tenant_id,status,version,payload,created_at,updated_at) values(%s,%s,%s,%s,%s,%s,%s) "
                "on conflict(id) do update set tenant_id=excluded.tenant_id,status=excluded.status,version=excluded.version,payload=excluded.payload,updated_at=excluded.updated_at "
                "where research_jobs.version <= excluded.version",
                (job.research_id, job.request.tenant_id, job.status.value, job.version, payload, job.created_at, job.updated_at),
            )
            counts["jobs"] += 1

        tables = {row[0] for row in source.execute("select name from sqlite_master where type='table'")}
        if "research_events" in tables:
            for row in source.execute("select id,research_id,payload from research_events order by id"):
                cur.execute(
                    "insert into research_events(research_id,source_key,payload) values(%s,%s,%s) "
                    "on conflict(source_key) where source_key is not null do nothing",
                    (row["research_id"], f"sqlite:{source_tag}:event:{row['id']}", row["payload"]),
                )
                counts["events"] += int(cur.rowcount == 1)
        if "research_checkpoints" in tables:
            for row in source.execute("select id,research_id,payload from research_checkpoints order by id"):
                job = ResearchJob.model_validate_json(row["payload"])
                cur.execute(
                    "insert into research_checkpoints(id,research_id,version,payload) values(%s,%s,%s,%s) "
                    "on conflict(id) do update set version=excluded.version,payload=excluded.payload,created_at=now()",
                    (row["id"], row["research_id"], job.version, row["payload"]),
                )
                counts["checkpoints"] += 1
    source.close()
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite", default=os.getenv("RESEARCH_DB_PATH", "data-persistence/data/research.sqlite3"))
    parser.add_argument("--dsn", default=os.getenv("RESEARCH_DATABASE_URL", ""))
    args = parser.parse_args()
    if not args.dsn:
        parser.error("provide --dsn or RESEARCH_DATABASE_URL")
    counts = migrate(Path(args.sqlite), args.dsn)
    print(json.dumps(counts, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
