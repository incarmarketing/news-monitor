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

test("home sorts eligible coverage before the five-card limit, without changing the risk shortlist", () => {
  const distinct = mainFunction("distinctPriorityIssues", { normalizeArticleDisplay: x => x, majorIssueDedupeKey: x => x.event });
  const select = mainFunction("selectHomeIssueRows", {
    normalizeMajorIssueGroup: x => x, dashboardIssueScore: x => x.risk, articleTimeValue: x => x.published,
    issueOwnPriorityLevel: x => Number(x.own || 0), issueBundleCount: x => x.spread || 1,
    distinctPriorityIssues: distinct, promoteOwnIssueRepresentative: x => x,
  });
  const morning = Array.from({ length: 12 }, (_, i) => ({ event: String(i), risk: 80 - i, published: 910 + i }));
  const afternoon = [
    { event: "0", risk: 0, published: 1720, spread: 1 },
    { event: "pm", risk: 0, published: 1638, own: 2, spread: 21 },
    { event: "pm", risk: 0, published: 1500, own: 1, spread: 3 },
  ];
  const risk = morning.slice(0, 10), all = [...morning, ...afternoon];
  assert.deepEqual(select(risk, all, "risk"), morning.slice(0, 5));
  const latest = select(risk, all, "latest");
  assert.equal(latest.length, 5);
  assert.deepEqual(latest.slice(0, 2), afternoon.slice(0, 2));
  assert.deepEqual(select(risk, all, "own"), [afternoon[1]]);
  assert.equal(select(risk, all, "spread")[0], afternoon[1]);
  assert.deepEqual(all, [...morning, ...afternoon]);
});

test("the report normalizes only its seven plotted days without changing the daily series", () => {
  const raw = ["2026-11-22", "2026-12-01", "2026-12-06", "2026-12-07", ""].map((date, i) => ({
    id: String(i), date, title: "인카금융서비스 보험 동향", category: "기타", tone: "중립",
  }));
  const normalized = (row) => ({ ...row, category: "당사", tone: "주의", ownMentioned: true });
  const visited = [];
  const result = momentum(raw, "", row => { visited.push(row.date); return normalized(row); });
  assert.deepEqual(result, momentum(raw.map(normalized)));
  assert.deepEqual(visited, ["2026-12-01", "2026-12-06", "2026-12-07"]);
});

test("report issue selection evaluates its fallback only when no editorial items are present", () => {
  const expand = mainFunction("expandReportIssues", {
    isUsableArticle: () => true, buildRelatedArticleGroups: rows => rows, normalizeMediaIssueGroup: row => row,
    buildArticleSummaryLines: row => row.lines || [], mediaIssueScore: row => row.score, articleTimeValue: () => 0,
    selectBalancedMediaIssues: rows => rows, normalizeGroupTitle: title => title,
  });
  const rows = [{ title: "A", score: 2, lines: ["A"] }, { title: "B", score: 5, lines: ["B"] }];
  const fallback = [{ title: "C" }];
  let calls = 0;
  const buildFallback = () => { calls += 1; return fallback; };
  assert.deepEqual(expand([], rows, "monthly", buildFallback), [rows[1], rows[0]]);
  assert.equal(calls, 0);
  assert.deepEqual(expand([], [{ title: "unconfirmed" }], "monthly", buildFallback), fallback);
  assert.equal(calls, 1);
  assert.deepEqual(expand(fallback, [], "daily"), fallback);
});

test("home KPI totals use the entire daily feed while ranking stays bounded", () => {
  const articles = Array.from({ length: 600 }, (_, index) => ({ date: "2026-12-07", category: index >= 595 ? "당사" : "보험사", ownMentioned: index >= 590, tone: index >= 598 ? "부정" : "중립" }));
  const compose = mainFunction("composeRealtimeData", {
    isOwnArticle,
    monitoringCategoryCounts,
    composePeriodData: (_base, rows) => ({ issues: rows, summary: { analyzed: rows.length } }),
    buildDisconnectedPeriodData: () => ({ summary: { analyzed: 0 } }),
  });
  const data = compose({}, articles, true, articles.slice(0, 240));
  assert.equal(data.summary.analyzed, 600);
  assert.equal(data.summary.ownMentions, 10);
  assert.equal(data.summary.ownPrimary, 5);
  assert.equal(data.summary.ownNegative, 2);
  assert.equal(data.issues.length, 240);
});

test("the company KPI uses the primary category and opens the identical monitoring category", () => {
  const strip = source.match(/function DashboardKpiStrip\([^]*?\n\}/)?.[0] || "";
  assert.match(strip, /label: "당사", value: Number\(summary\.ownPrimary \|\| 0\)/);
  assert.match(strip, /className: "own", preset: \{ category: "own" \}/);
  assert.doesNotMatch(strip, /ownMentions|ownOnly|당사언급/);
  const disconnected = mainFunction("buildDisconnectedPeriodData", {});
  assert.equal(disconnected({ summary: { ownPrimary: 4, ownMentions: 7 } }).summary.ownPrimary, 0);
});

test("home and monitoring apply the same feed eligibility without synchronous full-history work", () => {
  assert.match(source, /return isMonitoringFeedArticle\(article\);/);
  assert.match(source, /return isMonitoringFeedArticle\(row\) \? row : null;/);
  assert.match(source, /await mapCooperatively\(candidates/);
  assert.doesNotMatch(source, /lastNDays\(coreArticles, 8\)\.slice\(0, 500\)/);
});

test("publisher headlines survive filtering once their Google copies are hidden", () => {
  const sourceEvidenceHaystack = row => row.title;
  const hasStrongInsuranceGaContext = mainFunction("hasStrongInsuranceGaContext", { sourceEvidenceHaystack });
  const financeNoise = mainFunction("isGeneralFinanceNoiseArticle", { sourceEvidenceHaystack, hasStrongInsuranceGaContext });
  const agencyNoise = mainFunction("isAdminAgencyNoiseArticle", { originalArticleHaystack: sourceEvidenceHaystack });
  assert.equal(agencyNoise({ title: "변액·연금·종신보험, 돈의 쓰임새로 진화 (영상+)" }), false);
  assert.equal(agencyNoise({ title: "신보, 지역기업 특별보증 확대" }), true);
  assert.equal(financeNoise({ title: "한화손보, 12월 가격 파괴 카드 꺼냈다 (영상+)" }), false);
  assert.equal(financeNoise({ title: "카드사, 연말 소비 혜택 확대" }), true);
  assert.equal(financeNoise({ title: "신용카드를 꺼내 결제하면 추가 혜택" }), true);
});
