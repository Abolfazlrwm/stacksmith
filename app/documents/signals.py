"""Signals — kick off ingestion when a Document is created."""

import logging

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Document

log = logging.getLogger(__name__)


def enqueue_ingestion(document_id: int) -> bool:
    """Send the ingest task to the broker. Returns False if the broker is down.

    A broker outage must not turn a successful upload into an HTTP 500: the
    bytes and the row are already persisted, so the document simply stays
    `pending` and can be retried with POST /api/documents/<id>/reindex/.
    """
    # Import lazily so the signal module does not require Celery at import time
    # (e.g. during makemigrations on a fresh checkout).
    from .tasks import ingest_document

    try:
        ingest_document.delay(document_id)
    except Exception:  # noqa: BLE001 - kombu raises a family of transport errors
        log.exception("could not enqueue ingestion for document %s", document_id)
        return False
    return True


@receiver(post_save, sender=Document)
def queue_ingestion(sender, instance, created, **kwargs):
    """When a Document is first created, enqueue the ingest task.

    The task is sent only after the surrounding transaction commits, so the
    worker can never pick up an id whose row is not yet visible to it.
    """
    if not created:
        return
    if instance.status != Document.Status.PENDING:
        return
    document_id = instance.id
    transaction.on_commit(lambda: enqueue_ingestion(document_id))
