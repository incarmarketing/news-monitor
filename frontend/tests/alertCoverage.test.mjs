import test from "node:test";
import assert from "node:assert/strict";
import { coverageSelections, parseCoverage, resolveCoverage } from "../src/alertCoverage.js";

const story = (id, title) => ({
  articleHash: id.repeat(64), link: "https://example.org/" + id,
  source: "매체" + id, title, pub_date: "2026-12-08T23:02:00+00:00",
});
const lead = story("a", "인카금융서비스, 볼링채널 투자 35억 날리고 거래액은 급증");
const second = story("b", "‘볼링’ 채널로 굴려 35억 산산조각… 인카금융서비스 ‘공모자금의 배신’");
const third = { ...story("c", "인카금융서비스, 35억 투입한 볼링채널 CB 휴지조각"), pub_date: "2026-12-07T23:02:00Z" };
const alias = { link: "https://news.google.com/rss/articles/xyz", articleHash: "d".repeat(64) };
const leads = [["alert", alias.link, alias.link]];
const saved = { ...lead, articleAliases: [alias] };

test("matches the same incident, collapses tracking links, and pins the KST dates and lead", () => {
  const rows = [third, second, saved, { ...second, link: second.link + "?utm_source=portal" },
    story("e", "인카금융서비스 대표 친인척 회사 48억 차입·공모자금 투자 손실"),
    story("f", "인카금융서비스, 부동산 투자 35억 손실"),
    { ...third, link: "javascript:void(0)" }];
  const [[key, value]] = coverageSelections({ leads, rows });
  const range = parseCoverage(value);
  assert.equal(key, "alert");
  assert.equal(range.startDate, "2026-12-08");
  assert.equal(range.endDate, "2026-12-09");
  assert.equal(range.ids.length, 3);
  const resolved = resolveCoverage(rows, range.ids);
  assert.equal(resolved.issue, saved);
  assert.deepEqual(resolved.rows.map(r => r.link), [lead.link, third.link, second.link]);
});

test("no button for unpersisted lead, duplicate-only group or unrelated incident", () => {
  assert.deepEqual(coverageSelections({ leads, rows: [second, third] }), []);
  assert.deepEqual(coverageSelections({ leads, rows: [saved, { ...saved, link: saved.link + "#top" },
    story("e", "인카금융서비스, GA 브랜드평판 1위")] }), []);
});

test("reject malformed ranges, repeated ids and arbitrary destinations", () => {
  const ids = "." + "a".repeat(32) + "." + "b".repeat(32);
  for (const value of ["https://example.org", "2026-11-01.2026-12-01" + ids,
    "2026-02-30.2026-03-02" + ids, "2026-12-10.2026-12-09" + ids,
    "2026-12-09.2026-12-10" + ids.replaceAll("b", "a")]) assert.equal(parseCoverage(value), null);
  assert.deepEqual(resolveCoverage([lead], [alias.articleHash.slice(0, 32)]).rows, []);
  assert.deepEqual(resolveCoverage([saved], [alias.articleHash.slice(0, 32)]).rows, [saved]);
});
