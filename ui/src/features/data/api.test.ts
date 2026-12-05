import { describe, expect, it } from 'vitest';
import { TASKS, taskState } from './api';

const def = (task: string) => TASKS.find((t) => t.task === task)!;
const now = Date.parse('2026-12-05T14:00:00Z');

describe('taskState', () => {
  it('export quotidien : prochaine à 2 h UTC le lendemain, en retard après 26 h', () => {
    const orders = def('orders_export');
    expect(taskState(orders, Date.parse('2026-12-05T02:00:00Z'), now)).toEqual({ status: 'ok', next: Date.parse('2026-12-06T02:00:00Z') });
    expect(taskState(orders, Date.parse('2026-12-04T10:00:00Z'), now).status).toBe('late');
  });
  it('tâche périodique : prochaine = dernière + rythme ; jamais passée depuis le démarrage', () => {
    const pipe = def('lake_pipeline');
    expect(taskState(pipe, now - 4 * 60_000, now)).toEqual({ status: 'ok', next: now + 6 * 60_000 });
    expect(taskState(pipe, now - 40 * 60_000, now).status).toBe('late');
    expect(taskState(pipe, undefined, now)).toEqual({ status: 'never', next: null });
  });
});
