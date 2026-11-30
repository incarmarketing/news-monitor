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
  for (const [width, height] of [[1440, 900], [390, 844]]) {
    const context = await browser.newContext({ viewport: { width, height }, reducedMotion: "reduce" });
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
    const text = () => clock.locator(".newsroom-clock-digits").innerText();
    assert.equal(await text(), "10:00", "wall clock was tied to the 08:00 snapshot");
    const bounds = await clock.boundingBox();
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
    await page.screenshot({ path: path.join(out, `${width}-live-clock.png`), animations: "disabled" });
    result.rounds.push({ width, minuteTick: true, noTickPoll: true, resume: true, midnight: true });
    await context.close();
  }
  assert.deepEqual(result.errors, []); assert.deepEqual(result.writes, []);
  console.log(JSON.stringify(result));
} finally { await browser.close(); await fs.writeFile(path.join(out, 'summary.json'), JSON.stringify(result, null, 2)); }
