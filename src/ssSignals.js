function utcTime(date) {
  const value = Date.parse(`${date}T00:00:00Z`);
  return Number.isFinite(value) ? value : null;
}

/** Fractional bar index for the observed date; never substitutes execution date. */
export function observedDateIndex(bars, observedDate) {
  const target = utcTime(observedDate);
  if (!bars.length || target == null) return null;
  const first = utcTime(bars[0].date);
  const last = utcTime(bars[bars.length - 1].date);
  if (target < first || target > last) return null;
  for (let index = 0; index < bars.length; index++) {
    const current = utcTime(bars[index].date);
    if (current === target) return index;
    if (current > target && index > 0) {
      const previous = utcTime(bars[index - 1].date);
      return index - 1 + (target - previous) / (current - previous);
    }
  }
  return null;
}

export function positionSsEvents(events, bars, viewport) {
  return events.flatMap(event => {
    const absoluteIndex = observedDateIndex(bars, event.observed_date);
    if (absoluteIndex == null || absoluteIndex < viewport.start || absoluteIndex >= viewport.end) return [];
    return [{ event, visibleIndex: absoluteIndex - viewport.start }];
  });
}

export function formatPercent(value) {
  return value == null ? "—" : `${Number(value).toFixed(2)}%`;
}
