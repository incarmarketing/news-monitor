import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";
import { chooseOption } from "./select-qa.mjs";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || "playwright");
const base = process.env.DESIGN_QA_URL || "http://127.0.0.1:4186/";
const out = path.resolve(process.env.DESIGN_QA_OUT || ".qa/font-lock");
const bytes = await fs.readFile(new URL("../node_modules/pretendard/dist/web/variable/woff2/PretendardVariable.woff2", import.meta.url));
const now = new Date(), today = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(now);
const initialTitle = "인카금융서비스, 마이데이터 플랫폼 업무협약 체결";
const changedTitle = "인카금융서비스, 마이데이터 플랫폼 업무협약 체결 및 GA 소비자보호 확대";
const articles = Array.from({ length: 12 }, (_, index) => ({ article_hash: `font-${index}`, title: index ? `인카금융서비스, 보험설계사 역량 강화 프로그램 ${index}` : initialTitle, source: "보험저널", link: `https://example.com/font/${index}`, report_date: today, pub_date: new Date(now.getTime() - index * 60000).toISOString(), category: "own", own_mentioned: true, tone: "neutral", summary: "보험설계사 교육 및 서비스 개선 소식이다." }));
await fs.mkdir(out, { recursive: true });
const report = { cases: [], errors: [], writes: [] };
const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL } : {}) });
try {
  for (const mode of ["ready", "late", "failed"]) {
    let revision = 1, fontRequests = 0, release;
    const gate = new Promise(resolve => { release = resolve; });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
    await context.addInitScript(() => {
      const NativeDate = Date; let offset = 0, visible = true;
      window.Date = class extends NativeDate { constructor(...args) { super(...(args.length ? args : [NativeDate.now() + offset])); } static now() { return NativeDate.now() + offset; } };
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visible ? "visible" : "hidden" });
      window.__fontLeave = () => { visible = false; offset += 20 * 60000; document.dispatchEvent(new Event("visibilitychange")); };
      window.__fontReturn = () => { visible = true; document.dispatchEvent(new Event("visibilitychange")); };
      window.__fontPaints = [];
      const fetch = window.fetch;
      window.fetch = function(input, init) {
        try { if (JSON.parse(init?.body || "{}").action === "snapshot") window.__fontSnapshotStarted = performance.now(); } catch {}
        return fetch.call(this, input, init);
      };
      const record = () => {
        const shell = document.querySelector(".app-shell");
        if (shell && getComputedStyle(shell).visibility !== "hidden") {
          const state = { mode: document.documentElement.dataset.uiFont || "", family: getComputedStyle(shell).fontFamily };
          if (JSON.stringify(state) !== JSON.stringify(window.__fontPaints.at(-1))) window.__fontPaints.push(state);
          if (!window.__fontVisibleAt) window.__fontVisibleAt = performance.now();
        }
        requestAnimationFrame(record);
      }; requestAnimationFrame(record);
    });
    await context.route(/\.woff2(?:\?.*)?$/, async route => {
      if (route.request().resourceType() !== "font") return route.continue();
      fontRequests++;
      assert.doesNotMatch(route.request().url(), /subset\./, "a route still requested per-glyph font subsets");
      if (mode === "failed") return route.abort();
      if (mode === "late") await gate;
      return route.fulfill({ contentType: "font/woff2", body: bytes });
    });
    await context.route(/\/supabase\.json(?:\?.*)?$/, route => route.fulfill({ json: { url: "https://qa-font.invalid", anon_key: "fixture-not-a-key" } }));
    await context.route(/\/(?:operations|articles)\.json(?:\?.*)?$/, route => route.fulfill({ json: { generated_at: now.toISOString(), articles, notifications: [], watch_runs: [], report_runs: [], job_runs: [] } }));
    await context.route("https://qa-font.invalid/**", async route => {
      const headers = { "access-control-allow-origin": "*", "access-control-allow-headers": "*" };
      if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers });
      const { action, payload = {} } = route.request().postDataJSON() || {};
      const rows = articles.map((row, index) => index === 0 && revision > 1 ? { ...row, title: changedTitle } : row);
      if (action === "snapshot") return route.fulfill({ headers, json: { ok: true, snapshot_at: now.toISOString(), data: { articles: rows, articles_generated_at: now.toISOString(), notifications: [], watch_runs: [], report_runs: [], job_runs: [] } } });
      if (action === "changes") return route.fulfill({ headers, json: { ok: true, revisions: { news_articles: `font-${revision}` }, data: {}, warnings: [] } });
      if (action === "article_range") return route.fulfill({ headers, json: { ok: true, articles: rows, next_offset: null } });
      if (action === "workflow_health") return route.fulfill({ headers, json: { ok: true, workflow: { id: payload.workflow, status: "live", latest: null } } });
      if (action === "media_registry") return route.fulfill({ headers, json: { ok: true, data: { media: [], reporters: [], unknown: [], own_articles: 0, as_of: now.toISOString() } } });
      if (action === "rest" && payload.method === "GET") return route.fulfill({ headers, json: { ok: true, data: [] } });
      if (route.request().method() === "GET") return route.fulfill({ headers, json: [] });
      report.writes.push(action); return route.abort();
    });
    const page = await context.newPage(); page.setDefaultTimeout(60000);
    page.on("pageerror", error => report.errors.push(error.message));
    const client = await context.newCDPSession(page);
    await client.send("DOM.enable"); await client.send("CSS.enable");
    const expected = mode === "ready" ? "web" : "system";
    const sample = async label => {
      assert.equal(await page.locator("html").getAttribute("data-ui-font"), expected);
      const targets = await page.evaluate(() => {
        document.querySelectorAll("[data-font-target]").forEach(node => node.removeAttribute("data-font-target"));
        return [...document.querySelectorAll(".app-select-item"), ...document.querySelectorAll(".newsroom-navigation span,main.workspace h1,main.workspace h2,main.workspace h3,.media-issue-headline")].filter(node => node.textContent.trim() && node.getBoundingClientRect().width && getComputedStyle(node).visibility !== "hidden").slice(0, 22).map((node, index) => { node.dataset.fontTarget = index; return { id: index, text: node.textContent.trim() }; });
      });
      const { root } = await client.send("DOM.getDocument");
      for (const target of targets) {
        const { nodeId } = await client.send("DOM.querySelector", { nodeId: root.nodeId, selector: `[data-font-target="${target.id}"]` });
        const { fonts } = await client.send("CSS.getPlatformFontsForNode", { nodeId });
        assert.ok(fonts.length && fonts.every(font => font.isCustomFont === (expected === "web")), `${mode}/${label}: ${target.text} rendered with ${JSON.stringify(fonts)}`);
      }
      assert.equal(await page.evaluate(() => document.fonts.size), expected === "web" ? 1 : 0);
      return targets.length;
    };
    await page.goto(new URL("?section=overview", base).toString(), { waitUntil: "domcontentloaded" });
    await page.locator("html[data-ui-font]").waitFor();
    assert.equal(await page.locator("html").getAttribute("data-ui-font"), expected);
    await page.locator('.desk-priority[aria-busy="false"]').waitFor();
    const before = await sample("first paint");
    if (mode === "late") {
      assert.ok(await page.evaluate(() => window.__fontSnapshotStarted < window.__fontVisibleAt), "data loading was serialized behind the font timeout");
      release(); await page.waitForTimeout(500); await sample("late file completed");
    }
    const initialRequests = fontRequests;
    assert.ok(initialRequests <= (mode === "failed" ? 2 : 1), "the preload and the font loader downloaded the same file twice");
    let inspected = before;
    for (const section of ["media", "management", "monitoring", "overview"]) {
      await page.locator(`[data-section="${section}"]`).click();
      await page.locator("main.workspace:visible:not(.workspace-loading)").waitFor();
      if (section === "media") await page.locator('.media-intel-board[aria-busy="false"]').waitFor();
      inspected += await sample(section);
    }
    const sort = page.getByRole("combobox", { name: "우선 이슈 정렬 및 보기" });
    await sort.click(); await page.getByRole("listbox").waitFor();
    inspected += await sample("portal dropdown");
    await page.keyboard.press("Escape");
    await chooseOption(page, sort, "own");
    await page.evaluate(() => window.__fontLeave()); revision++;
    await page.evaluate(() => window.__fontReturn());
    await page.locator(".desk-story-grid h3").filter({ hasText: changedTitle }).waitFor();
    inspected += await sample("new headline after background refresh");
    assert.equal(fontRequests, initialRequests, "navigation or new article text initiated another font download");
    const paints = await page.evaluate(() => window.__fontPaints);
    assert.equal(paints.length, 1, "the visible app changed typeface after its first paint");
    await page.screenshot({ path: path.join(out, `${mode}.png`), animations: "disabled" });
    report.cases.push({ mode, chosen: expected, fontRequests, inspected, paints });
    await context.close();
  }
  assert.deepEqual(report.errors, []); assert.deepEqual(report.writes, []);
  console.log(JSON.stringify(report));
} finally { await browser.close(); await fs.writeFile(path.join(out, "summary.json"), JSON.stringify(report, null, 2)); }
