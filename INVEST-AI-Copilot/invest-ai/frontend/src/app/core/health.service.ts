import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';

export interface CheckResult {
  status: 'ok' | 'fail' | 'degraded' | 'unknown';
  latency_ms: number | null;
  detail: string | null;
  required: boolean;
}

export interface Readiness {
  status: 'ready' | 'not_ready';
  checks: Record<string, CheckResult>;
}

@Injectable({ providedIn: 'root' })
export class HealthService {
  private readonly http = inject(HttpClient);

  readonly readiness = signal<Readiness | null>(null);
  readonly unreachable = signal(false);

  refresh(): void {
    this.http.get<Readiness>('/api/v1/health/ready').subscribe({
      next: (r) => this.apply(r),
      error: (err: HttpErrorResponse) => {
        // 503 traz o corpo de readiness com o detalhe do que falhou.
        if (err.status === 503 && err.error?.checks) {
          this.apply(err.error as Readiness);
        } else {
          this.readiness.set(null);
          this.unreachable.set(true);
        }
      },
    });
  }

  private apply(r: Readiness): void {
    this.readiness.set(r);
    this.unreachable.set(false);
  }
}
