"""Job dispatch, with an in-process mode.

Two backends. ``redis`` enqueues onto RQ for the worker container. ``inline``
runs the job synchronously in the calling process — which is what `make seed`,
the eval harness and the integration tests use, so none of them needs a running
Redis to exercise the real pipeline. The alternative, mocking the queue in
tests, would mean the thing under test is not the thing that ships.
"""

from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Any

from app.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)

QUEUE_NAME = "attest:documents"
# Generous: a 20-page scan with OCR plus a vision call is genuinely slow, and a
# timeout that fires mid-extraction leaves a document to be retried for nothing.
JOB_TIMEOUT_SECONDS = 900
JOB_RESULT_TTL_SECONDS = 3600


@lru_cache(maxsize=1)
def get_queue() -> Any:
    from redis import Redis
    from rq import Queue

    return Queue(
        QUEUE_NAME,
        connection=Redis.from_url(settings.REDIS_URL),
        default_timeout=JOB_TIMEOUT_SECONDS,
    )


def reset_queue() -> None:
    get_queue.cache_clear()


def enqueue_document(document_id: uuid.UUID) -> str | None:
    """Schedule processing. Returns a job id, or ``None`` when run inline.

    A failure to enqueue is deliberately not fatal to the upload: the document
    row exists and its status says ``uploaded``, so it can be reprocessed. Losing
    the file because the queue was briefly down would be the worse outcome.
    """
    from app.workers.tasks import process_document_task

    if settings.QUEUE_BACKEND == "inline":
        process_document_task(str(document_id))
        return None

    try:
        job = get_queue().enqueue(
            process_document_task,
            str(document_id),
            job_timeout=JOB_TIMEOUT_SECONDS,
            result_ttl=JOB_RESULT_TTL_SECONDS,
            failure_ttl=JOB_RESULT_TTL_SECONDS,
        )
        return job.id
    except Exception as exc:
        log.error("enqueue_failed", document_id=str(document_id), error=str(exc))
        return None


def queue_depth() -> int:
    if settings.QUEUE_BACKEND == "inline":
        return 0
    try:
        return len(get_queue())
    except Exception:  # pragma: no cover
        return -1
