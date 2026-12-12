import { formatSaoPaulo } from './format';

describe('formatSaoPaulo', () => {
  it('shows UTC instants in America/Sao_Paulo', () => {
    // 2026-12-11T20:00:00Z => 17:00 em São Paulo (UTC-3).
    expect(formatSaoPaulo('2026-12-11T20:00:00Z')).toContain('17:00:00');
  });

  it('returns a dash for missing or invalid input', () => {
    expect(formatSaoPaulo(null)).toBe('—');
    expect(formatSaoPaulo('not-a-date')).toBe('—');
  });
});
