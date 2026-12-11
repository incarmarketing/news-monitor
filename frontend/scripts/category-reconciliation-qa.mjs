import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || "playwright");
const base = process.env.DESIGN_QA_URL || "http://127.0.0.1:4189/";
const out = path.resolve(process.env.DESIGN_QA_OUT || ".qa/category-reconciliation");
const now = new Date();
const today = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(now);
const articleTime = Date.parse(`${today}T12:00:00+09:00`);
const makeArticle = (index, category, title, extra = {}) => ({
  article_hash: `category-qa-${index}`, report_date: today,
  pub_date: new Date(articleTime - index * 1000).toISOString(),
  link: `https://example.com/category-qa/${index}`, source: "보험저널", category, title,
  tone: "neutral", summary: title, ...extra,
});
const articles = [
  ...Array.from({ length: 600 }, (_, index) => makeArticle(index, "industry", `삼성화재 보험상품 보장 개선 안내 ${index}`)),
  makeArticle(600, "competitor", "지에이코리아 GA 보험대리점 영업 교육 확대"),
  makeArticle(601, "regulation", "금융위원회 보험 판매수수료 개편 기준 발표"),
  makeArticle(602, "own", "인카금융서비스 보험설계사 교육 확대", { own_mentioned: true }),
  makeArticle(603, "own", "인카금융서비스 보험 내부통제 위반 제재 검토", { own_mentioned: true, tone: "negative", negative_target: "own", classification_evidence: "인카금융서비스 내부통제 위반 제재 검토" }),
  makeArticle(604, "other", "보험 보장 한도 안내", { own_mentioned: true, body: "보험사별 지급한도를 비교한다. 자료협조: 인카금융서비스상품전략연구소", summary: "자료협조: 인카금융서비스상품전략연구소" }),
  makeArticle(605, "other", "인카금융서비스 보험 내부통제 제재 검토", { own_mentioned: true, tone: "caution", negative_target: "own" }),
  makeArticle(606, "sponsorship", "보험회사 지역사회 후원 협약 체결"),
  makeArticle(607, "regulation", "한국은행 가계대출 기준과 은행권 대출 전망"),
  makeArticle(608, "regulation", "보험 판매채널 감독 자료", { source: "금융감독원" }),
];

await fs.mkdir(out, { recursive: true });
const result = { scenarios: [], errors: [], writesBlocked: [] };
const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL } : {}) });
try {
  for (const width of [1440, 390]) {
    let fixtureArticles = articles;
    const context = await browser.newContext({ viewport: { width, height: width === 1440 ? 900 : 844 }, reducedMotion: "reduce" });
    await context.route(/\/supabase\.json(?:\?.*)?$/, route => route.fulfill({ json: { url: "https://qa-categories.invalid", anon_key: "fixture-not-a-key" } }));
    await context.route(/\/(?:operations|articles)\.json(?:\?.*)?$/, route => route.fulfill({ json: { generated_at: now.toISOString(), articles: fixtureArticles } }));
    await context.route("https://qa-categories.invalid/**", route => {
      const headers = { "access-control-allow-origin": "*", "access-control-allow-headers": "*" };
      if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers });
      const { action, payload = {} } = route.request().postDataJSON() || {};
      if (action === "snapshot") return route.fulfill({ headers, json: { ok: true, snapshot_at: now.toISOString(), data: { articles: fixtureArticles, articles_generated_at: now.toISOString(), notifications: [], watch_runs: [], report_runs: [], job_runs: [] } } });
      if (action === "changes") return route.fulfill({ headers, json: { ok: true, revisions: {}, data: {}, warnings: [] } });
      if (action === "article_range") return route.fulfill({ headers, json: { ok: true, articles: fixtureArticles, next_offset: null } });
      if (action === "workflow_health") return route.fulfill({ headers, json: { ok: true, workflow: { id: payload.workflow, status: "live", latest: { status: "completed", conclusion: "success", updatedAt: now.toISOString() } } } });
      if (action === "rest" && payload.method === "GET") return route.fulfill({ headers, json: { ok: true, data: [] } });
      result.writesBlocked.push(action); return route.abort();
    });
    const page = await context.newPage();
    page.on("pageerror", error => result.errors.push(error.message));
    await page.goto(new URL("?section=overview", base).toString(), { waitUntil: "domcontentloaded" });
    await page.locator('.desk-priority[aria-busy="false"]').waitFor({ timeout: 60000 });
    const kpis = await page.locator(".editorial-kpi-strip button").evaluateAll(nodes => Object.fromEntries(nodes.map(node => [node.querySelector("small").textContent, Number(node.querySelector("b").textContent.replace(/,/g, ""))])));
    assert.ok(kpis["기사"] > 500, "home aggregates were truncated by ranking/context caps");
    assert.equal(kpis["당사"], 2);
    assert.equal(kpis["부정"], 1, "company risk beyond the ranking candidate cap was lost");
    await page.getByRole("button", { name: "현황", exact: true }).click();
    const categories = await page.locator(".desk-delta-table tbody tr").evaluateAll(nodes => Object.fromEntries(nodes.map(node => [node.querySelector("th").textContent, Number(node.querySelector("td").textContent.replace(/\D/g, ""))])));
    assert.equal(categories["당사"], 2);
    assert.equal(categories["당사"], kpis["당사"]);
    assert.equal(categories["기타"], 2);
    assert.equal(categories["스폰서십"], 1);
    assert.equal(Object.values(categories).reduce((sum, value) => sum + value, 0), kpis["기사"]);
    await page.getByRole("button", { name: "닫기", exact: true }).click();
    const graphCounts = await page.locator(".desk-small-multiples h3").evaluateAll(nodes => nodes.map(node => ({ label: node.textContent.replace(/[\d,]+건$/, ""), value: Number(node.querySelector(".desk-series-count").textContent.replace(/,/g, "")) })));
    for (const row of graphCounts) assert.equal(row.value, categories[row.label], `${row.label} chart disagrees with its category`);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: path.join(out, `${width}-home.png`), animations: "disabled" });
    await page.locator('[data-section="monitoring"]').click();
    await page.locator('.monitor-results[aria-busy="false"]').waitFor({ timeout: 60000 });
    const tabs = await page.locator(".monitor-category-tabs button").evaluateAll(nodes => nodes.map(node => ({ label: node.textContent.replace(/[\d,]+$/, "").trim(), count: Number(node.querySelector("b").textContent.replace(/,/g, "")) })));
    for (const tab of tabs) assert.equal(tab.count, tab.label === "전체" ? kpis["기사"] : categories[tab.label], `${tab.label}: home and monitoring differ`);
    await page.getByRole("tab", { name: /^당사/ }).click();
    await page.waitForFunction(() => document.querySelectorAll(".monitor-article-row").length === 2);
    assert.equal(await page.locator(".monitor-article-row").count(), 2);
    await page.locator('[data-section="overview"]').click();
    await page.locator(".editorial-kpi-strip button.own").click();
    await page.locator('.monitor-results[aria-busy="false"]').waitFor();
    await page.waitForFunction(() => document.querySelectorAll(".monitor-article-row").length === 2);
    assert.equal(await page.locator(".monitor-article-row").count(), 2, "company KPI must open the same primary category, not all company mentions");
    assert.equal(await page.getByRole("tab", { name: /^당사/ }).getAttribute("aria-selected"), "true");
    await page.screenshot({ path: path.join(out, `${width}-own-primary.png`), animations: "disabled" });
    result.scenarios.push({ width, total: kpis["기사"], ownPrimary: kpis["당사"], graphCounts, categories, tabs });
    // A sparse day exercises the actual home sort without relying on which 600+ candidates get ranked.
    await context.addInitScript(() => localStorage.clear());
    for (const count of [0, 2]) {
      fixtureArticles = [articles[0], ...articles.filter(row => row.category === "own").slice(0, count)];
      await page.goto(new URL("?section=overview", base).href, { waitUntil: "domcontentloaded" });
      await page.locator('.desk-priority[aria-busy="false"]').waitFor();
      await page.getByRole("combobox", { name: "우선 이슈 정렬 및 보기" }).click();
      await page.getByRole("option", { name: "당사언급순" }).click();
      await page.evaluate(() => document.fonts.ready);
      const slots = page.locator(".desk-story-grid > article");
      assert.equal(await slots.count(), 5);
      const empty = await slots.evaluateAll(nodes => nodes.filter(n => n.classList.contains("desk-story-empty")).map(row => {
        const range = document.createRange();
        range.selectNodeContents(row.querySelector(".desk-story-rank"));
        const glyph = range.getBoundingClientRect(), box = row.getBoundingClientRect();
        return { label: range.toString(), centerOffset: (glyph.top + glyph.bottom - box.top - box.bottom) / 2, links: row.querySelectorAll("a,button").length };
      }));
      assert.deepEqual(empty.map(item => item.label), ["01", "02", "03", "04", "05"].slice(count));
      assert.ok(empty.every(item => Math.abs(item.centerOffset) <= 2 && item.links === 0), JSON.stringify({ width, empty }));
      result.scenarios.push({ width, ownPriorityArticles: count, empty });
      if (count === 2) await page.locator(".desk-priority").screenshot({ path: path.join(out, `${width}-two-company-articles.png`), animations: "disabled" });
    }
    await context.close();
  }
  assert.deepEqual(result.errors, []);
  assert.deepEqual(result.writesBlocked, []);
} finally {
  await browser.close();
  await fs.writeFile(path.join(out, "summary.json"), JSON.stringify(result, null, 2));
}
console.log(JSON.stringify(result));
