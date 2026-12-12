"""Fixtures DEMO — dados 100% SINTÉTICOS, gerados de forma determinística.

Nada aqui representa cotação real. Tudo que é gravado carrega `is_demo=true` e provider `DEMO`,
e a API/UI exibem o selo DEMO. Passam pelo mesmo pipeline (raw hash, qualidade, point-in-time).
"""

from __future__ import annotations

import json
import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from app.core.time import SAO_PAULO
from app.ingestion.service import BatchStats, IngestionService
from app.providers.base import RawResponse, sha256_hex
from app.providers.brapi import bar_event_time
from app.providers.candidates import PRICE_BASIS_RAW, BarCandidate, QuoteCandidate

PROVIDER = "DEMO"
SESSIONS = 260
DEMO_INSTRUMENTS = (
    ("DEMO3", "DEMO — Empresa Sintética ON", 2026_01, Decimal("25.00")),
    ("DEMO4", "DEMO — Empresa Sintética PN", 2026_02, Decimal("12.50")),
)


def last_weekday(anchor: date) -> date:
    d = anchor
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def generate_bars(ticker: str, seed: int, start_price: Decimal, end: date) -> list[BarCandidate]:
    """Passeio aleatório sintético (seg-sex, sem feriados) com OHLC coerente."""
    rng = random.Random(seed)  # noqa: S311 - dados sintéticos
    days: list[date] = []
    d = last_weekday(end)
    while len(days) < SESSIONS:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    days.reverse()

    cent = Decimal("0.01")
    price = start_price
    bars: list[BarCandidate] = []
    for day in days:
        gap = Decimal(str(round(rng.uniform(-0.01, 0.01), 4)))
        move = Decimal(str(round(rng.uniform(-0.02, 0.02), 4)))
        open_ = (price * (1 + gap)).quantize(cent)
        close = (open_ * (1 + move)).quantize(cent)
        high = (max(open_, close) * (1 + Decimal(str(round(rng.uniform(0, 0.01), 4))))).quantize(
            cent
        )
        low = (min(open_, close) * (1 - Decimal(str(round(rng.uniform(0, 0.01), 4))))).quantize(
            cent
        )
        volume = Decimal(rng.randint(200_000, 5_000_000))
        bars.append(
            BarCandidate(
                ticker=ticker,
                bar_date=day,
                event_time=bar_event_time(day),
                open=open_,
                high=high,
                low=low,
                close=close,
                adjusted_close=None,
                volume=volume,
                price_basis=PRICE_BASIS_RAW,
                provider=PROVIDER,
            )
        )
        price = close
    return bars


def _raw_for(ticker: str, seed: int, bars: list[BarCandidate], now: datetime) -> RawResponse:
    body = json.dumps(
        {
            "DEMO": True,
            "aviso": "dados sintéticos gerados deterministicamente; não são cotações reais",
            "ticker": ticker,
            "seed": seed,
            "first": bars[0].bar_date.isoformat(),
            "last": bars[-1].bar_date.isoformat(),
        },
        sort_keys=True,
    ).encode()
    return RawResponse(
        provider=PROVIDER,
        kind="synthetic_bars",
        url=f"fixture://demo/{ticker}",
        body=body,
        sha256=sha256_hex(body),
        fetched_at=now,
        status_code=200,
        content_type="application/json",
        request_meta={"demo": True},
    )


def seed_demo(service: IngestionService, *, anchor: date | None = None) -> BatchStats:
    """Carrega instrumentos e candles DEMO. Idempotente para a mesma âncora de data."""
    now = service.clock()
    end = anchor or now.astimezone(SAO_PAULO).date()
    if anchor is None and now < bar_event_time(last_weekday(end)):
        end = last_weekday(end) - timedelta(days=1)  # sessão de hoje ainda não fechou
    total = BatchStats()
    for ticker, name, seed, start_price in DEMO_INSTRUMENTS:
        bars = generate_bars(ticker, seed, start_price, end)
        raw_id = service.register_raw(_raw_for(ticker, seed, bars, now))
        instrument = service.resolve_instrument(
            ticker=ticker,
            asset_type="STOCK",
            name=name,
            source=PROVIDER,
            seen_on=bars[0].bar_date,
            is_demo=True,
            sector="DEMO (sintético)",
        )
        instrument.is_tracked = True
        total.add(
            service.ingest_bars(
                instrument, bars, raw_id=raw_id, run=None, provider=PROVIDER, is_demo=True
            )
        )
        last = bars[-1]
        previous = bars[-2]
        change = ((last.close or 0) / (previous.close or 1) - 1) * 100
        quote = QuoteCandidate(
            ticker=ticker,
            provider=PROVIDER,
            price=last.close,
            day_open=last.open,
            day_high=last.high,
            day_low=last.low,
            previous_close=previous.close,
            change_pct=Decimal(change).quantize(Decimal("0.0001")),
            volume=last.volume,
            currency="BRL",
            market_time=last.event_time.astimezone(UTC),
        )
        total.add(service.ingest_quote(instrument, quote, raw_id=raw_id, run=None, is_demo=True))
    service.session.commit()
    return total
