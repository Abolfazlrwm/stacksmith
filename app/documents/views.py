"""Document upload API.

POST /api/documents/ with a multipart file upload -> creates a Document
(in status=pending), writes the raw bytes to the upload volume, and the
post_save signal enqueues the ingest task.

GET /api/documents/ -> list this owner's documents with their ingestion
status, so the UI can show a progress indicator.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path, PurePath

from config.tenancy import owner_from_request
from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import HttpRequest
from rest_framework import serializers, status
from rest_framework.generics import ListCreateAPIView
from rest_framework.response import Response

from .ingestion import validate_upload
from .models import Document
from .storage import StorageError, log_safe, write_upload

logger = logging.getLogger(__name__)


# Cap the uploaded filename length so a malicious client cannot send a
# 10 MB filename string. The stored bytes are keyed by checksum, so the
# filename only matters for display + extension allow-listing.
MAX_FILENAME_LEN = 255


class DocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Document
        fields = (
            "id",
            "title",
            "kind",
            "source",
            "status",
            "chunk_count",
            "byte_size",
            "error",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "status",
            "chunk_count",
            "byte_size",
            "error",
            "created_at",
            "updated_at",
            "kind",
        )


class DocumentCreateSerializer(serializers.Serializer):
    """Multipart upload: title (optional) + file."""

    file = serializers.FileField()
    title = serializers.CharField(max_length=512, required=False, allow_blank=True)


class DocumentListCreateView(ListCreateAPIView):
    """GET /api/documents/ — list; POST /api/documents/ — upload."""

    serializer_class = DocumentSerializer
    # raw_text holds the whole extracted file and is never serialized;
    # deferring it keeps the list query from reading megabytes per row.
    queryset = Document.objects.defer("raw_text")

    def get_queryset(self):
        owner = owner_from_request(self.request)
        return self.queryset.filter(owner=owner)

    def create(self, request: HttpRequest, *args, **kwargs):
        owner = owner_from_request(request)
        ser = DocumentCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        upload = ser.validated_data["file"]

        # Reject path-traversal payloads and absurdly long names BEFORE
        # any disk I/O. We do not trust the client's filename for
        # storage (we key by checksum) but we still echo it back in the
        # response, so it must be a bare filename, not a path.
        name = upload.name or ""
        if not name or len(name) > MAX_FILENAME_LEN:
            return Response(
                {"detail": f"filename must be 1..{MAX_FILENAME_LEN} chars"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if PurePath(name).name != name or "/" in name or "\\" in name:
            return Response(
                {"detail": "filename must not contain path separators"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        title = ser.validated_data.get("title") or Path(name).stem

        # The app enforces its own ceiling instead of relying on nginx alone
        # (direct :8000 access in dev, or a proxy with a larger body limit).
        max_bytes = settings.DOCUBOT_MAX_UPLOAD_BYTES
        if upload.size is not None and upload.size > max_bytes:
            return Response(
                {"detail": f"file is larger than the {max_bytes} byte limit"},
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )

        # Read fully into memory — these are text documents, not videos.
        data = upload.read()
        checksum = hashlib.sha256(data).hexdigest()

        # Dedup: if this owner already has this exact file, return the
        # existing row instead of re-ingesting.
        existing = Document.objects.filter(owner=owner, checksum=checksum).first()
        if existing is not None:
            return Response(
                DocumentSerializer(existing).data,
                status=status.HTTP_200_OK,
            )

        # Validate BEFORE writing to disk — extension allow-list + magic
        # bytes + UTF-8 check. (ADR-0037.) Raises ValueError with a
        # user-facing message.
        try:
            kind = validate_upload(name, data)
        except ValueError as exc:
            # The validator's message is internal text; echo a generic reason
            # to the client and keep the specifics in the server log only.
            # Both the filename and the owner header are attacker-controlled,
            # so they are projected through log_safe() first: a raw CR/LF in
            # either value could forge or split log entries (py/log-injection).
            logger.warning(
                "rejected upload %s for owner %s: %s",
                log_safe(name),
                log_safe(owner),
                log_safe(str(exc)),
            )
            return Response(
                {"detail": "invalid or unsupported file"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # The stored filename is the hex digest, never the client-supplied
        # name; storage.upload_path() pins it to [0-9a-f]{64} and proves the
        # normalized path stays under the upload root (py/path-injection).
        try:
            write_upload(owner, checksum, data)
        except StorageError:
            logger.exception(
                "upload %s for owner %s: upload volume is not writable",
                log_safe(name),
                log_safe(owner),
            )
            return Response(
                {"detail": "document storage is unavailable; try again later"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        try:
            with transaction.atomic():
                doc = Document.objects.create(
                    owner=owner,
                    title=title,
                    kind=kind,
                    source=name,
                    checksum=checksum,
                    byte_size=len(data),
                    status=Document.Status.PENDING,
                )
        except IntegrityError:
            # Two concurrent uploads of the same file both passed the dedup
            # check above; uniq_owner_checksum let exactly one insert win.
            # The loser returns the winner's row, same as a sequential dup.
            existing = Document.objects.filter(owner=owner, checksum=checksum).first()
            if existing is None:
                raise
            return Response(
                DocumentSerializer(existing).data, status=status.HTTP_200_OK
            )
        # The post_save signal enqueues the ingest task on commit.
        return Response(
            DocumentSerializer(doc).data,
            status=status.HTTP_201_CREATED,
        )
