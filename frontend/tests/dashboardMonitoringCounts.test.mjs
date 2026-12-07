import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { buildDashboardCompositionRows, calculateDailyDashboardRiskIndex, classifyDashboardArticleSeries, isDashboardPriorityArticle } from "../src/dashboardRisk.js";
import { monitoringCategoryCounts } from "../src/monitoringPresentation.js";

const source = readFileSync(new URL("../src/main.jsx", import.meta.url), "utf8");
function mainFunction(name, dependencies) {
  const body = source.match(new RegExp(`function ${name}\\([^]*?\\n\\}`, "m"))?.[0];
  assert.ok(body, `${name} is present`);
  return new Function(...Object.keys(dependencies), `return ${body}`)(...Object.values(dependencies));
}

const dateKey = (row) => row.date || "";
const isOwnArticle = (row) => row.ownMentioned === true;
const momentum = mainFunction("buildDashboardMomentum", {
  rowDateKey: dateKey,
  latestArticleDate: (rows) => rows.map(dateKey).sort().at(-1),
  addDaysToDateKey: (date, days) => new Date(Date.parse(`${date}T00:00:00Z`) + days * 86400000).toISOString().slice(0, 10),
  formatDashboardChartDate: (date) => date.slice(5),
  classifyDashboardArticleSeries, calculateDailyDashboardRiskIndex, isDashboardPriorityArticle, isOwnArticle,
  issueMemberKey: (row) => row.id,
  normalizeGroupTitle: (title) => title,
  displayTone: (tone) => tone,
});

test("the full daily aggregate matches monitoring even beyond ranking and context caps", () => {
  const aliases = ["당사", "GA", "보험사", "정책/규제", "스폰서십", "기타", "제외"];
  const articles = Array.from({ length: 700 }, (_, index) => ({
    id: `row-${index}`, date: "2026-12-07", category: aliases[index % aliases.length],
    title: "보험업계 실적 발표", tone: "중립", ownMentioned: index % 11 === 0,
  }));
  const bucket = momentum(articles).at(-1);
  const counts = monitoringCategoryCounts(articles);
  assert.equal(bucket.own, counts.own);
  assert.equal(bucket.ga, counts.ga);
  assert.equal(bucket.insurance, counts.insurance);
  assert.equal(bucket.regulation, counts.policy);
  assert.equal(buildDashboardCompositionRows([bucket]).reduce((sum, row) => sum + row.value, 0), 700);

  const selectDaily = mainFunction("selectRealtimeArticlesBootstrap", {
    formatKstDateKey: () => "2026-12-07", articleDashboardDateKey: dateKey,
  });
  assert.equal(selectDaily(articles).length, 700);
  assert.deepEqual(selectDaily(articles, "2026-12-08"), []);
});

test("other-category company risk remains counted as company risk, not company primary coverage", () => {
  const bucket = momentum([
    { id: "negative", date: "2026-12-07", category: "기타", title: "인카금융서비스 관련 제재", tone: "부정", ownMentioned: true },
    { id: "caution", date: "2026-12-07", category: "정책/규제", title: "인카금융서비스 보험 수수료 점검", tone: "주의", ownMentioned: true },
  ]).at(-1);
  assert.equal(bucket.own, 0);
  assert.equal(bucket.other, 1);
  assert.equal(bucket.regulation, 1);
  assert.equal(bucket.ownNegative, 1);
  assert.equal(bucket.ownCaution, 1);
  assert.equal(bucket.riskIndex, 42);
});

test("a new date with no eligible articles does not reuse yesterday's counts", () => {
  const rows = momentum([{ id: "old", date: "2026-12-06", category: "당사", tone: "중립" }], "2026-12-07");
  assert.equal(rows.at(-1).date, "2026-12-07");
  assert.equal(rows.at(-1).own, 0);
  assert.equal(rows.at(-2).own, 1);
});

test("home KPI totals use the entire daily feed while ranking stays bounded", () => {
  const articles = Array.from({ length: 600 }, (_, index) => ({ date: "2026-12-07", ownMentioned: index >= 590, tone: index >= 598 ? "부정" : "중립" }));
  const compose = mainFunction("composeRealtimeData", {
    isOwnArticle,
    composePeriodData: (_base, rows) => ({ issues: rows, summary: { analyzed: rows.length } }),
    buildDisconnectedPeriodData: () => ({ summary: { analyzed: 0 } }),
  });
  const data = compose({}, articles, true, articles.slice(0, 240));
  assert.equal(data.summary.analyzed, 600);
  assert.equal(data.summary.ownMentions, 10);
  assert.equal(data.summary.ownNegative, 2);
  assert.equal(data.issues.length, 240);
});

test("home and monitoring apply the same feed eligibility without synchronous full-history work", () => {
  assert.match(source, /return isMonitoringFeedArticle\(article\);/);
  assert.match(source, /return isMonitoringFeedArticle\(row\) \? row : null;/);
  assert.match(source, /await mapCooperatively\(candidates/);
  assert.doesNotMatch(source, /lastNDays\(coreArticles, 8\)\.slice\(0, 500\)/);
});
