import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { observedDateIndex, positionSsEvents } from "./ssSignals.js";

const bars = [
  { date: "2026-01-02" },
  { date: "2026-01-05" },
  { date: "2026-01-06" },
];

test("SS markers use observed date and interpolate non-session observations", () => {
  assert.equal(observedDateIndex(bars, "2026-01-02"), 0);
  assert.equal(observedDateIndex(bars, "2026-01-03"), 1 / 3);
  const [positioned] = positionSsEvents([
    { observed_date: "2026-01-03", execution_date: "2026-01-05" },
  ], bars, { start: 0, end: 3 });
  assert.equal(positioned.visibleIndex, 1 / 3);
});

test("SS marker placement never falls back to execution or signal dates", () => {
  assert.deepEqual(positionSsEvents([
    { observed_date: "2025-12-01", execution_date: "2026-01-02", signal_date: "2026-01-02" },
  ], bars, { start: 0, end: 3 }), []);
});

test("chart retains strategy markers and exposes clickable SS metadata", () => {
  const source = readFileSync(new URL("./App.jsx", import.meta.url), "utf8");
  assert.match(source, /showLayers\.strategy && visibleSignals\.map/);
  assert.match(source, /setSelected\(s\)/);
  assert.match(source, /data-signal-layer="ss"/);
  assert.match(source, /setSelectedSs\(ssEvent\)/);
  for (const field of ["observed_date", "signal_date", "signal_price", "stop_level", "stop_direction", "current_price", "previous_side", "side"]) {
    assert.match(source, new RegExp(`selectedSs\\.${field}`));
  }
});
