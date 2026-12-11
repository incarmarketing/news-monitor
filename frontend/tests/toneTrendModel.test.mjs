import test from "node:test";
import assert from "node:assert/strict";
import { chartGeometry } from "../src/chartPresentation.js";
import { dailyToneWindow, mediaDefaultDays, toneChartSeries, tonePanelStats } from "../src/toneTrendModel.js";

test("rare negative articles retain integer counts on an independent zero-based scale", () => {
  const rows = [{ negative: 0, neutral: 100 }, { negative: 1, neutral: 150 }];
  const negative = toneChartSeries.find(item => item.key === "negative");
  const neutral = toneChartSeries.find(item => item.key === "neutral");
  const rareScale = chartGeometry(rows, negative.series);
  const commonScale = chartGeometry(rows, neutral.series);
  assert.deepEqual(tonePanelStats(rows, "negative"), { total: 1, days: 1 });
  assert.equal(rareScale.ticks[0], 0);
  assert.equal(rareScale.ticks.at(-1), 1);
  assert.ok(rareScale.ticks.every(Number.isInteger));
  assert.ok(commonScale.ticks.at(-1) >= 150);
  assert.deepEqual(tonePanelStats([{ negative: 0 }, { negative: 0 }], "negative"), { total: 0, days: 0 });
});

test("phone media starts at 7 days and the desktop stays at 30", () => {
  assert.equal(mediaDefaultDays(true), 7);
  assert.equal(mediaDefaultDays(false), 30);
});

test("the 7/30/90-day bar windows cover every day exactly once, latest first", () => {
  for (const length of [1, 7, 30, 90]) {
    const rows = Array.from({ length }, (_, i) => ({ date: String(i), negative: i === 0 ? 3 : 0, neutral: 120 }));
    const pages = Math.ceil(length / 7);
    const windows = Array.from({ length: pages }, (_, i) => dailyToneWindow(rows, "negative", i));
    assert.equal(windows[0].days.at(-1).date, String(length - 1));
    assert.deepEqual(windows.toReversed().flatMap(w => w.days.map(r => r.date)), rows.map(r => r.date));
    assert.ok(windows.every(w => w.pages === pages && w.max === 3));
    assert.equal(windows[0].days.at(-1).count, length === 1 ? 3 : 0);
    assert.equal(dailyToneWindow(rows, "negative", 99).fromEnd, pages - 1);
  }
});

test("missing observations are not invented and all-zero dates never gain a bar", () => {
  assert.deepEqual(dailyToneWindow([], "negative"), { days: [], max: 0, fromEnd: 0, pages: 1 });
  const result = dailyToneWindow([{ date: "12-11", negative: 0, neutral: 200 }], "negative");
  assert.equal(result.days[0].count, 0);
  assert.equal(result.max, 0);
  assert.equal(dailyToneWindow([{ date: "12-11", negative: 1, neutral: 200 }], "total").days[0].count, 201);
});
