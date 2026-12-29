import test from 'node:test';
import assert from 'node:assert/strict';
import { hourlyRate, planCu } from '../src/lib/cu-planner.ts';

test('convert the configured per-minute rate only when known and positive', () => {
  assert.equal(hourlyRate(0.025), '1.5');
  assert.equal(hourlyRate(0.07), '4.2');
  for (const value of [undefined, null, NaN, Infinity, -1, 0]) assert.equal(hourlyRate(value), '');
});

test('a quote needs no Google balance and never substitutes zero for a missing balance', () => {
  assert.deepEqual(planCu(2.5, 90, null), { cost: 3.75, remaining: null, availableMinutes: null });
  assert.deepEqual(planCu(2.5, 90, 0), { cost: 3.75, remaining: -3.75, availableMinutes: 0 });
});

test('use the starting balance for available time and show a deficit for an overrun', () => {
  assert.deepEqual(planCu(2.5, 90, 5), { cost: 3.75, remaining: 1.25, availableMinutes: 120 });
  assert.deepEqual(planCu(2.5, 90, 2), { cost: 3.75, remaining: -1.75, availableMinutes: 48 });
});

test('recognize exact decimal boundaries and floor partial minutes', () => {
  assert.equal(planCu(0.1, 180, 0.3).remaining, 0);
  assert.equal(planCu(0.1, 180, 0.3).availableMinutes, 180);
  assert.equal(planCu(2, 30, 0.999999999999).availableMinutes, 29);
  assert.equal(planCu(2, 30, 0.01).availableMinutes, 0);
});

test('reject invalid rates, durations, balances and out-of-range results', () => {
  for (const value of [0, -1, Infinity, NaN]) {
    assert.equal(planCu(value, 60, 10), null);
    assert.equal(planCu(3, value, 10), null);
  }
  for (const value of [-1, Infinity, NaN]) assert.equal(planCu(3, 60, value), null);
  assert.equal(planCu(3, 1.5, 10), null);
  assert.equal(planCu(1e-30, 60, 10), null);
  assert.equal(planCu(Number.MAX_VALUE, 60, 1), null);
});
