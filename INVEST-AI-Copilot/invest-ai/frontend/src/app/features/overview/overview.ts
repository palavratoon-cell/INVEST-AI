import { ChangeDetectionStrategy, Component, OnInit, computed, inject } from '@angular/core';
import { MatCardModule } from '@angular/material/card';
import { MatIconModule } from '@angular/material/icon';
import { HealthService } from '../../core/health.service';
import { SystemStatusService } from '../../core/system-status.service';
import { formatSaoPaulo } from '../../shared/format';

const STATUS_LABEL: Record<string, { text: string; icon: string }> = {
  ok: { text: 'OK', icon: 'check_circle' },
  fail: { text: 'FALHA', icon: 'error' },
  degraded: { text: 'DEGRADADO', icon: 'warning' },
  unknown: { text: 'DESCONHECIDO', icon: 'help' },
};

const CHECK_NAMES: Record<string, string> = {
  database: 'PostgreSQL + pgvector',
  redis: 'Redis',
  ollama: 'Ollama (modelos)',
  worker_heartbeat: 'Worker / scheduler',
};

@Component({
  selector: 'app-overview',
  imports: [MatCardModule, MatIconModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './overview.html',
  styleUrl: './overview.scss',
})
export class Overview implements OnInit {
  private readonly systemSvc = inject(SystemStatusService);
  private readonly healthSvc = inject(HealthService);

  protected readonly status = this.systemSvc.status;
  protected readonly statusError = this.systemSvc.error;
  protected readonly serverTime = computed(() => formatSaoPaulo(this.status()?.server_time_utc));
  protected readonly unreachable = this.healthSvc.unreachable;
  protected readonly checks = computed(() => {
    const readiness = this.healthSvc.readiness();
    if (!readiness) {
      return [];
    }
    return Object.entries(readiness.checks).map(([key, check]) => ({
      name: CHECK_NAMES[key] ?? key,
      required: check.required,
      detail: check.detail,
      latency: check.latency_ms,
      ...(STATUS_LABEL[check.status] ?? STATUS_LABEL['unknown']),
    }));
  });
  protected readonly safeguards = computed(() =>
    Object.entries(this.status()?.safeguards ?? {}).map(([key, value]) => ({ key, enabled: value })),
  );

  ngOnInit(): void {
    this.systemSvc.refresh();
    this.healthSvc.refresh();
  }
}
