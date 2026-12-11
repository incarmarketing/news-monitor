import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || "playwright");
const base = process.env.DESIGN_QA_URL || "http://127.0.0.1:4186/";
const out = path.resolve(process.env.DESIGN_QA_OUT || ".qa/live-clock");
const today = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(new Date());
const snapshot = `${today}T08:00:00+09:00`;
const article = { article_hash: "clock-qa", title: "인카금융서비스, 보험설계사 교육센터 개소", source: "보험저널", category: "own", tone: "positive", own_mentioned: true, pub_date: snapshot, link: "https://example.com/clock" };
const result = { rounds: [], errors: [], writes: [] };
await fs.mkdir(out, { recursive: true });
const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL } : {}) });
try {
  for (const [width, height, reducedMotion] of [[1440, 900, "no-preference"], [390, 844, "no-preference"], [1440, 900, "reduce"], [390, 844, "reduce"]]) {
    const context = await browser.newContext({ viewport: { width, height }, reducedMotion });
    let reads = 0;
    await context.addInitScript(() => {
      let visible = true;
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visible ? "visible" : "hidden" });
      window.__clockVisibility = value => { visible = value; document.dispatchEvent(new Event("visibilitychange")); };
    });
    await context.route(/\/supabase\.json(?:\?.*)?$/, route => route.fulfill({ json: { url: "https://qa-clock.invalid", anon_key: "fixture-not-a-key" } }));
    await context.route("https://qa-clock.invalid/**", route => {
      const headers = { "access-control-allow-origin": "*", "access-control-allow-headers": "*" };
      if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers });
      const { action, payload = {} } = route.request().postDataJSON() || {};
      reads++;
      if (action === "snapshot") return route.fulfill({ headers, json: { ok: true, snapshot_at: snapshot, data: { articles_generated_at: snapshot, articles: [article], report_runs: [], notifications: [], watch_runs: [], job_runs: [] } } });
      if (action === "changes") return route.fulfill({ headers, json: { ok: true, revisions: {}, data: {}, warnings: [] } });
      if (action === "article_range") return route.fulfill({ headers, json: { ok: true, articles: [article], next_offset: null } });
      if (action === "workflow_health") return route.fulfill({ headers, json: { ok: true, workflow: { id: payload.workflow, status: "live", latest: null } } });
      if (action === "rest" && payload.method === "GET" || route.request().method() === "GET") return route.fulfill({ headers, json: [] });
      result.writes.push(action); return route.abort();
    });
    const page = await context.newPage();
    page.on("pageerror", error => result.errors.push(error.message));
    await page.clock.setFixedTime(new Date(`${today}T10:00:00+09:00`));
    await page.goto(base, { waitUntil: "domcontentloaded" });
    await page.locator('.desk-priority[aria-busy="false"]').waitFor({ timeout: 90000 });
    await page.waitForLoadState("networkidle");
    const clock = page.locator(".newsroom-digital-clock");
    if (width <= 760) {
      assert.equal(await clock.count(), 0);
      await page.evaluate(() => { window.__clockVisibility(false); window.__clockVisibility(true); });
      assert.equal(await clock.count(), 0, "returning to the mobile page mounted the desktop clock");
      assert.ok(await page.locator(".newsroom-connection-status").isVisible());
      assert.ok(await page.getByRole("button", { name: "새 기사 수집", exact: true }).isVisible());
      await page.setViewportSize({ width: 761, height });
      await clock.waitFor();
      assert.equal(await clock.locator(".newsroom-clock-digits").innerText(), "10:00");
      await page.setViewportSize({ width: 760, height });
      await clock.waitFor({ state: "detached" });
      result.rounds.push({ width, reducedMotion, mobileClockAbsent: true, breakpointVerified: true });
      await context.close();
      continue;
    }
    const text = () => clock.locator(".newsroom-clock-digits").innerText();
    assert.equal(await text(), "10:00", "wall clock was tied to the 08:00 snapshot");
    const bounds = await clock.boundingBox();
    const beforeBlink = reads;
    const blink = await clock.evaluate(element => {
      const colon = element.querySelector(".newsroom-clock-colon");
      const digits = [...element.querySelectorAll(".newsroom-clock-digit")];
      const animations = colon.getAnimations();
      const style = getComputedStyle(colon);
      const rect = node => ({ x: node.getBoundingClientRect().x, y: node.getBoundingClientRect().y, width: node.getBoundingClientRect().width, height: node.getBoundingClientRect().height });
      const before = [element, colon, ...digits].map(rect);
      const beforeDigits = digits.map(digit => digit.outerHTML);
      const samples = [];
      for (const milliseconds of [0, 250, 500, 750, 1000]) {
        for (const animation of animations) { animation.pause(); animation.currentTime = milliseconds; }
        samples.push({ milliseconds, opacity: Number(getComputedStyle(colon).opacity), boxes: [element, colon, ...digits].map(rect) });
      }
      for (const animation of animations) animation.play();
      return { name: style.animationName, duration: style.animationDuration, count: animations.length, samples, before, digitsUnchanged: JSON.stringify(beforeDigits) === JSON.stringify(digits.map(digit => digit.outerHTML)), digitAnimations: digits.flatMap(digit => digit.getAnimations({ subtree: true })).length };
    });
    if (reducedMotion === "reduce") {
      assert.equal(blink.count, 0, "reduced motion still blinks");
      assert.ok(blink.samples.every(sample => sample.opacity === 1));
    } else {
      assert.equal(blink.name, "newsroom-clock-blink");
      assert.equal(blink.duration, "1s");
      assert.equal(blink.count, 1);
      assert.deepEqual(blink.samples.map(sample => sample.opacity), [1, 1, 0, 0, 1]);
    }
    for (const sample of blink.samples) assert.deepEqual(sample.boxes, blink.before, "blinking shifted clock geometry");
    assert.ok(blink.digitsUnchanged, "blinking changed clock digits");
    assert.equal(blink.digitAnimations, 0, "clock digits are animated");
    assert.equal(reads, beforeBlink, "blinking caused a data/API poll");
    await page.clock.setFixedTime(new Date(`${today}T10:59:59.750+09:00`));
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    assert.equal(await text(), "10:59");
    await page.waitForLoadState("networkidle");
    const beforeTick = reads;
    await page.clock.setFixedTime(new Date(`${today}T11:00:00+09:00`));
    await page.waitForFunction(() => document.querySelector(".newsroom-clock-digits").textContent === "11:00");
    assert.equal(reads, beforeTick, "clock tick caused a data/API poll");
    await page.evaluate(() => window.__clockVisibility(false));
    await page.clock.setFixedTime(new Date(`${today}T14:20:00+09:00`));
    await page.evaluate(() => window.__clockVisibility(true));
    assert.equal(await text(), "14:20", "returning from a hidden tab kept a stale clock");
    await page.clock.setFixedTime(new Date(`${today}T23:59:59+09:00`));
    await page.evaluate(() => window.dispatchEvent(new Event("pageshow")));
    assert.equal(await text(), "23:59");
    const midnight = new Date(Date.parse(`${today}T23:59:59+09:00`) + 1000);
    await page.clock.setFixedTime(midnight);
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    assert.equal(await text(), "00:00");
    assert.equal(await clock.locator('.newsroom-clock-date').innerText(), new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Seoul', month: '2-digit', day: '2-digit' }).format(midnight).split('/').reverse().join('.'));
    assert.match(await page.locator('.newsroom-connection-status').getAttribute('title'), /08:00 기준/);
    assert.deepEqual(await clock.boundingBox(), bounds, "changing digits shifted header geometry");
    await page.screenshot({ path: path.join(out, `${width}-${reducedMotion}-live-clock.png`), animations: "disabled" });
    result.rounds.push({ width, reducedMotion, blink: { name: blink.name, duration: blink.duration, opacity: blink.samples.map(sample => sample.opacity), stableGeometry: true, noBlinkPoll: true }, minuteTick: true, noTickPoll: true, resume: true, midnight: true });
    await context.close();
  }
  assert.deepEqual(result.errors, []); assert.deepEqual(result.writes, []);
  console.log(JSON.stringify(result));
} finally { await browser.close(); await fs.writeFile(path.join(out, 'summary.json'), JSON.stringify(result, null, 2)); }
