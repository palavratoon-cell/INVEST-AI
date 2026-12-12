"""CLI operacional: `python -m app.cli <comando>` (usado por `make seed-demo`, `make backfill`)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_session_factory
from app.core.logging import configure_logging
from app.core.time import SAO_PAULO, utc_now
from app.db.models.market import Instrument
from app.demo.fixtures import seed_demo
from app.ingestion.factory import build_jobs, build_service
from app.ingestion.jobs import IngestionJobs, JobResult
from app.providers.base import ProviderError

EXIT_OK, EXIT_FAILED, EXIT_SKIPPED = 0, 1, 2


def _print(result: JobResult | dict[str, object]) -> None:
    if isinstance(result, JobResult):
        payload: dict[str, object] = {
            "run_id": str(result.run_id),
            "status": result.status,
            "seen": result.stats.seen,
            "inserted": result.stats.inserted,
            "unchanged": result.stats.unchanged,
            "rejected": result.stats.rejected,
            "message": result.message,
        }
    else:
        payload = result
    print(json.dumps(payload, ensure_ascii=False))


def _exit_code(result: JobResult) -> int:
    return {"SKIPPED": EXIT_SKIPPED, "FAILED": EXIT_FAILED}.get(result.status, EXIT_OK)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="app.cli", description="Operações de dados do INVEST AI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("seed-demo", help="carrega fixtures DEMO sintéticas (sinalizadas)")
    sub.add_parser("sync-brapi-instruments", help="lista de tickers da BRAPI")

    cad = sub.add_parser("sync-cvm", help="cadastro de emissores e tickers (FCA) da CVM")
    cad.add_argument("--year", type=int, default=None)

    fil = sub.add_parser("sync-filings", help="índice de DFP/ITR da CVM")
    fil.add_argument("--year", type=int, required=True)
    fil.add_argument("--category", choices=["DFP", "ITR"], required=True)

    back = sub.add_parser("backfill", help="histórico EOD via BRAPI (exige BRAPI_TOKEN)")
    back.add_argument(
        "--tickers", help="lista separada por vírgula; padrão: instrumentos rastreados"
    )
    back.add_argument("--from", dest="start", type=date.fromisoformat)
    back.add_argument("--to", dest="end", type=date.fromisoformat)

    quotes = sub.add_parser("quotes", help="cotações via BRAPI (exige BRAPI_TOKEN)")
    quotes.add_argument("--tickers", required=True)

    imp = sub.add_parser("import-cotahist", help="importa arquivo COTAHIST fornecido (.TXT/.ZIP)")
    imp.add_argument("file", type=Path)

    track = sub.add_parser("track", help="marca tickers como rastreados pelo agendador")
    track.add_argument("tickers")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level, settings.secret_values())
    today = utc_now().astimezone(SAO_PAULO).date()

    with get_session_factory()() as session:
        if args.command == "seed-demo":
            stats = seed_demo(build_service(session, settings))
            _print(
                {
                    "status": "SUCCEEDED",
                    "mode": "DEMO",
                    "inserted": stats.inserted,
                    "unchanged": stats.unchanged,
                    "message": "dados SINTÉTICOS, não são cotações reais",
                }
            )
            return EXIT_OK
        if args.command == "track":
            tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
            rows = session.scalars(select(Instrument).where(Instrument.ticker.in_(tickers))).all()
            for row in rows:
                row.is_tracked = True
            session.commit()
            _print(
                {
                    "status": "SUCCEEDED",
                    "tracked": sorted(r.ticker for r in rows),
                    "unknown": sorted(set(tickers) - {r.ticker for r in rows}),
                }
            )
            return EXIT_OK

        jobs, client = build_jobs(session, settings)
        try:
            return _run_job(args, jobs, session, today)
        except ProviderError as exc:
            _print({"status": "FAILED", "error": f"{type(exc).__name__}: {exc}"})
            return EXIT_FAILED
        finally:
            client.close()


def _run_job(args: argparse.Namespace, jobs: IngestionJobs, session: Session, today: date) -> int:
    cmd = args.command
    if cmd == "sync-brapi-instruments":
        result = jobs.sync_brapi_instruments()
    elif cmd == "sync-cvm":
        year = args.year or today.year
        first = jobs.sync_cvm_issuers()
        _print(first)
        result = jobs.sync_cvm_listings(year)
    elif cmd == "sync-filings":
        result = jobs.sync_cvm_filings(args.year, args.category)
    elif cmd == "backfill":
        tickers = (
            [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
            if args.tickers
            else list(
                session.scalars(
                    select(Instrument.ticker).where(
                        Instrument.is_tracked.is_(True), Instrument.is_demo.is_(False)
                    )
                )
            )
        )
        if not tickers:
            _print({"status": "SKIPPED", "message": "nenhum ticker informado/rastreado"})
            return EXIT_SKIPPED
        end = args.end or today
        start = args.start or (end - timedelta(days=365 * 2))
        result = jobs.ingest_brapi_bars(tickers, start, end)
    elif cmd == "quotes":
        result = jobs.ingest_brapi_quotes([t.strip().upper() for t in args.tickers.split(",")])
    elif cmd == "import-cotahist":
        result = jobs.import_cotahist(args.file)
    else:  # pragma: no cover - argparse já restringe
        raise SystemExit(2)
    _print(result)
    return _exit_code(result)


if __name__ == "__main__":
    sys.exit(main())
