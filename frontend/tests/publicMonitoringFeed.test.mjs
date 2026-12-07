import assert from "node:assert/strict";
import test from "node:test";
import { buildPublications, readMonitoringProjector } from "../scripts/publish-monitoring-feed.mjs";

const publishedAt = "2026-12-07T06:00:00Z";
const revision = "a".repeat(40);
const common = {
  date: "2026-12-07", pub_date: publishedAt, source: "합성일보",
  classification_reason: "synthetic internal annotation that must not be published",
};
const fixture = [
  { ...common, id: "insurer", title: "삼성생명 보험계약 보험금 지급 기준 개선", summary: "보험사의 보험계약 보험금 지급 심사 절차를 개선했다.", link: "https://news.example.test/insurance", category: "competitor", tone: "negative" },
  { ...common, id: "excluded", title: "보험상품 조사 기사", link: "https://news.example.test/excluded", category: "other", tone: "exclude" },
  { ...common, id: "manual", title: "보험 판매수수료 기준 변경", link: "https://news.example.test/manual", category: "regulation", tone: "neutral" },
  { ...common, id: "official", source: "금융감독원", title: "보험업법 개정", link: "https://official.example.test/news", category: "regulation", tone: "neutral" },
];

test("Pages projection uses the live monitoring screen's normalization, scope and exclusions", async () => {
  const { project, close } = await readMonitoringProjector();
  try {
    const output = buildPublications(project(fixture), { revision, generatedAt: publishedAt });
    const rows = output.monitoring.rows;
    assert.deepEqual(rows.map(row => row.id), ["insurer", "manual"]);
    assert.equal(rows[0].category, "insurance");
    assert.equal(rows[0].tone, "caution");
    assert.equal(rows[1].category, "policy");
    assert.equal(output.monitoring.periodStart, "2026-11-01");
    assert.equal(output.monitoring.classificationRevision, revision);
    assert.deepEqual(rows, output.headlines.rows);
    assert.doesNotMatch(JSON.stringify(output), /internal annotation|classification_reason|classification_feedback|aiContext/);

    const corrected = fixture.map(row => row.id === "manual" ? { ...row, category: "industry", tone: "caution" } : row);
    const next = buildPublications(project(corrected), { revision: "b".repeat(40), generatedAt: publishedAt }).monitoring;
    assert.equal(next.rows.find(row => row.id === "manual").category, "insurance");
    assert.equal(next.rows.find(row => row.id === "manual").tone, "caution");
  } finally {
    await close();
  }
});

test("publication is bounded, discloses taxonomy, and rejects inappropriate links", () => {
  const row = { date: "2026-12-07", publishedAt, title: "Synthetic insurance article", source: "Fixture news",
    url: "https://news.example.test/recent", category: "new-category", tone: "careful", priority: true };
  const projection = {
    categories: [{ key: "new-category", label: "Updated category" }],
    tones: [{ key: "careful", label: "Updated tone" }],
    articles: [
      { ...row, url: "javascript:void(0)" },
      { ...row, url: "https://user:pass@news.example.test/block" },
      { ...row, date: "2026-10-31" },
      ...Array.from({ length: 60 }, (_, i) => ({ ...row, id: "qa-" + i, url: row.url + "/" + i })),
    ],
  };
  const output = buildPublications(projection, { revision, generatedAt: publishedAt });
  assert.equal(output.monitoring.rows.length, 60);
  assert.equal(output.headlines.rows.length, 50);
  assert.equal(output.headlines.limited, true);
  assert.deepEqual(output.headlines.categories, projection.categories);
  assert.deepEqual(output.headlines.rows, output.monitoring.rows.slice(0, 50));
  assert.equal(output.headlines.rows[0].priority, true);
  assert.throws(() => buildPublications({ ...projection, categories: [{ key: "constructor", label: "bad" }] }, { revision, generatedAt: publishedAt }), /taxonomy/i);
  const large = buildPublications({ ...projection, articles: Array.from({ length: 60 }, (_, i) => ({
    ...row, id: "wide-" + i, url: row.url + "/" + "x".repeat(1980), title: "가".repeat(1000), summary: "나".repeat(350),
  })) }, { revision, generatedAt: publishedAt });
  assert(large.headlines.rows.length > 0 && large.headlines.rows.length < 50);
  assert(Buffer.byteLength(JSON.stringify(large.headlines) + "\n") <= 256 * 1024);
});
