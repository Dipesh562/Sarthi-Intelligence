from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import text

from app.extensions import db

logger = logging.getLogger(__name__)

LOCK_DAILY_STATE = 900101
LOCK_CLEANUP_EXPIRED = 900102
LOCK_BOOT_SEED = 900103
LOCK_PII_REDACT = 900104


@contextmanager
def pg_advisory_lock(lock_id: int) -> Iterator[bool]:
    """
    PostgreSQL session-level non-blocking advisory lock (`pg_try_advisory_lock`).
    Prevents concurrent Gunicorn workers / cron invocations from running the same job twice.
    On SQLite (single-node dev/test), logs at debug level and yields True.
    """
    dialect = db.engine.dialect.name.lower()
    if "postgres" not in dialect:
        logger.debug("Advisory lock %s treated as acquired on non-Postgres dialect (%s).", lock_id, dialect)
        yield True
        return

    acquired = False
    conn = db.engine.connect()
    try:
        res = conn.execute(text("SELECT pg_try_advisory_lock(:lock_id)"), {"lock_id": int(lock_id)}).scalar()
        acquired = bool(res)
        if not acquired:
            logger.warning("Skipping job: pg_try_advisory_lock(%s) is already held by another worker.", lock_id)
        yield acquired
    finally:
        if acquired:
            try:
                conn.execute(text("SELECT pg_advisory_unlock(:lock_id)"), {"lock_id": int(lock_id)})
            except Exception as err:
                logger.warning("pg_advisory_unlock(%s) notice: %s", lock_id, err)
        conn.close()
