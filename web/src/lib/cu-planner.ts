/** Studio stores CU per minute. The planner accepts CU per hour. */
export function hourlyRate(perMinute?: number | null): string {
  if (perMinute == null || !Number.isFinite(perMinute * 60) || perMinute <= 0) return '';
  return String(Number((perMinute * 60).toPrecision(12)));
}

export function planCu(rate: number, minutes: number, balance: number | null) {
  if (!Number.isFinite(rate) || rate <= 0 || !Number.isSafeInteger(minutes) || minutes <= 0) return null;
  const cost = rate * minutes / 60;
  if (!Number.isFinite(cost) || cost <= 0) return null;
  if (balance == null) return { cost, remaining: null, availableMinutes: null };
  if (!Number.isFinite(balance) || balance < 0) return null;

  // Remove floating point noise at exact minute and zero-balance boundaries.
  const rawMinutes = balance * 60 / rate;
  const nearest = Math.round(rawMinutes);
  const availableMinutes = Math.abs(rawMinutes - nearest) <= Number.EPSILON * rawMinutes * 2
    ? nearest : Math.floor(rawMinutes);
  if (!Number.isSafeInteger(availableMinutes)) return null;
  const difference = balance - cost;
  const remaining = Math.abs(difference) <= Number.EPSILON * Math.max(cost, balance) * 2 ? 0 : difference;
  return { cost, remaining, availableMinutes };
}
