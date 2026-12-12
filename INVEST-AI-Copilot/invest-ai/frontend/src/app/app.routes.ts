import { Routes } from '@angular/router';
import { NAV_ITEMS } from './core/nav';
import { Overview } from './features/overview/overview';
import { Placeholder } from './features/placeholder/placeholder';

// Telas com backend real (carregadas sob demanda); as demais caem no Placeholder
// ("INDISPONÍVEL nesta versão").
const IMPLEMENTED: Record<string, Pick<Routes[number], 'loadComponent'>> = {
  empresas: {
    loadComponent: () => import('./features/instruments/instruments').then((m) => m.Instruments),
  },
  graficos: { loadComponent: () => import('./features/charts/charts').then((m) => m.Charts) },
  'saude-dados': {
    loadComponent: () => import('./features/data-health/data-health').then((m) => m.DataHealthPage),
  },
};

export const routes: Routes = [
  { path: '', pathMatch: 'full', redirectTo: 'visao-geral' },
  { path: 'visao-geral', component: Overview, title: 'Visão geral — INVEST AI' },
  ...NAV_ITEMS.filter((item) => item.phase > 0).map((item) => ({
    path: item.path,
    ...(IMPLEMENTED[item.path] ?? { component: Placeholder }),
    title: `${item.label} — INVEST AI`,
    data: { title: item.label, phase: item.phase },
  })),
  { path: '**', redirectTo: 'visao-geral' },
];
