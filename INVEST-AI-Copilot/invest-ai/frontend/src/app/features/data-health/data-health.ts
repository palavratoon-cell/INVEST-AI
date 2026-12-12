import { ChangeDetectionStrategy, Component, DestroyRef, OnInit, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatCardModule } from '@angular/material/card';
import { MatIconModule } from '@angular/material/icon';
import { DataHealth, MarketService } from '../../core/market.service';
import { formatSaoPaulo } from '../../shared/format';

@Component({
  selector: 'app-data-health',
  imports: [MatCardModule, MatIconModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './data-health.html',
  styleUrl: './data-health.scss',
})
export class DataHealthPage implements OnInit {
  private readonly market = inject(MarketService);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly health = signal<DataHealth | null>(null);
  protected readonly error = signal<string | null>(null);
  protected readonly fmt = formatSaoPaulo;

  ngOnInit(): void {
    this.market
      .dataHealth()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (h) => this.health.set(h),
        error: () => this.error.set('API indisponível'),
      });
  }

  protected statusIcon(status: string | undefined): string {
    switch (status) {
      case 'SUCCEEDED':
        return 'check_circle';
      case 'PARTIAL':
        return 'warning';
      case 'SKIPPED':
        return 'block';
      case 'FAILED':
        return 'error';
      default:
        return 'help';
    }
  }
}
