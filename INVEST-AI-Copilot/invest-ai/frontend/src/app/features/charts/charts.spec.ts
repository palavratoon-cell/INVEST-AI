import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { Charts } from './charts';

const setData = vi.fn();
const remove = vi.fn();

vi.mock('lightweight-charts', () => ({
  ColorType: { Solid: 'solid' },
  CandlestickSeries: 'candles',
  HistogramSeries: 'histogram',
  createChart: () => ({
    addSeries: (kind: string) => ({
      setData: (data: unknown) => setData(kind, data),
      priceScale: () => ({ applyOptions: () => undefined }),
    }),
    timeScale: () => ({ fitContent: () => undefined }),
    remove,
  }),
}));

const INSTRUMENT = {
  id: 'id-1',
  ticker: 'DEMO3',
  name: 'DEMO — Empresa Sintética ON',
  asset_type: 'STOCK',
  sector: null,
  isin: null,
  currency: 'BRL',
  is_active: true,
  is_tracked: true,
  is_demo: true,
  source: 'DEMO',
  issuer: null,
  last_bar_date: '2026-12-11',
};

function bars(overrides: Record<string, unknown> = {}) {
  return {
    instrument_id: 'id-1',
    ticker: 'DEMO3',
    interval: '1d',
    as_of: '2026-12-12T00:00:00Z',
    is_demo: true,
    data_source_mode: 'DEMO',
    providers: ['DEMO'],
    last_bar_date: '2026-12-11',
    last_available_at: '2026-12-11T22:00:00Z',
    delay_seconds: 10800,
    freshness: { status: 'FRESH', age_days: 0, max_age_days: 4 },
    excluded_invalid: 1,
    price_basis_note: null,
    license_scope: 'Dados sintéticos DEMO',
    bars: [
      { date: '2026-12-10', open: '10.00000000', high: '11.00000000', low: '9.50000000', close: '10.50000000', adjusted_close: null, volume: '1000.0000', price_basis: 'RAW', provider: 'DEMO', revision: 1, quality_status: 'VALID', quality_flags: [], available_at: '2026-12-11T09:00:00Z', availability_basis: 'ESTIMATED_LAG' },
      { date: '2026-12-11', open: '10.50000000', high: '11.20000000', low: '10.40000000', close: '10.80000000', adjusted_close: null, volume: '2000.0000', price_basis: 'RAW', provider: 'DEMO', revision: 1, quality_status: 'SUSPECT', quality_flags: ['SCALE_JUMP'], available_at: '2026-12-12T09:00:00Z', availability_basis: 'OBSERVED' },
    ],
    ...overrides,
  };
}

async function setup(payload: object | null) {
  TestBed.configureTestingModule({
    imports: [Charts],
    providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
  });
  const fixture = TestBed.createComponent(Charts);
  const http = TestBed.inject(HttpTestingController);
  fixture.detectChanges();
  http.expectOne((r) => r.url === '/api/v1/instruments').flush({
    items: payload ? [INSTRUMENT] : [],
    total: payload ? 1 : 0,
    limit: 200,
    offset: 0,
  });
  if (payload) {
    http.expectOne((r) => r.url === '/api/v1/market/id-1/bars').flush(payload);
  }
  await fixture.whenStable();
  fixture.detectChanges();
  await fixture.whenStable();
  return fixture.nativeElement as HTMLElement;
}

describe('Charts', () => {
  beforeEach(() => {
    setData.mockClear();
    remove.mockClear();
  });

  it('shows DEMO badge, provenance and converts string prices to numbers for rendering', async () => {
    const el = await setup(bars());
    expect(el.textContent).toContain('DEMO');
    expect(el.textContent).toContain('dados sintéticos');
    expect(el.textContent).toContain('1 candles suspeitos sinalizados; 1 inválidos excluídos');
    expect(el.textContent).toContain('fim de dia, não é tempo real');
    const candleCall = setData.mock.calls.find(([kind]) => kind === 'candles');
    expect(candleCall?.[1][0]).toEqual({ time: '2026-12-10', open: 10, high: 11, low: 9.5, close: 10.5 });
    expect(el.querySelector('.chart[role="img"]')).not.toBeNull();
  });

  it('warns explicitly when data is stale', async () => {
    const el = await setup(
      bars({ is_demo: false, freshness: { status: 'STALE', age_days: 38, max_age_days: 4 } }),
    );
    expect(el.textContent).toContain('DADOS OBSOLETOS');
    expect(el.textContent).toContain('Nenhum sinal deve depender destes dados');
    expect(el.textContent).toContain('OBSOLETO');
  });

  it('shows price-basis note when the provider does not state raw vs adjusted', async () => {
    const el = await setup(bars({ price_basis_note: 'Provedor não informa se OHLC é bruto ou ajustado' }));
    expect(el.textContent).toContain('bruto ou ajustado');
  });

  it('guides the user when there is no instrument with candles', async () => {
    const el = await setup(null);
    expect(el.textContent).toContain('make seed-demo');
    expect(el.querySelector('.chart')).toBeNull();
  });
});
