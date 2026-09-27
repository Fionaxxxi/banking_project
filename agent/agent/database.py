from __future__ import annotations

import threading

from psycopg.rows import dict_row

_lock = threading.Lock()
_pools: dict[str, object] = {}


def get_pool(dsn: str):
    """Return one bounded lazy PostgreSQL pool per process and DSN."""
    with _lock:
        pool = _pools.get(dsn)
        if pool is None:
            try:
                from psycopg_pool import ConnectionPool
            except ImportError:
                return None
            pool = ConnectionPool(
                conninfo=dsn,
                min_size=1,
                max_size=10,
                timeout=10,
                open=False,
                kwargs={"row_factory": dict_row},
            )
            pool.open(wait=False)
            _pools[dsn] = pool
        return pool


class pooled_connection:
    def __init__(self, dsn: str):
        self.dsn = dsn
        self.pool = get_pool(dsn)
        self.context = None

    def __enter__(self):
        if self.pool is None:
            import psycopg
            self.context = psycopg.connect(self.dsn, row_factory=dict_row)
        else:
            self.context = self.pool.connection()
        return self.context.__enter__() if hasattr(self.context, "__enter__") else self.context

    def __exit__(self, exc_type, exc, tb):
        return self.context.__exit__(exc_type, exc, tb)
