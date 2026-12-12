import { HttpClient } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';

export interface SystemStatus {
  app_version: string;
  trading_mode: 'PAPER' | 'DEMO';
  live_trading_enabled: false;
  data_source_mode: 'PROVIDER' | 'DEMO';
  market_data_mode: string;
  market_timezone: string;
  server_time_utc: string;
  banner: { level: 'PAPER' | 'DEMO'; text: string };
  safeguards: Record<string, boolean>;
}

@Injectable({ providedIn: 'root' })
export class SystemStatusService {
  private readonly http = inject(HttpClient);

  readonly status = signal<SystemStatus | null>(null);
  readonly error = signal<string | null>(null);

  refresh(): void {
    this.http.get<SystemStatus>('/api/v1/system/status').subscribe({
      next: (status) => {
        this.status.set(status);
        this.error.set(null);
      },
      error: () => {
        this.status.set(null);
        this.error.set('API indisponível');
      },
    });
  }
}
