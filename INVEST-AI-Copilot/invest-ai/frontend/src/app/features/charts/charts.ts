import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  OnInit,
  computed,
  effect,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatChipsModule } from '@angular/material/chips';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatIconModule } from '@angular/material/icon';
import { MatSelectModule } from '@angular/material/select';
import { ActivatedRoute } from '@angular/router';
import {
  CandlestickSeries,
  ColorType,
  HistogramSeries,
  IChartApi,
  createChart,
  type Time,
} from 'lightweight-charts';
import { BarsResponse, Instrument, MarketService } from '../../core/market.service';
import { formatSaoPaulo } from '../../shared/format';

@Component({
  selector: 'app-charts',
  imports: [MatFormFieldModule, MatSelectModule, MatChipsModule, MatIconModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './charts.html',
  styleUrl: './charts.scss',
})
export class Charts implements OnInit {
  private readonly market = inject(MarketService);
  private readonly route = inject(ActivatedRoute);
  private readonly destroyRef = inject(DestroyRef);
  private readonly host = viewChild<ElementRef<HTMLDivElement>>('chartHost');
  private chart: IChartApi | null = null;

  protected readonly instruments = signal<Instrument[]>([]);
  protected readonly selectedId = signal<string | null>(null);
  protected readonly data = signal<BarsResponse | null>(null);
  protected readonly loading = signal(false);
  protected readonly error = signal<string | null>(null);

  protected readonly suspectCount = computed(
    () => this.data()?.bars.filter((b) => b.quality_status === 'SUSPECT').length ?? 0,
  );
  protected readonly availableAt = computed(() => formatSaoPaulo(this.data()?.last_available_at));
  protected readonly asOf = computed(() => formatSaoPaulo(this.data()?.as_of));
  protected readonly delayText = computed(() => {
    const seconds = this.data()?.delay_seconds;
    if (seconds == null) {
      return '—';
    }
    const hours = Math.floor(seconds / 3600);
    return hours >= 24 ? `${Math.floor(hours / 24)} d ${hours % 24} h` : `${hours} h ${Math.floor((seconds % 3600) / 60)} min`;
  });

  constructor() {
    effect(() => {
      const data = this.data();
      const host = this.host();
      if (host && data) {
        this.render(host.nativeElement, data);
      }
    });
    this.destroyRef.onDestroy(() => this.chart?.remove());
  }

  ngOnInit(): void {
    this.market
      .instruments('', 200)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (page) => {
          // Somente instrumentos com candles entram no seletor.
          const withData = page.items.filter((i) => i.last_bar_date);
          this.instruments.set(withData);
          const requested = this.route.snapshot.queryParamMap.get('instrument');
          const first = withData.find((i) => i.id === requested) ?? withData[0];
          if (first) {
            this.select(first.id);
          }
        },
        error: () => this.error.set('Não foi possível carregar os instrumentos (API indisponível).'),
      });
  }

  protected select(id: string): void {
    this.selectedId.set(id);
    this.loading.set(true);
    this.error.set(null);
    this.market
      .bars(id)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (data) => {
          this.data.set(data);
          this.loading.set(false);
        },
        error: () => {
          this.data.set(null);
          this.loading.set(false);
          this.error.set('Não foi possível carregar os candles.');
        },
      });
  }

  private render(el: HTMLElement, data: BarsResponse): void {
    this.chart?.remove();
    const chart = createChart(el, {
      autoSize: true,
      height: 420,
      layout: { background: { type: ColorType.Solid, color: '#ffffff' }, textColor: '#202124' },
      grid: { vertLines: { color: '#eceff1' }, horzLines: { color: '#eceff1' } },
      localization: { locale: 'pt-BR' },
      rightPriceScale: { borderColor: '#cfd8dc' },
      timeScale: { borderColor: '#cfd8dc' },
    });
    const candles = chart.addSeries(CandlestickSeries, {
      upColor: '#1b7f3b',
      downColor: '#c62828',
      borderVisible: false,
      wickUpColor: '#1b7f3b',
      wickDownColor: '#c62828',
    });
    const volume = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: '' });
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });

    const withOhlc = data.bars.filter((b) => b.open && b.high && b.low && b.close);
    candles.setData(
      withOhlc.map((b) => ({
        time: b.date as Time,
        open: Number(b.open),
        high: Number(b.high),
        low: Number(b.low),
        close: Number(b.close),
      })),
    );
    volume.setData(
      withOhlc
        .filter((b) => b.volume)
        .map((b) => ({
          time: b.date as Time,
          value: Number(b.volume),
          color: Number(b.close) >= Number(b.open) ? '#1b7f3b80' : '#c6282880',
        })),
    );
    chart.timeScale().fitContent();
    this.chart = chart;
  }
}
