"""Worker entry points.

Thin by design: a task opens a session, calls the orchestrator, and closes it.
Everything else lives in ``pipeline/`` so it can be run from the eval harness,
the seed script and the tests without a worker process in the picture.
"""

from __future__ import annotations

import uuid

from app.config import settings
from app.core.logging import configure_logging, get_logger, new_request_id
from app.db.session import SessionLocal

log = get_logger(__name__)


def process_document_task(document_id: str) -> dict[str, str]:
    """Process one document. Never raises to the queue.

    RQ would retry a raised exception, and a document that fails deterministically
    — a corrupt PDF, an unreadable scan — would be retried forever. The
    orchestrator already records the failure where a reviewer can see it, which
    is the useful outcome.
    """
    new_request_id()
    from app.pipeline.orchestrator import process_document

    with SessionLocal() as db:
        try:
            document = process_document(db, uuid.UUID(document_id))
            return {"document_id": document_id, "status": document.status.value}
        except Exception as exc:
            log.error("task_failed", document_id=document_id, exc_info=exc)
            return {"document_id": document_id, "status": "failed", "error": str(exc)}


def run_worker() -> None:  # pragma: no cover — process entry point
    """`python -m app.workers.tasks` — the worker container's command."""
    from redis import Redis
    from rq import Queue, Worker

    from app.workers.queue import QUEUE_NAME

    configure_logging(json_output=settings.is_production)
    connection = Redis.from_url(settings.REDIS_URL)
    log.info("worker_starting", queue=QUEUE_NAME, redis=settings.REDIS_URL)
    Worker([Queue(QUEUE_NAME, connection=connection)], connection=connection).work(
        with_scheduler=True
    )


if __name__ == "__main__":  # pragma: no cover
    run_worker()
