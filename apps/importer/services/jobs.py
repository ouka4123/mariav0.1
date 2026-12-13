"""DB-backed job queue: immediate processing, retries and exponential backoff."""
from datetime import timedelta
import logging
import time

from django.db.models import F
from django.utils import timezone

from ..models import (
    ImportedProduct,
    ImportJob,
    ImportLog,
    IntakeStatus,
    JobStatus,
    TelegramMessage,
)
from .pipeline import process_message

logger = logging.getLogger(__name__)

BACKOFF_BASE_SECONDS = 30
BACKOFF_MAX_SECONDS = 300


def run_due_jobs(limit=10):
    """Claim and run due jobs. Safe to call from polling or a worker."""
    now = timezone.now()
    jobs = list(
        ImportJob.objects.filter(
            status__in=(JobStatus.PENDING, JobStatus.RETRY),
            scheduled_at__lte=now,
        )
        .select_related("message")
        .order_by("scheduled_at", "id")[:limit]
    )
    results = []
    for job in jobs:
        claimed = ImportJob.objects.filter(
            pk=job.pk,
            status__in=(JobStatus.PENDING, JobStatus.RETRY),
        ).update(
            status=JobStatus.RUNNING,
            started_at=now,
            attempts=F("attempts") + 1,
        )
        if not claimed:
            continue
        job.refresh_from_db()
        try:
            drafts = process_message(job.message)
            ImportJob.objects.filter(pk=job.pk).update(
                status=JobStatus.SUCCESS,
                finished_at=timezone.now(),
                last_error="",
            )
            results.append((job, True, drafts))
        except Exception as exc:
            error = str(exc)[:2000]
            if job.attempts >= job.max_attempts:
                ImportJob.objects.filter(pk=job.pk).update(
                    status=JobStatus.FAILED,
                    finished_at=timezone.now(),
                    last_error=error,
                )
                logger.error("Import job %s failed permanently: %s", job.pk, exc)
            else:
                delay = min(
                    BACKOFF_MAX_SECONDS,
                    BACKOFF_BASE_SECONDS * (2 ** max(0, job.attempts - 1)),
                )
                ImportJob.objects.filter(pk=job.pk).update(
                    status=JobStatus.RETRY,
                    scheduled_at=timezone.now() + timedelta(seconds=delay),
                    last_error=error,
                )
                # Allow the retry to claim the message again.
                TelegramMessage.objects.filter(pk=job.message_id).update(
                    intake_status=IntakeStatus.RECEIVED,
                )
                ImportLog.objects.create(
                    message=job.message,
                    stage="job",
                    level="warning",
                    text=f"Retry scheduled in {delay}s after failure: {error}",
                )
                logger.warning("Import job %s retry scheduled: %s", job.pk, exc)
            results.append((job, False, []))
    return results


def retry_message(message):
    """Requeue a message that has not produced any drafts yet."""
    if ImportedProduct.objects.filter(message=message).exists():
        return False, "This message already has drafts; edit them instead."
    TelegramMessage.objects.filter(pk=message.pk).update(
        intake_status=IntakeStatus.RECEIVED,
        error="",
        processed_at=None,
    )
    job = (
        ImportJob.objects.filter(message=message)
        .order_by("-created_at")
        .first()
    )
    if job is None:
        ImportJob.objects.create(message=message, stage="process")
    else:
        ImportJob.objects.filter(pk=job.pk).update(
            status=JobStatus.PENDING,
            scheduled_at=timezone.now(),
            attempts=0,
            last_error="",
            finished_at=None,
        )
    ImportLog.objects.create(
        message=message,
        stage="job",
        level="info",
        text="Manual retry requested.",
    )
    return True, "Retry queued."


def run_worker_forever(poll_interval=2):
    logger.info("Importer worker started (DB queue).")
    while True:
        results = run_due_jobs()
        if not results:
            time.sleep(max(0.5, float(poll_interval)))
