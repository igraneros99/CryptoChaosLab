"""Transactional Outbox relay worker.

Dispatches pending outbox_events rows to Redis (queue) and Azurite (snapshot archive)
with SELECT ... FOR UPDATE SKIP LOCKED, idempotent dispatch, and exponential backoff.
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import OutboxEvent, OutboxStatus
from app.tracing import extract_context, tracer

REDIS_HOST = os.getenv("REDIS_HOST", "127.0.0.1")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
QUEUE = os.getenv("SETTLEMENT_QUEUE", "settlement_queue")
BACKOFF_BASE_SECONDS = float(os.getenv("OUTBOX_BACKOFF_BASE", "1.0"))
BACKOFF_MAX_SECONDS = float(os.getenv("OUTBOX_BACKOFF_MAX", "60.0"))


def _utcnow():
    return datetime.now(UTC)


def fetch_pending(session: Session, limit: int = 10):
    now = _utcnow()
    stmt = (
        select(OutboxEvent)
        .where(OutboxEvent.status.in_([OutboxStatus.PENDING, OutboxStatus.FAILED]))
        .where((OutboxEvent.next_retry_at.is_(None)) | (OutboxEvent.next_retry_at <= now))
        .order_by(OutboxEvent.created_at)
        .with_for_update(skip_locked=True)
        .limit(limit)
    )
    return session.execute(stmt).scalars().all()


def _default_redis_client():
    import redis

    return redis.Redis(host=REDIS_HOST, port=REDIS_PORT, socket_timeout=5)


def dispatch_to_redis(event: OutboxEvent, redis_client=None) -> bool:
    client = redis_client or _default_redis_client()
    key = f"outbox:{event.id}:redis"
    # Idempotent: only push once per event.
    if not client.get(key):
        client.set(key, "1", nx=True)
        client.lpush(QUEUE, json.dumps(event.payload))
    return True


def dispatch_to_azurite(event: OutboxEvent, redis_client=None) -> bool:
    try:
        from app.storage import upload_snapshot

        key = f"outbox:{event.id}:azurite"
        client = redis_client or _default_redis_client()
        if client.get(key):
            return True
        snapshot = {
            "type": "outbox_event",
            "event_id": str(event.id),
            "aggregate_id": str(event.aggregate_id),
            "event_type": event.event_type,
            "payload": event.payload,
            "processed_at": _utcnow().isoformat(),
        }
        upload_snapshot(snapshot)
        client.set(key, "1", nx=True)
        return True
    except Exception as e:
        logging.getLogger(__name__).debug("azurite/outbox dispatch failed: %s", e)
        return False


def dispatch_event(event: OutboxEvent, redis_client=None, do_azurite: bool = True) -> tuple[bool, str | None]:
    try:
        tp = (event.payload or {}).get("traceparent")
        with tracer("outbox.dispatch").start_as_current_span("outbox.dispatch", context=extract_context(tp)):
            dispatch_to_redis(event, redis_client=redis_client)
            if do_azurite:
                ok = dispatch_to_azurite(event, redis_client=redis_client)
                if not ok:
                    return False, "azurite dispatch failed"
            return True, None
    except Exception as e:
        return False, str(e)


def relay_once(session: Session, limit: int = 10, redis_client=None, do_azurite: bool = True) -> dict:
    """Process up to `limit` pending events. Returns summary dict."""
    events = fetch_pending(session, limit=limit)
    processed = failed = 0
    for event in events:
        ok, error = dispatch_event(event, redis_client=redis_client, do_azurite=do_azurite)
        if ok:
            event.status = OutboxStatus.PROCESSED
            event.processed_at = _utcnow()
            event.attempts = (event.attempts or 0) + 1
            processed += 1
        else:
            event.attempts = (event.attempts or 0) + 1
            backoff = min(BACKOFF_BASE_SECONDS * (2 ** max(event.attempts - 1, 0)), BACKOFF_MAX_SECONDS)
            event.next_retry_at = datetime.now(UTC) + timedelta(seconds=backoff)
            event.status = OutboxStatus.FAILED
            failed += 1
        session.commit()
    return {"processed": processed, "failed": failed, "seen": len(events)}


def run_forever(session_factory, poll_interval: float = 2.0, limit: int = 10):
    while True:
        try:
            session = session_factory()
            try:
                relay_once(session, limit=limit)
            finally:
                session.close()
        except Exception:
            pass
        time.sleep(poll_interval)
