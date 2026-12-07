import { describe, expect, it } from 'vitest';
import { formatSince } from './format';

describe('formatSince', () => {
  const now = Date.parse('2026-12-04T14:00:00Z');
  it("« à l'instant » seul, jamais « depuis à l'instant »", () => {
    expect(formatSince('2026-12-04T13:59:30Z', now)).toBe('à l’instant');
  });
  it('« depuis » suivi de la durée', () => {
    expect(formatSince('2026-12-04T13:57:00Z', now).replace(/\s/g, ' ')).toBe('depuis 3 minutes');
  });
});
