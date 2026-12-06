"""Unit tests for documents.storage.owner_dir_name.

storage.py is deliberately dependency-free (no Django imports), so these
tests run without a database. They pin the security contract: the projected
directory name can never escape the upload root, no matter what the
X-Docubot-Owner header contained.
"""

from __future__ import annotations

import hashlib
import os
import posixpath
from pathlib import Path, PurePosixPath

import pytest
from documents.storage import (
    StorageError,
    delete_upload,
    log_safe,
    owner_dir_name,
    read_upload,
    upload_path,
    write_upload,
)

TRAVERSAL_PAYLOADS = [
    "../../etc",
    "../" * 10,
    "..",
    ".",
    "",
    None,
    "a/b/c",
    "..\\..\\win",
    "/etc/passwd",
    "C:\\Windows",
    "owner/../../other",
    "\x00\x01",
]


def test_owner_dir_name_cannot_escape_the_upload_root():
    for payload in TRAVERSAL_PAYLOADS:
        slug = owner_dir_name(payload)
        # The upload root is a Linux container path; model it with posix
        # semantics so the assertion holds on any host OS.
        resolved = posixpath.normpath(posixpath.join("/data/uploads", slug))
        assert resolved.startswith("/data/uploads/"), (payload, slug)
        # no component may traverse upward or be absolute
        assert ".." not in PurePosixPath(slug).parts
        assert not slug.startswith("/")


def test_owner_dir_name_fixed_character_class():
    for payload in TRAVERSAL_PAYLOADS:
        slug = owner_dir_name(payload)
        assert slug and len(slug) <= 64
        assert all(c.isalnum() or c in "._-" for c in slug)


def test_owner_dir_name_preserves_ordinary_owners():
    assert owner_dir_name("alice") == "alice"
    assert owner_dir_name("acme.team-7") == "acme.team-7"
    assert owner_dir_name("  bob  ") == "bob"


def test_owner_dir_name_caps_length():
    assert owner_dir_name("x" * 200) == "x" * 64


def test_owner_dir_name_empty_falls_back_to_shared():
    assert owner_dir_name("") == "_shared"
    assert owner_dir_name(None) == "_shared"
    assert owner_dir_name("<>:@") == "_shared"  # every char unsafe -> stripped


# ---------------------------------------------------------------------------
# log_safe — log-injection barrier (py/log-injection)
# ---------------------------------------------------------------------------

_FORGING_PAYLOADS = [
    "line1\nline2",  # LF splits the entry
    "line1\r\nline2",  # CRLF
    "line1\rline2",  # CR alone
    "\x1b[31mred\x1b[0m",  # ANSI re-colouring of a terminal
    "\x00\x01\x02",  # control bytes
]


def test_log_safe_cannot_forge_or_split_log_entries():
    for payload in _FORGING_PAYLOADS:
        token = log_safe(payload)
        assert "\n" not in token and "\r" not in token, payload
        assert all(c.isalnum() or c in "._-" for c in token), (payload, token)


def test_log_safe_preserves_ordinary_tokens():
    assert log_safe("report.pdf") == "report.pdf"
    assert log_safe("alice") == "alice"


def test_log_safe_truncates_and_handles_none():
    assert len(log_safe("x" * 500)) <= 200
    assert log_safe(None) == "<none>"


# ---------------------------------------------------------------------------
# upload volume helpers (write / read / delete)
# ---------------------------------------------------------------------------

DATA = b"hello docubot\n"
SHA = hashlib.sha256(DATA).hexdigest()


def test_write_then_read_roundtrip(upload_root):
    path = write_upload("alice", SHA, DATA)
    assert Path(path).parent == upload_root / "alice"
    assert read_upload("alice", SHA) == DATA


def test_write_leaves_no_temp_files(upload_root):
    write_upload("alice", SHA, DATA)
    assert sorted(p.name for p in (upload_root / "alice").iterdir()) == [SHA]


def test_rewrite_same_upload_is_idempotent(upload_root):
    write_upload("alice", SHA, DATA)
    write_upload("alice", SHA, DATA)
    assert read_upload("alice", SHA) == DATA


def test_upload_path_rejects_non_digest_checksums(upload_root):
    for bad in ("", None, "../../etc/passwd", "A" * 64, "0" * 63, SHA + "/x"):
        assert upload_path("alice", bad) is None


def test_upload_path_stays_under_root_for_hostile_owners(upload_root):
    root = os.path.normpath(str(upload_root))
    for payload in TRAVERSAL_PAYLOADS:
        target = upload_path(payload, SHA)
        assert target is not None
        assert target.startswith(root + os.sep)


def test_write_rejects_invalid_checksum(upload_root):
    with pytest.raises(StorageError):
        write_upload("alice", "not-a-digest", DATA)


def test_write_failure_is_reported_as_storage_error(upload_root):
    # A regular file where the owner directory should be makes makedirs fail,
    # the same way a read-only or missing volume would.
    (upload_root / "alice").write_bytes(b"in the way")
    with pytest.raises(StorageError):
        write_upload("alice", SHA, DATA)


def test_read_missing_returns_none(upload_root):
    assert read_upload("alice", SHA) is None


def test_delete_removes_the_file(upload_root):
    write_upload("alice", SHA, DATA)
    assert delete_upload("alice", SHA) is True
    assert read_upload("alice", SHA) is None
    assert delete_upload("alice", SHA) is False  # already gone: not an error


def test_owners_are_isolated_on_disk(upload_root):
    write_upload("alice", SHA, DATA)
    assert read_upload("bob", SHA) is None
