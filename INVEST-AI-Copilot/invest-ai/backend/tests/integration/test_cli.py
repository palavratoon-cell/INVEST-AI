from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import cli
from app.core import config
from app.db.models.market import Instrument, MarketBar

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _raw_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAW_STORAGE_DIR", str(tmp_path / "raw"))
    monkeypatch.delenv("BRAPI_TOKEN", raising=False)
    config.get_settings.cache_clear()


def test_seed_demo_then_track_then_backfill_is_skipped_without_token(
    session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["seed-demo"]) == cli.EXIT_OK
    assert session.scalar(select(func.count()).select_from(MarketBar)) == 2 * 260
    assert "SINTÉTICOS" in capsys.readouterr().out

    assert cli.main(["track", "DEMO3,NOPE3"]) == cli.EXIT_OK
    assert '"unknown": ["NOPE3"]' in capsys.readouterr().out
    assert session.scalar(select(func.count()).select_from(Instrument)) == 2

    # Sem BRAPI_TOKEN: não há chamada de rede nem dado inventado; exit code sinaliza SKIPPED.
    assert cli.main(["backfill", "--tickers", "PETR4"]) == cli.EXIT_SKIPPED
    assert "BRAPI_TOKEN" in capsys.readouterr().out


def test_import_cotahist_missing_file_fails_cleanly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(["import-cotahist", str(tmp_path / "nao-existe.TXT")])
    assert code == cli.EXIT_FAILED
    assert "não encontrado" in capsys.readouterr().out
