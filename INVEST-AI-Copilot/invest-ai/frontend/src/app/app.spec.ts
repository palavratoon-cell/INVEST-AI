import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { App } from './app';
import { routes } from './app.routes';
import { NAV_ITEMS } from './core/nav';

describe('App', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [provideRouter(routes), provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
  });

  it('renders the PAPER/DEMO banner from the backend status', async () => {
    const fixture = TestBed.createComponent(App);
    const http = TestBed.inject(HttpTestingController);
    await fixture.whenStable();
    for (const req of http.match('/api/v1/system/status')) {
      req.flush({
        app_version: '0.2.0',
        trading_mode: 'PAPER',
        live_trading_enabled: false,
        data_source_mode: 'DEMO',
        market_data_mode: 'EOD',
        market_timezone: 'America/Sao_Paulo',
        server_time_utc: '2026-12-11T20:00:00Z',
        banner: { level: 'DEMO', text: 'MODO PAPER — simulação. Dados DEMO: fixtures sintéticas.' },
        safeguards: { llm_can_place_orders: false },
      });
    }
    await fixture.whenStable();
    const banner = (fixture.nativeElement as HTMLElement).querySelector('.banner');
    expect(banner?.textContent).toContain('DEMO');
    expect(banner?.classList.contains('demo')).toBe(true);
  });

  it('flags unknown state when the backend is unreachable', async () => {
    const fixture = TestBed.createComponent(App);
    const http = TestBed.inject(HttpTestingController);
    await fixture.whenStable();
    for (const req of http.match('/api/v1/system/status')) {
      req.flush('erro', { status: 502, statusText: 'Bad Gateway' });
    }
    await fixture.whenStable();
    const banner = (fixture.nativeElement as HTMLElement).querySelector('.banner');
    expect(banner?.textContent).toContain('ESTADO DESCONHECIDO');
  });

  it('exposes every menu entry from the spec', () => {
    const labels = NAV_ITEMS.map((i) => i.label);
    expect(labels).toEqual(
      expect.arrayContaining(['Visão geral', 'Radar B3', 'Gráficos', 'Saúde dos dados', 'Configurações']),
    );
    expect(NAV_ITEMS).toHaveLength(14);
  });
});
