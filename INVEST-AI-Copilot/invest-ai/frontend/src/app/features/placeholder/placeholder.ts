import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { MatCardModule } from '@angular/material/card';
import { MatIconModule } from '@angular/material/icon';
import { ActivatedRoute } from '@angular/router';

/** Tela ainda sem backend: declara a indisponibilidade em vez de exibir dados fictícios. */
@Component({
  selector: 'app-placeholder',
  imports: [MatCardModule, MatIconModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h1>{{ title }}</h1>
    <mat-card appearance="outlined">
      <mat-card-content>
        <p>
          <mat-icon aria-hidden="true">block</mat-icon>
          <strong>INDISPONÍVEL nesta versão.</strong>
        </p>
        <p>Esta tela será entregue na Fase {{ phase }} do roadmap. Nenhum dado é simulado aqui.</p>
      </mat-card-content>
    </mat-card>
  `,
})
export class Placeholder {
  private readonly route = inject(ActivatedRoute);
  protected readonly title: string = this.route.snapshot.data['title'] ?? '';
  protected readonly phase: number = this.route.snapshot.data['phase'] ?? 0;
}
