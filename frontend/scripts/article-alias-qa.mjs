import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || "playwright");
const base = process.env.DESIGN_QA_URL || "http://127.0.0.1:4186/";
const out = path.resolve(process.env.DESIGN_QA_OUT || ".qa/article-aliases");
const now = new Date().toISOString();
const today = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(new Date());
const fullTitle = "인카금융서비스 발 GA 제재 전운…정상영업 설계사 피해 최소화 한목소리 [금융당국 GA 정책 점검 - ①]";
const link = "https://www.fntimes.com/html/view.php?ud=2026112923185127708a55064dd1_18";
const original = { article_hash: "alias-original", title: "인카금융서비스 발 GA 제재 전운…정상영업 설계사 피해 최소화 한목소...", source: "한국금융신문", link, report_date: today, pub_date: now, category: "own", tone: "negative", own_mentioned: true, negative_target: "own", classification_evidence: "인카금융서비스 발 GA 제재 전운", raw: { articleAliases: [{ articleHash: "alias-legacy", link: "https://news.google.com/rss/articles/legacy" }] } };
const portal = { ...original, article_hash: "alias-portal", title: fullTitle + " - 한국금융신문", link: "https://news.google.com/rss/articles/portal?oc=5", raw: {} };
const articles = [portal, original, { article_hash: "alias-unrelated", title: "삼성화재 자동차보험 보장 확대", source: "보험저널", link: "https://example.com/unrelated", report_date: today, pub_date: now, category: "industry", tone: "neutral" }];
const result = { widths: [], errors: [], writes: [] };
await fs.mkdir(out, { recursive: true });
const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL } : {}) });
try {
  for (const width of [1440, 390]) {
    const context = await browser.newContext({ viewport: { width, height: 900 }, reducedMotion: "reduce" });
    await context.route(/\/(?:operations|articles)\.json(?:\?.*)?$/, route => route.fulfill({ json: { generated_at: now, articles, notifications: [], watch_runs: [], report_runs: [], job_runs: [] } }));
    await context.route(/\/supabase\.json(?:\?.*)?$/, route => route.fulfill({ json: { url: "https://qa-alias.invalid", anon_key: "fixture-not-a-key" } }));
    await context.route("https://qa-alias.invalid/**", route => {
      const headers = { "access-control-allow-origin": "*", "access-control-allow-headers": "*" };
      if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers });
      const { action, payload = {} } = route.request().postDataJSON() || {};
      if (action === "snapshot") return route.fulfill({ headers, json: { ok: true, snapshot_at: now, data: { articles, notifications: [], watch_runs: [], report_runs: [], job_runs: [] } } });
      if (action === "changes") return route.fulfill({ headers, json: { ok: true, revisions: { news_articles: "alias-r1" }, data: {}, warnings: [] } });
      if (action === "article_range") return route.fulfill({ headers, json: { ok: true, articles, next_offset: null } });
      if (action === "workflow_health") return route.fulfill({ headers, json: { ok: true, workflow: { id: payload.workflow, status: "live", latest: null } } });
      if (action === "rest" && payload.method === "GET") return route.fulfill({ headers, json: { ok: true, data: [] } });
      if (route.request().method() === "GET") return route.fulfill({ headers, json: [] });
      result.writes.push(action); return route.abort();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(60000);
    page.on("pageerror", error => result.errors.push(error.message));
    const url = new URL(base); url.searchParams.set("section", "monitoring");
    await page.goto(url.toString(), { waitUntil: "domcontentloaded" });
    await page.locator('.monitor-results[aria-busy="false"]').waitFor();
    assert.equal(await page.locator('.monitor-article-row').count(), 2);
    const headline = page.locator('.monitor-headline a').filter({ hasText: "인카금융서비스 발 GA 제재" });
    assert.equal(await headline.count(), 1);
    assert.equal(await headline.getAttribute('href'), link);
    assert.equal(await headline.innerText(), fullTitle);
    await page.screenshot({ path: path.join(out, `${width}-monitoring.png`), animations: "disabled" });
    await page.locator('[data-section="media"]').click();
    await page.locator('.media-intel-board[aria-busy="false"]').waitFor();
    const issue = page.locator('.media-issue-entry').filter({ hasText: "인카금융서비스 발 GA 제재" });
    assert.equal(await issue.count(), 1);
    assert.equal(await issue.getAttribute('data-article-count'), '1');
    assert.equal(await issue.locator('h3 a').getAttribute('href'), link);
    await page.screenshot({ path: path.join(out, `${width}-issues.png`), animations: "disabled" });
    for (const hash of ['alias-portal', 'alias-legacy']) {
      url.searchParams.set('article_hash', hash);
      await page.goto(url.toString(), { waitUntil: 'domcontentloaded' });
      await page.locator('.monitor-results[aria-busy="false"]').waitFor();
      assert.equal(await page.locator('.monitor-article-row').count(), 1, 'legacy portal links no longer resolve to the canonical article');
      assert.equal(await page.locator('.monitor-headline a').getAttribute('href'), link);
    }
    result.widths.push(width);
    await context.close();
  }
  assert.deepEqual(result.errors, []); assert.deepEqual(result.writes, []);
  console.log(JSON.stringify(result));
} finally { await browser.close(); await fs.writeFile(path.join(out, 'summary.json'), JSON.stringify(result, null, 2)); }
