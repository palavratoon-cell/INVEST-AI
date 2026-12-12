export interface NavItem {
  path: string;
  label: string;
  icon: string;
  /** Fase do roadmap em que a tela passa a ter dados reais. */
  phase: number;
  /** Tela já tem backend real; as demais mostram "INDISPONÍVEL". */
  ready?: boolean;
}

// Menu da spec, seção 14. Telas sem backend são marcadas como indisponíveis, nunca simuladas.
export const NAV_ITEMS: readonly NavItem[] = [
  { path: 'visao-geral', label: 'Visão geral', icon: 'dashboard', phase: 0, ready: true },
  { path: 'radar', label: 'Radar B3', icon: 'radar', phase: 2 },
  { path: 'empresas', label: 'Empresas', icon: 'business', phase: 1, ready: true },
  { path: 'graficos', label: 'Gráficos', icon: 'candlestick_chart', phase: 1, ready: true },
  { path: 'gaps', label: 'GAPs', icon: 'swap_vert', phase: 2 },
  { path: 'eventos', label: 'Eventos', icon: 'event', phase: 3 },
  { path: 'alertas', label: 'Alertas', icon: 'notifications', phase: 4 },
  { path: 'carteira', label: 'Carteira', icon: 'account_balance_wallet', phase: 5 },
  { path: 'paper-trading', label: 'Paper Trading', icon: 'receipt_long', phase: 5 },
  { path: 'backtests', label: 'Backtests', icon: 'history', phase: 5 },
  { path: 'chat-ia', label: 'Chat IA', icon: 'smart_toy', phase: 3 },
  { path: 'saude-dados', label: 'Saúde dos dados', icon: 'monitor_heart', phase: 1, ready: true },
  { path: 'auditoria', label: 'Auditoria', icon: 'fact_check', phase: 7 },
  { path: 'configuracoes', label: 'Configurações', icon: 'settings', phase: 7 },
];
