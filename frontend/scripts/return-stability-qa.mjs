import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";
import { chooseOption } from "./select-qa.mjs";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || "playwright");
const base = process.env.DESIGN_QA_URL || "http://127.0.0.1:4186/";
const out = path.resolve(process.env.DESIGN_QA_OUT || ".qa/return-stability");
const today = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(new Date());
const now = new Date(`${today}T09:00:00+09:00`).toISOString();
const shortTitle = "인카금융서비스 내부통제 점검…보험 모집질서 위반 제재";
const longTitle = "인카금융서비스 발 GA 제재 전운…정상영업 설계사 피해 최소화 한목소리 [금융당국 GA 정책 점검 - ①] 보험대리점 모집질서 위반에 대한 과징금과 업무정지 처분 논의, 기존 보험계약 관리와 소비자 보호 방안까지 종합 점검";
const titles = [shortTitle, "보험 판매수수료 1200%룰 시행 앞두고 설계사 영업 관리 변화", "삼성화재 자동차보험 보장 확대와 장기보험 실적 발표", "보험대리점 개인정보 보호 점검과 소비자 피해 예방 방안", "한화생명 연금보험 신상품 출시와 보험금 지급 서비스 개선", "인카금융서비스 보험설계사 전문교육 센터 개설", "인카금융서비스, 아이지넷과 마이데이터 업무협약 체결", "미래에셋생명 변액보험 자산관리 서비스 확대", "롯데손해보험 장기보험 손해율 관리와 지급여력 점검"];
const articles = titles.map((title, index) => ({ article_hash: `return-${index}`, title, source: "한국금융신문", link: `https://example.com/return/${index}`, report_date: today, pub_date: new Date(Date.parse(now) - index * 60000).toISOString(), category: [0, 5, 6].includes(index) ? "own" : index === 1 ? "policy" : "industry", tone: index === 0 ? "negative" : index === 1 ? "caution" : "neutral", own_mentioned: [0, 5, 6].includes(index), negative_target: index === 0 ? "own" : "", classification_evidence: index === 0 ? "인카금융서비스의 모집질서 위반에 대한 제재가 논의됐다." : "", summary: title }));
const result = { rounds: [], errors: [], writes: [] };
await fs.mkdir(out, { recursive: true });
const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL } : {}) });
try {
  for (const [width, height] of [[1440, 900], [1366, 768]]) {
    let revision = 1;
    const context = await browser.newContext({ viewport: { width, height }, reducedMotion: "reduce" });
    await context.addInitScript(({ now }) => {
      let visible = true, offset = 0;
      const NativeDate = Date;
      const origin = NativeDate.parse(now), started = performance.now();
      const clock = () => origin + offset + performance.now() - started;
      window.Date = class extends NativeDate { constructor(...args) { super(...(args.length ? args : [clock()])); } static now() { return clock(); } };
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visible ? "visible" : "hidden" });
      window.__leave = () => { visible = false; offset += 20 * 60000; document.dispatchEvent(new Event("visibilitychange")); };
      window.__return = () => { visible = true; document.dispatchEvent(new Event("visibilitychange")); };
      window.__captureReturn = () => {
        const frames = [], started = performance.now();
        window.__returnFrames = frames; window.__returnDone = false;
        const read = () => {
          if (document.querySelector('.app-shell')?.dataset.activeSection === 'overview') {
            const boxes = [...document.querySelectorAll('.desk-story-grid > article,.desk-operations,.desk-analysis')].map(node => { const r = node.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; });
            const charts = [...document.querySelectorAll('.dashboard-workbench .newsroom-chart')].map(node => ({ width: Math.round(node.clientWidth), height: Math.round(node.clientHeight), viewBox: node.querySelector('svg')?.getAttribute('viewBox') }));
            const frame = { boxes, charts };
            if (JSON.stringify(frames.at(-1)) !== JSON.stringify(frame)) frames.push(frame);
          }
          if (performance.now() - started < 2600) requestAnimationFrame(read); else window.__returnDone = true;
        }; requestAnimationFrame(read);
      };
    }, { now });
    await context.route(/\/(?:operations|articles)\.json(?:\?.*)?$/, route => route.fulfill({ json: { generated_at: now, articles, notifications: [], watch_runs: [], report_runs: [], job_runs: [] } }));
    await context.route(/\/supabase\.json(?:\?.*)?$/, route => route.fulfill({ json: { url: "https://qa-return.invalid", anon_key: "fixture-not-a-key" } }));
    await context.route("https://qa-return.invalid/**", async route => {
      const headers = { "access-control-allow-origin": "*", "access-control-allow-headers": "*" };
      if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers });
      const { action, payload = {} } = route.request().postDataJSON() || {};
      const rows = articles.map((row, index) => index === 0 && revision === 2 ? { ...row, title: longTitle } : row);
      if (revision === 2 && ["changes", "snapshot"].includes(action)) await new Promise(resolve => setTimeout(resolve, 400));
      if (action === "snapshot") return route.fulfill({ headers, json: { ok: true, snapshot_at: now, data: { articles_generated_at: now, articles: rows, notifications: [], report_runs: [], job_runs: [], watch_runs: [] } } });
      if (action === "changes") return route.fulfill({ headers, json: { ok: true, revisions: { news_articles: `return-r${revision}` }, data: {}, warnings: [] } });
      if (action === "article_range") return route.fulfill({ headers, json: { ok: true, articles: rows, next_offset: null } });
      if (action === "workflow_health") return route.fulfill({ headers, json: { ok: true, workflow: { id: payload.workflow, status: "live", latest: null } } });
      if (action === "rest" && payload.method === "GET") return route.fulfill({ headers, json: { ok: true, data: [] } });
      if (route.request().method() === "GET") return route.fulfill({ headers, json: [] });
      result.writes.push(action); return route.abort();
    });
    const page = await context.newPage(); page.setDefaultTimeout(60000);
    page.on("pageerror", error => result.errors.push(error.message));
    const url = new URL(base); url.searchParams.set("section", "overview");
    await page.goto(url.toString(), { waitUntil: "domcontentloaded" });
    await page.locator('.desk-priority[aria-busy="false"]').waitFor(); await page.evaluate(() => document.fonts.ready);
    await page.evaluate(() => window.__captureReturn()); await page.waitForFunction(() => window.__returnDone);
    const before = await page.evaluate(() => window.__returnFrames.at(-1).boxes);
    assert.equal(before.length, 7);
    assert.ok(Math.max(...before.slice(0, 5).map(box => box[3])) - Math.min(...before.slice(0, 5).map(box => box[3])) <= 1, "Home rows are not equal height");
    await page.evaluate(() => window.__leave()); revision = 2;
    await page.evaluate(() => { window.__captureReturn(); window.__return(); });
    await page.waitForFunction(() => window.__returnDone);
    for (const frame of await page.evaluate(() => window.__returnFrames)) assert.deepEqual(frame.boxes, before, "a background title update moved Home rows or panels");
    const headline = page.locator('.desk-story-grid h3').filter({ hasText: longTitle }); await headline.waitFor();
    const clipped = await headline.evaluate(node => node.scrollHeight > node.clientHeight + 1 || node.firstElementChild.scrollHeight > node.firstElementChild.clientHeight + 1);
    if (clipped) { await headline.hover(); await page.getByRole("tooltip").filter({ hasText: longTitle }).waitFor(); }
    await page.screenshot({ path: path.join(out, `${width}-long-headline.png`), animations: "disabled" });
    await page.locator('[data-section="monitoring"]').click(); await page.locator('.monitor-results[aria-busy="false"]').waitFor();
    await page.setViewportSize({ width: width + 80, height: height + 40 });
    await page.evaluate(() => window.__captureReturn()); await page.locator('[data-section="overview"]').click();
    await page.waitForFunction(() => window.__returnDone);
    const resized = await page.evaluate(() => window.__returnFrames);
    for (const frame of resized) {
      assert.equal(frame.charts.length, 4, 'return hid the charts instead of restoring their dimensions');
      for (const chart of frame.charts) assert.equal(chart.viewBox, `0 0 ${chart.width} ${chart.height}`, "return painted a chart with its old hidden size");
    }
    await page.setViewportSize({ width, height });
    await page.locator('[data-section="reports"]').click(); await page.locator('.report-workspace').waitFor();
    await page.getByRole("button", { name: "월간", exact: true }).click();
    await page.getByRole("tab", { name: "언론사 보도량", exact: true }).click();
    const reportScroll = page.locator('.newspaper-article-index');
    await reportScroll.evaluate(node => { node.scrollTop = 150; }); const savedScroll = await reportScroll.evaluate(node => node.scrollTop);
    assert.ok(savedScroll > 0, "report fixture did not exercise a scroll position");
    await page.locator('[data-section="monitoring"]').click(); await page.locator('[data-section="reports"]').click();
    await page.locator('.report-workspace').waitFor();
    assert.equal(await page.getByRole("tab", { name: "언론사 보도량", exact: true }).getAttribute("aria-selected"), "true");
    assert.equal(await reportScroll.evaluate(node => node.scrollTop), savedScroll, "report return lost the reading position");
    await page.screenshot({ path: path.join(out, `${width}-report-return.png`), animations: "disabled" });
    await page.locator('[data-section="clipping"]').click(); await page.getByRole('tab', { name: '당사', exact: true }).click();
    await chooseOption(page, page.getByRole('combobox', { name: '클리핑 정렬' }), 'latest');
    await page.locator('[data-section="overview"]').click(); await page.locator('[data-section="clipping"]').click();
    assert.equal(await page.getByRole('tab', { name: '당사', exact: true }).getAttribute('aria-selected'), 'true');
    assert.equal(await page.getByRole('combobox', { name: '클리핑 정렬' }).getAttribute('data-value'), 'latest');
    await page.getByRole('tab', { name: '전체', exact: true }).click();
    await page.setViewportSize({ width, height: 520 });
    const clippingScroll = page.locator('.clipping-candidate-panel');
    await clippingScroll.evaluate(node => { node.scrollTop = 100; });
    const clippingPosition = await clippingScroll.evaluate(node => node.scrollTop);
    assert.ok(clippingPosition > 0, `clipping fixture did not exercise a scroll position: ${await clippingScroll.evaluate(node => JSON.stringify({height:node.clientHeight,content:node.scrollHeight,count:node.querySelectorAll('article').length}))}`);
    await page.locator('[data-section="overview"]').click(); await page.locator('[data-section="clipping"]').click();
    assert.equal(await clippingScroll.evaluate(node => node.scrollTop), clippingPosition, 'clipping return lost the reading position after a category change');
    await page.setViewportSize({ width, height });
    await page.locator('[data-section="regulators"]').click();
    const theme = page.locator('.regulator-theme-grid > button[data-category="판매채널/GA"]'); await theme.click();
    await page.locator('[data-section="overview"]').click(); await page.locator('[data-section="regulators"]').click();
    assert.equal(await theme.getAttribute('aria-pressed'), 'true', 'regulator return lost the selected category');
    await page.locator('[data-section="media"]').click(); await page.locator('.media-intel-board[aria-busy="false"]').waitFor();
    const sort = page.getByRole('combobox', { name: '주요 보도 이슈 정렬' });
    const anchors = () => page.locator('.media-main-trend,.media-keywords,.media-issues').evaluateAll(nodes => nodes.map(node => { const r = node.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }));
    const mediaBefore = await anchors();
    const dates = async () => page.locator('.media-issue-entry time').evaluateAll(nodes => nodes.map(node => node.dateTime));
    const latest = await dates(); assert.deepEqual(latest, [...latest].sort().reverse());
    const pool = await page.locator('.media-issue-entry h3 a').evaluateAll(nodes => nodes.map(node => node.href).sort());
    await chooseOption(page, sort, 'related');
    assert.deepEqual(await page.locator('.media-issue-entry h3 a').evaluateAll(nodes => nodes.map(node => node.href).sort()), pool);
    await chooseOption(page, sort, 'risk');
    const tones = await page.locator('.media-issue-kicker [data-tone]').evaluateAll(nodes => nodes.map(node => ({'부정':3,'주의':2,'중립':1,'긍정':0}[node.dataset.tone] ?? 1)));
    assert.deepEqual(tones, [...tones].sort((a,b)=>b-a));
    assert.deepEqual(await anchors(), mediaBefore, 'issue sorting moved neighboring panels');
    assert.equal(await page.locator('.media-issue-publisher').count(), pool.length);
    assert.ok((await page.locator('.media-issue-publisher').allTextContents()).every(name => name === '한국금융신문'));
    assert.doesNotMatch(await page.locator('.media-issue-digest').innerText(), /외\s*\d+곳|기사\s*\d+\s*건/);
    await page.locator('[data-section="overview"]').click(); await page.locator('[data-section="media"]').click();
    assert.equal(await sort.getAttribute('data-value'), 'risk');
    await page.screenshot({ path: path.join(out, `${width}-media-sorted.png`), animations: 'disabled' });
    for (const mobileWidth of [390,320]) {
      await page.setViewportSize({width:mobileWidth,height:844});
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth + 1), 'mobile issue controls overflowed the viewport');
      assert.ok(await sort.locator('.app-select-value').evaluate(node => node.scrollWidth <= node.clientWidth + 1), 'mobile issue sort label was truncated');
      await page.screenshot({path:path.join(out,`${width}-media-mobile-${mobileWidth}.png`),animations:'disabled'});
    }
    result.rounds.push({ width, titleUpdateStable: true, chartReturnStable: true, reportStateRetained: true, clippingStateRetained: true, issueSortingVerified: true });
    await context.close();
  }
  assert.deepEqual(result.errors, []); assert.deepEqual(result.writes, []);
  console.log(JSON.stringify(result));
} finally { await browser.close(); await fs.writeFile(path.join(out, "summary.json"), JSON.stringify(result, null, 2)); }
