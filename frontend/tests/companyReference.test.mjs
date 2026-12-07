import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { hasSubstantiveOwnEvidence, isCreditOnlyCompanyReference, stripSourceCredits } from "../src/companyReference.js";
import { isDashboardPriorityArticle } from "../src/dashboardRisk.js";
import { isCompanyRelevantMediaArticle } from "../src/mediaIssueModel.js";
import { loadOperationalData } from "../src/liveData.js";
import { monitoringCategoryKey } from "../src/monitoringPresentation.js";

const cases = JSON.parse(readFileSync(new URL("../../tests/fixtures/company_credit_references.json", import.meta.url), "utf8"));

test("verified company losses are never treated as sports sponsorship by headline keywords", () => {
  const source = readFileSync(new URL("../src/main.jsx", import.meta.url), "utf8");
  const definition = source.match(/function isOwnSponsoredSportsArticle\([^]*?\n\}/)[0];
  const classify = new Function("monitoringCategoryKey", "originalArticleHaystack", `return ${definition}`)(monitoringCategoryKey, article => [article.title, article.body].filter(Boolean).join(" "));
  const financial = JSON.parse(readFileSync(new URL("../../tests/fixtures/financial_risk_cases.json", import.meta.url), "utf8"));
  for (const sample of financial.filter(row => row.alert)) {
    assert.equal(classify({ ...sample.article, category: "당사", tone: "부정" }), false, sample.name);
  }
  assert.equal(classify({ title: "인카금융서비스 슈퍼볼링 국제오픈 개최", category: "스폰서십", tone: "중립" }), true);
});

test("frontend and backend share the editorial company-mention cases", () => {
  for (const sample of cases) assert.equal(hasSubstantiveOwnEvidence(sample.article), sample.own, sample.name);
  assert.equal(isCreditOnlyCompanyReference(cases[0].article), true);
  assert.equal(isCreditOnlyCompanyReference(cases[5].article), false);
});

test("a credit removes only the attribution, not a real company-risk sentence", () => {
  const text = stripSourceCredits(cases[8].article.body);
  assert.ok(text.includes("인카금융서비스의 모집질서 위반"));
  assert.equal(text.match(/인카금융서비스/g).length, 1);
});

test("cached credit-only flags cannot promote unrelated coverage to company priority", () => {
  const article = { ...cases[0].article, category: "기타", ownMentioned: true, title: "보장 한도 비교" };
  assert.equal(isCompanyRelevantMediaArticle(article), false);
  assert.equal(isDashboardPriorityArticle({ ...article, title: "정보 안내", body: "자료협조: 인카금융서비스" }), false);
  assert.equal(isCompanyRelevantMediaArticle({ ...cases[5].article, category: "기타" }), true);
});

test("compact credit-only classification preserves its exclusion on cache reload", () => {
  const article = { title: "보험 상품 보장 비교", category: "기타", aiContext: { ownMentioned: true, provider: "rules:source-credit-v1" } };
  assert.equal(isCreditOnlyCompanyReference(article), true);
  assert.equal(hasSubstantiveOwnEvidence(article), false);
});

test("normalized secondary coverage retains existing summary evidence without reintroducing credits", () => {
  const source = readFileSync(new URL("../src/main.jsx", import.meta.url), "utf8");
  const body = source.match(/function hasOwnArticleEvidence\(article = \{\}\) \{([\s\S]*?)\n\}/)[1];
  const hasOwnArticleEvidence = new Function("article", "isCreditOnlyCompanyReference", "hasSubstantiveOwnEvidence", "stripSourceCredits", body);
  const run = article => hasOwnArticleEvidence(article, isCreditOnlyCompanyReference, hasSubstantiveOwnEvidence, stripSourceCredits);
  assert.equal(run({ title: "GA, 연말을 이웃과 더 따뜻하게", summary: "인카금융서비스가 후원금을 기부했다.", aiContext: { ownMentioned: true } }), true);
  assert.equal(run({ title: "보험 보장 비교", summary: "인카금융서비스가 자료를 협조했다.", aiContext: { provider: "rules:source-credit-v1", ownMentioned: false } }), false);
});

test("live normalization clears credit flags but retains real company coverage", async (t) => {
  const originalWindow = globalThis.window;
  const originalStorage = globalThis.sessionStorage;
  globalThis.window = { setTimeout, clearTimeout };
  globalThis.sessionStorage = { getItem: () => null, removeItem: () => {} };
  t.after(() => { globalThis.window = originalWindow; globalThis.sessionStorage = originalStorage; });
  t.mock.method(globalThis, "fetch", async (url) => {
    if (String(url).endsWith("supabase.json")) return Response.json({ url: "https://credit-qa.invalid", anon_key: "public-test" });
    return Response.json({ ok: true, data: { articles: [
      { ...cases[0].article, article_hash: "credit", category: "other", tone: "neutral", own_mentioned: true },
      { ...cases[5].article, article_hash: "real", category: "other", tone: "neutral", own_mentioned: true },
      { ...cases[0].article, title: "보험 지급횟수 확인", article_hash: "old-own", category: "own", tone: "negative", own_mentioned: true },
    ] } });
  });
  const data = await loadOperationalData({ profile: "core" });
  assert.equal(data.articles.length, 3);
  assert.equal(data.articles.find(row => row.articleHash === "credit").aiContext.ownMentioned, false);
  assert.equal(data.articles.find(row => row.articleHash === "real").aiContext.ownMentioned, true);
  assert.equal(monitoringCategoryKey(data.articles.find(row => row.articleHash === "old-own").category), "insurance");
});
