"""Armazenamento local imutável dos corpos brutos (object storage do MVP, spec 2 e 3.2).

Endereçado por SHA-256: o mesmo conteúdo nunca é regravado e nenhum arquivo é sobrescrito.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

_SAFE = re.compile(r"^[A-Za-z0-9_.-]+$")


class RawStore:
    def __init__(self, base_dir: Path) -> None:
        self._base = base_dir

    def put(self, provider: str, sha256: str, body: bytes) -> str:
        if not _SAFE.match(provider) or not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise ValueError("provider/hash inválido para armazenamento")
        if hashlib.sha256(body).hexdigest() != sha256:
            raise ValueError("hash informado não confere com o conteúdo")
        directory = self._base / provider / sha256[:2]
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / sha256
        if target.exists():
            if target.stat().st_size != len(body):
                raise OSError(f"objeto bruto corrompido: {target}")
            return str(target.relative_to(self._base).as_posix())
        fd, tmp_name = tempfile.mkstemp(dir=directory, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(body)
            Path(tmp_name).replace(target)  # atômico no mesmo volume
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
        return str(target.relative_to(self._base).as_posix())

    def read(self, relative_path: str) -> bytes:
        path = (self._base / relative_path).resolve()
        if self._base.resolve() not in path.parents:
            raise ValueError("caminho fora do armazenamento bruto")
        return path.read_bytes()
