import { navigateSection } from "./qa-sections.mjs";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";
import { assertTextOnlySelects, chooseOption } from "./select-qa.mjs";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || "playwright");
const base = process.env.DESIGN_QA_URL || "http://127.0.0.1:4186/";
const out = path.resolve(process.env.DESIGN_QA_OUT || ".qa/layout-frames");
const selectedWidths = (process.env.LAYOUT_QA_WIDTHS || "").split(",").filter(Boolean).map(Number);
const now = new Date(), today = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(now);
const articles = Array.from({ length: 80 }, (_, index) => ({ article_hash: `layout-${index}`, title: `${index % 3 ? "인카금융서비스, 보험설계사 교육 및 소비자보호 제도 개선 발표" : "금융위원회, GA 보험 판매수수료 제도 개편 추진"} ${index}`, source: "보험저널", link: `https://example.com/layout/${index}`, report_date: today, pub_date: new Date(now.getTime() - index * 60000).toISOString(), category: index % 3 ? "own" : "policy", tone: index % 3 ? "neutral" : "caution", own_mentioned: Boolean(index % 3), summary: "인카금융서비스가 보험설계사 교육 제도 개선과 소비자보호 활동을 확대했다." }));
const selectors = {
  overview: [".editorial-dashboard-header", ".editorial-header-copy h1", ".editorial-kpi-strip", ".desk-priority", ".desk-story-grid", ".desk-story-grid > article", ".desk-story-rank", ".desk-story-category", ".desk-story-grid .desk-tone", ".desk-story-grid h3", ".desk-story-publisher", ".desk-story-grid article > .editorial-issue-link", ".desk-operations", ".desk-analysis", ".desk-watch > span", ".desk-delivery > span", ".desk-slots > span", ".desk-slots > span > *", ".desk-small-multiples h3 small", ".desk-series-count"],
  monitoring: [".monitor-header", ".monitor-filters", ".monitor-results", ".monitor-pagination"],
  media: [".media-command-panel", ".media-main-trend", ".media-keywords", ".media-issues"],
  clipping: [".page-title", ".clipping-workspace"],
  reports: [".report-command-panel", ".a4-report-stage"],
  management: [".page-title", ".management-summary", ".admin-crud-panel, .workspace-loading-registry"],
};
const result = { rounds: [], errors: [], writes: [], simulatedCollections: [], failures: [], selectAssertions: 0 };
await fs.mkdir(out, { recursive: true });
const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL } : {}) });
try {
  for (const [width, height] of [[1920, 1080], [1440, 900], [1366, 768], [1024, 768], [390, 844], [360, 800]]) {
    if (selectedWidths.length && !selectedWidths.includes(width)) continue;
    let revision = 1, refreshMode = "changed";
    const currentArticles = () => revision === 1 ? articles : articles.map((row, index) => index ? row : { ...row, article_hash: `layout-revision-${revision}`, title: `인카금융서비스, 보험 모집질서 제재 관련 소비자보호 및 내부통제 개선 방안 발표 갱신 ${revision}`, source: "한국보험신문", category: "own", own_mentioned: true, tone: "negative", negative_target: "own" });
    const context = await browser.newContext({ viewport: { width, height }, reducedMotion: "reduce" });
    await context.addInitScript(({ selectors }) => {
      let visible = true, offset = 0;
      const NativeDate = Date;
      window.Date = class extends NativeDate { constructor(...args) { super(...(args.length ? args : [NativeDate.now() + offset])); } static now() { return NativeDate.now() + offset; } };
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visible ? "visible" : "hidden" });
      window.__leaveLayout = () => { visible = false; offset += 20 * 60000; document.dispatchEvent(new Event("visibilitychange")); };
      window.__resumeLayout = () => { visible = true; document.dispatchEvent(new Event("visibilitychange")); };
      window.__layoutFrames = [];
      window.__layoutTarget = "overview";
      window.__captureLayout = section => { window.__layoutFrames = []; window.__layoutTarget = section; };
      const read = () => {
        const section = document.querySelector(".app-shell")?.dataset.activeSection;
        const main = [...document.querySelectorAll("main.workspace")].find(node => node.getBoundingClientRect().height > 0 && getComputedStyle(node).display !== "none");
        if (main && getComputedStyle(main).visibility !== "hidden" && section === window.__layoutTarget) {
          const rect = node => { const box = node.getBoundingClientRect(); return [box.x, box.y, box.width, box.height].map(value => Math.round(value * 100) / 100); };
          const boxes = Object.fromEntries((selectors[section] || []).flatMap(selector => [...main.querySelectorAll(selector)].map((node, index) => [index ? `${selector}[${index}]` : selector, rect(node)])));
          const charts = [...main.querySelectorAll(".newsroom-chart")].map(node => ({ width: Math.round(node.clientWidth), height: Math.round(node.clientHeight), viewBox: node.querySelector("svg.dashboard-svg-chart")?.getAttribute("viewBox") }));
          const frame = { section, main: rect(main), header: rect(document.querySelector(".newsroom-masthead")), boxes, charts, scrollY: window.scrollY, documentHeight: document.documentElement.scrollHeight };
          if (JSON.stringify(frame) !== JSON.stringify(window.__layoutFrames.at(-1))) window.__layoutFrames.push(frame);
        }
        requestAnimationFrame(read);
      };
      requestAnimationFrame(read);
    }, { selectors });
    await context.route(/\/supabase\.json(?:\?.*)?$/, route => route.fulfill({ json: { url: "https://qa-layout.invalid", anon_key: "fixture-not-a-key" } }));
    await context.route(/\/(?:operations|articles)\.json(?:\?.*)?$/, route => route.fulfill({ json: { generated_at: now.toISOString(), articles: currentArticles(), notifications: [], watch_runs: [], report_runs: [], job_runs: [] } }));
    await context.route("https://qa-layout.invalid/**", async route => {
      const headers = { "access-control-allow-origin": "*", "access-control-allow-headers": "*" };
      if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers });
      const { action, payload = {} } = route.request().postDataJSON() || {};
      if (["snapshot", "article_range", "media_registry"].includes(action)) await new Promise(resolve => setTimeout(resolve, 700));
      if (action === "snapshot") return route.fulfill({ headers, json: { ok: true, snapshot_at: now.toISOString(), data: { articles: currentArticles(), articles_generated_at: now.toISOString(), notifications: [], watch_runs: [], report_runs: [], job_runs: [] } } });
      if (action === "article_range") return route.fulfill({ headers, json: { ok: true, articles: currentArticles(), next_offset: null } });
      if (action === "changes") return route.fulfill({ headers, json: { ok: true, revisions: { news_articles: `layout-${revision}` }, data: {}, warnings: [] } });
      // The return-from-background scenario advances the browser clock by 20 minutes.
      if (action === "workflow_health") return route.fulfill({ headers, json: { ok: true, workflow: { id: payload.workflow, status: "live", latest: { status: "completed", conclusion: "success", updatedAt: new Date(Date.now() + 21 * 60000).toISOString() } } } });
      if (action === "trigger_collection") {
        assert.equal(payload.send_slack, false, "layout QA requested a real briefing send");
        assert.equal(payload.workflow, "dashboard-refresh.yml");
        result.simulatedCollections.push({ width, mode: refreshMode });
        if (refreshMode === "failed") return route.fulfill({ status: 503, headers, json: { ok: false, error: "qa_dispatch_unavailable" } });
        if (refreshMode === "changed") revision++;
        return route.fulfill({ headers, json: { ok: true, dispatched: true } });
      }
      if (action === "media_registry") return route.fulfill({ headers, json: { ok: true, data: { own_articles: 80, as_of: now.toISOString(), media: Array.from({ length: 24 }, (_, index) => ({ name: `보험 전문매체 ${index + 1}`, article_count: 5, verified_count: 3, last_at: now.toISOString() })), reporters: [], unknown: [] } } });
      if (action === "rest" && payload.method === "GET") return route.fulfill({ headers, json: { ok: true, data: [] } });
      if (route.request().method() === "GET") return route.fulfill({ headers, json: [] });
      result.writes.push(action); return route.abort();
    });
    await context.route(/\/(?:src\/)?(?:MediaAnalysis|Reports|Management)[^/]*\.(?:jsx|js)(?:\?.*)?$/, async route => { await new Promise(resolve => setTimeout(resolve, 350)); await route.continue(); });
    await context.route(/\.woff2(?:\?.*)?$/, async route => { if (route.request().resourceType() === "font") await new Promise(resolve => setTimeout(resolve, 900)); await route.continue(); });
    const page = await context.newPage(); page.setDefaultTimeout(60000);
    page.on("pageerror", error => result.errors.push(error.message));
    const check = async (section, label) => {
      await page.waitForTimeout(160);
      result.selectAssertions += await assertTextOnlySelects(page.locator("main.workspace:visible"), label);
      const frames = await page.evaluate(() => window.__layoutFrames);
      assert.ok(frames.length, `${label}: no captured frames`);
      const first = frames[0];
      for (const frame of frames) {
        if (width >= 1201) {
          assert.deepEqual(frame.main, first.main, `${label}: workspace changed between paints`);
          assert.ok(frame.documentHeight <= height + 1, `${label}: data arrival added document scrolling`);
        }
        // Mobile form focus may scroll the page; compare its document position.
        const headerPosition = value => value.header.map((position, index) => position + (index === 1 && width < 1201 && section !== "overview" ? value.scrollY : 0));
        assert.deepEqual(headerPosition(frame), headerPosition(first), `${label}: masthead moved`);
        for (const [selector, box] of Object.entries(first.boxes)) {
          const next = frame.boxes[selector];
          assert.ok(next, `${label}: missing ${selector}`);
          // Mobile lists may grow when data arrives; the command bar must never rewrap.
          if (width < 1201 && section !== "overview" && !(section === "media" && selector === ".media-command-panel")) continue;
          assert.ok(box.every((value, index) => Math.abs(value - next[index]) <= 1), `${label}: ${selector} moved ${box} -> ${next}`);
        }
        for (const chart of frame.charts) if (chart.viewBox && chart.width > 0 && chart.height > 0) assert.equal(chart.viewBox, `0 0 ${chart.width} ${chart.height}`, `${label}: chart painted with stale hidden dimensions`);
      }
      result.rounds.push({ width, section, label, frames: frames.length });
      if (process.env.LAYOUT_QA_PROGRESS === "1") console.log(JSON.stringify(result.rounds.at(-1)));
    };
    await page.goto(new URL("?section=overview", base).toString(), { waitUntil: "domcontentloaded" });
    await page.locator('.desk-priority[aria-busy="false"]').waitFor(); await page.evaluate(() => document.fonts.ready);
    await check("overview", "initial data and delayed fonts");
    const sections = ["monitoring", "media", "regulators", "clipping", "scraps", ...((width <= 760 || width >= 1241) ? ["reports"] : []), "stocks", ...(width > 760 ? ["management"] : []), "overview"];
    for (let round = 0; round < 3; round++) for (const section of sections) {
      await page.evaluate(target => window.__captureLayout(target), section);
      await navigateSection(page, section);
      if (section === "media") await page.locator('.media-intel-board[aria-busy="false"]').waitFor();
      if (section === "management") await page.locator('.media-registry[aria-busy="false"]').waitFor();
      await page.locator('main.workspace:visible:not(.workspace-loading)').waitFor(); await page.evaluate(() => document.fonts.ready);
      await check(section, `navigation round ${round + 1}`);
      if (section === "management") {
        assert.equal(await page.locator('.registry-error').count(), 0, "registry data was rejected instead of rendered");
        await page.getByRole("textbox", { name: "언론사·기자 검색" }).fill("qa-no-matching-publisher");
        await check(section, "registry search with no results");
        await page.getByRole("textbox", { name: "언론사·기자 검색" }).fill("");
      }
      if (round === 0) await page.screenshot({ path: path.join(out, `${width}-${section}.png`), animations: "disabled" });
    }
    if (width > 760) {
      await navigateSection(page, "management");
      await page.getByRole("button", { name: "키워드 문맥", exact: true }).click();
      const panel = page.locator(".management-workspace .admin-panel-body");
      result.selectAssertions += await assertTextOnlySelects(panel, "keyword context form");
      await panel.evaluate(node => { node.scrollTop = 180; }); const position = await panel.evaluate(node => node.scrollTop);
      await page.locator('[data-section="overview"]').click(); await navigateSection(page, "management");
      assert.ok(await page.getByRole("button", { name: "키워드 문맥", exact: true }).evaluate(node => node.classList.contains("active")), "management return lost its tab");
      if (width >= 1201) assert.equal(await panel.evaluate(node => node.scrollTop), position, "management return lost its scroll position");
    }
    await page.locator('[data-section="overview"]').click();
    // Keep the refresh button fully visible before measuring refresh-induced movement.
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.evaluate(() => { window.__leaveLayout(); window.__captureLayout("overview"); }); revision++;
    await page.evaluate(() => window.__resumeLayout()); await page.waitForTimeout(1800);
    await check("overview", "background refresh after 20 minutes");
    await page.evaluate(() => window.__captureLayout("overview"));
    await chooseOption(page, page.getByRole("combobox", { name: "우선 이슈 정렬 및 보기" }), "own");
    await check("overview", "open and close sort menu");
    const sort = page.getByRole("combobox", { name: "우선 이슈 정렬 및 보기" });
    const sortBounds = await sort.boundingBox();
    await sort.focus(); await sort.press("ArrowDown");
    await page.getByRole("listbox").waitFor();
    await page.waitForFunction(() => document.querySelector(".app-select-content")?.contains(document.activeElement));
    const alignments = await page.getByRole("option").evaluateAll(nodes => nodes.map(node => getComputedStyle(node).textAlign));
    assert.ok(alignments.every(align => align === "center"), "opened options are not centered");
    await page.keyboard.press("Escape");
    await page.getByRole("listbox").waitFor({ state: "detached" });
    await page.waitForFunction(() => document.activeElement?.matches(".desk-priority .app-select"));
    assert.ok(await sort.evaluate(node => document.activeElement === node), "closing the select lost focus");
    await chooseOption(page, sort, "spread");
    assert.deepEqual(await sort.boundingBox(), sortBounds, "changing to a longer label resized or moved the select");
    await check("overview", "text-only select keyboard and long label");
    await chooseOption(page, sort, "own");
    for (const mode of ["changed", "unchanged", "failed"]) {
      refreshMode = mode;
      await page.evaluate(() => window.__captureLayout("overview"));
      await page.getByRole("button", { name: "새 기사 수집", exact: true }).click();
      await page.waitForFunction(() => document.querySelector('.newsroom-collect')?.getAttribute('aria-busy') === 'false', undefined, { timeout: 90000 });
      if (mode === "changed") await page.waitForFunction(version => document.querySelector('.desk-story-grid')?.textContent.includes(`갱신 ${version}`), revision);
      await check("overview", `manual refresh: ${mode}`);
    }
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.locator('.desk-priority[aria-busy="false"]').waitFor();
    await check("overview", "warm browser reload");
    await page.screenshot({ path: path.join(out, `${width}-reloaded-home.png`), fullPage: width < 1201, animations: "disabled" });
    await context.close();
  }
  assert.deepEqual(result.errors, []); assert.deepEqual(result.writes, []);
  console.log(JSON.stringify(result));
} catch (error) { result.failures.push(error.message); throw error; }
finally { await browser.close(); await fs.writeFile(path.join(out, "summary.json"), JSON.stringify(result, null, 2)); }
