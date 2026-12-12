import { ChangeDetectionStrategy, Component, DestroyRef, OnInit, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatIconModule } from '@angular/material/icon';
import { MatInputModule } from '@angular/material/input';
import { MatTableModule } from '@angular/material/table';
import { RouterLink } from '@angular/router';
import { Subject, debounceTime, distinctUntilChanged, switchMap } from 'rxjs';
import { Instrument, MarketService, Page } from '../../core/market.service';

@Component({
  selector: 'app-instruments',
  imports: [FormsModule, MatFormFieldModule, MatInputModule, MatTableModule, MatIconModule, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './instruments.html',
  styleUrl: './instruments.scss',
})
export class Instruments implements OnInit {
  private readonly market = inject(MarketService);
  private readonly destroyRef = inject(DestroyRef);
  private readonly search$ = new Subject<string>();

  protected readonly page = signal<Page<Instrument> | null>(null);
  protected readonly error = signal<string | null>(null);
  protected readonly columns = ['ticker', 'name', 'type', 'sector', 'source', 'last', 'chart'];
  protected term = '';

  ngOnInit(): void {
    this.search$
      .pipe(
        debounceTime(250),
        distinctUntilChanged(),
        switchMap((term) => this.market.instruments(term)),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (page) => this.page.set(page),
        error: () => this.error.set('API indisponível'),
      });
    this.search$.next('');
  }

  protected onSearch(term: string): void {
    this.search$.next(term);
  }
}
