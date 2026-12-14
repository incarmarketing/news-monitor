import assert from "node:assert/strict";
import test from "node:test";
import { issueEventEvidence, sameIssueEvent } from "../src/issueEventModel.js";

const article = (title, extra = {}) => ({ title, date: "2026-11-24", source: "보험저널", ...extra });
const same = (a, b) => sameIssueEvent(issueEventEvidence(a), issueEventEvidence(b));

const distinct = [
  ["인카금융서비스 발 GA 제재 전운…정상영업 설계사 피해 최소화 한목소리", "독립 보험대리점 브랜드평판 11월…1위 인카금융서비스"],
  ["보험사기범 설계사 금지·GA엔 과징금…내년 3월부터 시행", "보험설계사 주도 조직적 보험사기…9억원 챙긴 일당 검거"],
  ["GA 1200%룰 시행 수수료 제도 개편 발표", "아이지넷, 3분기 별도기준 매출 2773% 성장…흑자전환 성공"],
  ["[GA 수수료 대전환①] 정착지원금 4분의 1로…1200%룰 넉 달", "[GA 수수료 대전환②] 상장 GA 실적 최대치…내년 하반기 이연 수당 부담"],
  ["인카금융서비스 전직 설계사 보험사기 등록취소 제재", "인카금융서비스, 서류 누락과 내부통제 부실 제재"],
  ["[10월 GA 생보사 실적 M/S] 한국보험금융…한화생명 15.9%로 1위 탈환", "[10월 GA 생보사 실적 M/S] 유퍼스트…한화생명 20%대 1위 탈환"],
  ["창원시축산농협, 생명보험 베스트 리더상 수상", "창녕농협, 생명보험 베스트 리더상 수상"],
  ["보험설계사 주도 조직적 보험사기…9억원 챙긴 일당 검거", "보험설계사 주도 조직적 보험사기…15억원 챙긴 일당 검거"],
  ["삼성화재, 3분기 누적 매출 9878억원 사상 최대", "한화생명, 3분기 누적 매출 9878억원 사상 최대"],
  ["인카금융서비스, 2분기 누적 매출 9878억원 사상 최대", "인카금융서비스, 3분기 누적 매출 9878억원 사상 최대"],
  ["[공시] 11월 19일, 코스닥 상장사 76개 종목 자사주 매수 신청", "[공시] 11월 16일, 코스닥 상장사 76개 종목 자사주 매수 신청"],
];
for (const [a, b] of distinct) test(`different events stay separate: ${a}`, () => {
  assert.equal(same(article(a), article(b)), false);
  assert.equal(same(article(b), article(a)), false);
});

const together = [
  ["GA 1200%룰 시행 수수료 제도 개편 발표 1", "GA 1200%룰 시행 수수료 제도 개편 발표 2"],
  ["교보생명, 지속가능성지수 생명보험 부문 17년 연속 1위", "교보생명, 17년 연속 지속가능성지수 생명보험 부문 1위"],
  ["인카금융서비스, 3분기 누적 매출 9878억원…역대 최대 실적", "인카금융서비스, 3분기 누적 매출 9878억···작년 연간 실적의 97%"],
  ["DB손해보험, 교통·환경챌린지 8기 데모데이 개최", "DB손해보험, 교통·환경챌린지 8기 데모데이 개최 - 보험저널"],
];
for (const [a, b] of together) test(`same event remains grouped: ${a}`, () => {
  assert.equal(same(article(a), article(b)), true);
  assert.equal(same(article(b), article(a)), true);
});

test("sidebar summaries and search keywords cannot supply missing headline event evidence", () => {
  const reputation = article("독립 보험대리점 브랜드평판 11월…1위 인카금융서비스");
  const sanction = article("인카금융서비스 발 GA 제재 전운…정상영업 설계사 피해 최소화 한목소리", {
    summary: reputation.title, keyword: "브랜드평판", body: reputation.title,
  });
  assert.equal(same(sanction, reputation), false);
});

test("recurring market summaries and old re-exposures do not become one new event", () => {
  const title = "[업앤다운]보험주 하락…현대해상·인카금융서비스 상승";
  assert.equal(same(article(title), article(title, { date: "2026-11-25" })), false);
  const release = "DB손해보험, 교통·환경챌린지 8기 데모데이 개최";
  assert.equal(same(article(release), article(release, { date: "2026-11-01" })), false);
});

// Shared with tests/test_issue_events.py so the report (Python) and dashboard (JS) group the same way.
import fs from "node:fs";
const fixture = JSON.parse(fs.readFileSync(new URL("../../tests/fixtures/issue_event_pairs.json", import.meta.url), "utf8"));
const dated = (title, date = fixture.default_date) => article(title, { date });
for (const [a, b] of fixture.together) test(`shared fixture keeps one report together: ${a}`, () => {
  assert.equal(same(dated(a), dated(b)), true);
  assert.equal(same(dated(b), dated(a)), true);
});
for (const [a, b] of fixture.distinct) test(`shared fixture keeps different reports apart: ${a}`, () => {
  assert.equal(same(dated(a), dated(b)), false);
  assert.equal(same(dated(b), dated(a)), false);
});
for (const [[a, da], [b, db]] of fixture.distinct_dated) test(`an announcement days later is a new report: ${b}`, () => {
  assert.equal(same(dated(a, da), dated(b, db)), false);
});
