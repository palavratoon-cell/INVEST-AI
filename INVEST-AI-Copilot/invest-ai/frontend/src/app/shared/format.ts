const SAO_PAULO = 'America/Sao_Paulo';

/** Exibe instantes UTC (ISO 8601 do backend) no fuso da interface. */
export function formatSaoPaulo(iso: string | null | undefined): string {
  if (!iso) {
    return '—';
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return '—';
  }
  return new Intl.DateTimeFormat('pt-BR', {
    timeZone: SAO_PAULO,
    dateStyle: 'short',
    timeStyle: 'medium',
  }).format(date);
}
