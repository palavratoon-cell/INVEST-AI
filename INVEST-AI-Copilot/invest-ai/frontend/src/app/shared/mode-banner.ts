import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { MatIconModule } from '@angular/material/icon';
import { SystemStatusService } from '../core/system-status.service';

@Component({
  selector: 'app-mode-banner',
  imports: [MatIconModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="banner" [class.demo]="level() === 'DEMO'" [class.unknown]="level() === 'UNKNOWN'" role="status">
      <mat-icon aria-hidden="true">{{ level() === 'PAPER' ? 'science' : 'warning' }}</mat-icon>
      <strong>{{ label() }}</strong>
      <span>{{ text() }}</span>
    </div>
  `,
  styles: `
    .banner {
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 6px 16px;
      font-size: 0.875rem;
      background: #e8f0fe;
      color: #0b3d91;
      border-bottom: 2px solid #0b3d91;
    }
    .banner.demo {
      background: #fff4d6;
      color: #6b4a00;
      border-color: #b27b00;
    }
    .banner.unknown {
      background: #eceff1;
      color: #37474f;
      border-color: #607d8b;
    }
  `,
})
export class ModeBanner {
  private readonly svc = inject(SystemStatusService);

  protected readonly level = computed(() => this.svc.status()?.banner.level ?? 'UNKNOWN');
  protected readonly label = computed(() => (this.level() === 'UNKNOWN' ? 'ESTADO DESCONHECIDO' : this.level()));
  protected readonly text = computed(
    () =>
      this.svc.status()?.banner.text ??
      'Não foi possível consultar o backend. Nenhum dado exibido deve ser tratado como confiável.',
  );
}
