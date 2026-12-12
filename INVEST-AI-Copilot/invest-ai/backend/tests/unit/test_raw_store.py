from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from app.ingestion.raw_store import RawStore


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_put_is_content_addressed_and_idempotent(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    body = b"payload"
    p1 = store.put("BRAPI", sha(body), body)
    p2 = store.put("BRAPI", sha(body), body)
    assert p1 == p2 == f"BRAPI/{sha(body)[:2]}/{sha(body)}"
    assert store.read(p1) == body
    assert [f.name for f in (tmp_path / "BRAPI").rglob("*") if f.is_file()] == [sha(body)]


def test_rejects_wrong_hash_and_unsafe_names(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    with pytest.raises(ValueError, match="confere"):
        store.put("BRAPI", sha(b"a"), b"b")
    with pytest.raises(ValueError, match="inválido"):
        store.put("../evil", sha(b"a"), b"a")
    with pytest.raises(ValueError, match="inválido"):
        store.put("BRAPI", "xyz", b"a")


def test_detects_corrupted_existing_object(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    path = store.put("CVM", sha(b"abcdef"), b"abcdef")
    (tmp_path / path).write_bytes(b"abc")
    with pytest.raises(OSError, match="corrompido"):
        store.put("CVM", sha(b"abcdef"), b"abcdef")


def test_read_blocks_path_traversal(tmp_path: Path) -> None:
    outside = tmp_path.parent / "secret.txt"
    outside.write_text("x")
    store = RawStore(tmp_path / "raw")
    (tmp_path / "raw").mkdir()
    with pytest.raises(ValueError, match="fora"):
        store.read("../secret.txt")
