"""Filesystem and log helpers for untrusted strings.

Owner names originate from the X-Docubot-Owner request header and are
persisted verbatim in the database, so they must never be used as a path
component verbatim. owner_dir_name() projects an owner onto a fixed
character class ([A-Za-z0-9._-], max 64 chars), which rules out path
traversal ("..", "/", "\\"), absolute-path escapes and empty components.
The closing re.fullmatch guard is a whitelist validation barrier: nothing
may leave this module as a path component unless it strictly matches the
allowed charset, which keeps the projection provable for taint analysis
(py/path-injection) as well as for humans.

Two distinct owners can project onto the same directory name only when
they normalize to the same slug; upload bytes are keyed by content
checksum, so such a collision yields identical bytes and is harmless.
"""

from __future__ import annotations

import contextlib
import os
import re
import tempfile

_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9._-]")
_SAFE_SLUG = re.compile(r"[A-Za-z0-9._-]{1,64}")

# Character class accepted in log-safe projections. It excludes every
# control character (CR, LF, ESC, ...) so a projected token cannot forge,
# split or re-colour log entries (py/log-injection).
_SAFE_LOG_TOKEN = re.compile(r"[A-Za-z0-9._-]{0,200}")


def owner_dir_name(owner: str | None) -> str:
    """Return a filesystem-safe directory name for an owner's uploads."""
    raw = (owner or "").strip()
    slug = _UNSAFE_CHARS.sub("_", raw).strip("._-")[:64]
    # Whitelist guard: only a slug that strictly matches the safe charset
    # may reach the filesystem; anything else collapses to "_shared".
    if not _SAFE_SLUG.fullmatch(slug):
        return "_shared"
    return slug


def log_safe(value: str | None, limit: int = 200) -> str:
    """Project untrusted text onto a whitelist charset for log entries.

    User-supplied strings (request headers, filenames, exception text
    that embeds a filename) must not reach the logging sink verbatim:
    CR/LF would let a caller forge log lines. CR and LF are escaped
    first (the newline-escape step), then every remaining character
    outside the whitelist is replaced with "_" and the result must
    strictly match the whitelist before it is returned; otherwise a
    fixed "<redacted>" token is used, so the returned string is always
    safe.
    """
    if value is None:
        return "<none>"
    # Escape line breaks before any further projection: \r\n and \n are
    # turned into a literal backslash-n so the text can neither split nor
    # forge a log entry. (\r is handled by the character projection below.)
    line_safe = value.replace("\r\n", "\\n").replace("\n", "\\n")
    projected = _UNSAFE_CHARS.sub("_", line_safe)[:limit]
    if not _SAFE_LOG_TOKEN.fullmatch(projected):
        return "<redacted>"
    return projected


# ---------------------------------------------------------------------------
# Upload volume access
# ---------------------------------------------------------------------------
#
# Raw upload bytes live at <DOCUBOT_UPLOAD_ROOT>/<owner_dir_name(owner)>/<sha256>.
# The API writes them, the ingest worker reads them, and deleting a document
# removes them. All three paths go through upload_path(), which is the single
# traversal guard (it used to be duplicated in views.py and tasks.py).

_SHA256_HEX = re.compile(r"[0-9a-f]{64}")


class StorageError(OSError):
    """The upload volume could not be read or written."""


def upload_root() -> str:
    from django.conf import settings

    return os.path.normpath(getattr(settings, "DOCUBOT_UPLOAD_ROOT", "/data/uploads"))


def upload_path(owner: str | None, checksum: str | None) -> str | None:
    """Return the on-disk path for an upload, or None if it cannot be proven safe.

    The checksum must be a lowercase SHA-256 hex digest (the whitelist is a
    taint barrier for py/path-injection) and the normalized candidate must
    stay under the normalized upload root.
    """
    if not _SHA256_HEX.fullmatch(checksum or ""):
        return None
    root = upload_root()
    target = os.path.normpath(os.path.join(root, owner_dir_name(owner), str(checksum)))
    if not target.startswith(root + os.sep):
        return None
    return target


def write_upload(owner: str, checksum: str, data: bytes) -> str:
    """Atomically persist upload bytes; returns the final path.

    Writes to a uniquely named temp file in the destination directory and
    renames it into place, so two concurrent uploads of the same file can
    never interleave writes into one temp file, and a reader never sees a
    partially written file. Raises StorageError on any filesystem failure.
    """
    target = upload_path(owner, checksum)
    if target is None:
        raise StorageError("upload target is not inside the upload root")
    directory = os.path.dirname(target)
    try:
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".upload-", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, target)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
    except OSError as exc:
        raise StorageError(f"cannot write to upload volume: {exc.strerror}") from exc
    return target


def read_upload(owner: str | None, checksum: str | None) -> bytes | None:
    """Return the stored bytes, or None if the file is missing or unsafe."""
    target = upload_path(owner, checksum)
    if target is None or not os.path.exists(target):
        return None
    with open(target, "rb") as fh:
        return fh.read()


def delete_upload(owner: str | None, checksum: str | None) -> bool:
    """Remove the stored bytes. Returns True if a file was removed.

    Missing files are not an error (the volume may have been rotated); any
    other failure is logged by the caller and must not block deleting the
    database row, which is the user-visible source of truth.
    """
    target = upload_path(owner, checksum)
    if target is None:
        return False
    try:
        os.unlink(target)
    except FileNotFoundError:
        return False
    return True
