"""Tests for queue retries, failed download handling, and storage safety."""

import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.storage import download_remote_file, sanitize_filename, validate_file_bytes


def test_sanitize_filename_prevents_traversal():
    assert ".." not in sanitize_filename("../../etc/passwd")
    assert "/" not in sanitize_filename("a/b/c.pdf")
    assert "\\" not in sanitize_filename(r"C:\evil\file.pdf")


def test_validate_rejects_empty_and_bad_magic():
    with pytest.raises(ValueError):
        validate_file_bytes("empty.pdf", b"")
    with pytest.raises(ValueError):
        validate_file_bytes("fake.pdf", b"<html>not a pdf</html>")


def test_failed_document_download_raises_clean_error():
    with pytest.raises(Exception):
        download_remote_file("http://nonexistent.invalid-starr-host.local/file.pdf")
