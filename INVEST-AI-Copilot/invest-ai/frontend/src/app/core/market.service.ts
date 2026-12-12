import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

// Valores monetários chegam como string (spec 16); só são convertidos para número ao desenhar.
export type QualityStatus = 'VALID' | 'SUSPECT' | 'INVALID';
export type FreshnessStatus = 'FRESH' | 'STALE' | 'EMPTY';

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface Instrument {
  id: string;
  ticker: string;
  name: string;
  asset_type: string;
  sector: string | null;
  isin: string | null;
  currency: string;
  is_active: boolean;
  is_tracked: boolean;
  is_demo: boolean;
  source: string;
  issuer: { cnpj: string | null; cvm_code: string | null; legal_name: string } | null;
  last_bar_date: string | null;
}

export interface Bar {
  date: string;
  open: string | null;
  high: string | null;
  low: string | null;
  close: string | null;
  adjusted_close: string | null;
  volume: string | null;
  price_basis: string;
  provider: string;
  revision: number;
  quality_status: QualityStatus;
  quality_flags: string[];
  available_at: string;
  availability_basis: string;
}

export interface Freshness {
  status: FreshnessStatus;
  age_days: number | null;
  max_age_days: number;
}

export interface BarsResponse {
  instrument_id: string;
  ticker: string;
  interval: string;
  as_of: string;
  is_demo: boolean;
  data_source_mode: 'PROVIDER' | 'DEMO';
  providers: string[];
  last_bar_date: string | null;
  last_available_at: string | null;
  delay_seconds: number | null;
  freshness: Freshness;
  excluded_invalid: number;
  price_basis_note: string | null;
  license_scope: string;
  bars: Bar[];
}

export interface ProviderHealth {
  provider: string;
  configured: boolean;
  last_run: {
    job: string;
    status: string;
    started_at: string;
    finished_at: string | null;
    records_seen: number;
    records_inserted: number;
    records_rejected: number;
    error: string | null;
  } | null;
  last_success_at: string | null;
  failed_runs_24h: number;
}

export interface DataHealth {
  as_of: string;
  data_source_mode: 'PROVIDER' | 'DEMO';
  providers: ProviderHealth[];
  coverage: { instruments_total: number; instruments_tracked: number; with_bars: number; stale: number };
  issues_last_7d: Record<string, number>;
  recent_issues: {
    provider: string;
    rule_code: string;
    severity: string;
    ticker: string | null;
    bar_date: string | null;
    message: string;
    detected_at: string;
  }[];
  dead_letters: number;
}

@Injectable({ providedIn: 'root' })
export class MarketService {
  private readonly http = inject(HttpClient);

  instruments(search: string, limit = 100): Observable<Page<Instrument>> {
    let params = new HttpParams().set('limit', limit);
    if (search.trim()) {
      params = params.set('search', search.trim());
    }
    return this.http.get<Page<Instrument>>('/api/v1/instruments', { params });
  }

  bars(instrumentId: string, limit = 500): Observable<BarsResponse> {
    const params = new HttpParams().set('limit', limit);
    return this.http.get<BarsResponse>(`/api/v1/market/${instrumentId}/bars`, { params });
  }

  dataHealth(): Observable<DataHealth> {
    return this.http.get<DataHealth>('/api/v1/data-health');
  }
}
