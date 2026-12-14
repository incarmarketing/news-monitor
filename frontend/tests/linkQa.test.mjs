import assert from "node:assert/strict";
import test from "node:test";
import { collectReportUrls, fetchDocument, fetchJson, fetchText, validateNotification, validateReportDashboardLinks } from "../scripts/link-qa.mjs";

const base = "https://incarmarketing.github.io/news-monitor/";
const monitor = base + "dashboard.html?section=monitoring&tone=negative";
const article = "http://www.ttlnews.com/news/articleView.html?idxno=123";
const telegram = { status: "success", channel: "telegram", message_type: "negative_alert" };

test("Pages HTTP 200 must contain a readable body, including on retries", async t => {
  const bodies = ["", "\0".repeat(913), "<html>NEWS</html>"];
  const request = t.mock.method(globalThis, "fetch", async () => new Response(bodies.shift()));
  assert.equal(await fetchText(monitor, "dashboard", [0, 0]), "<html>NEWS</html>");
  assert.equal(request.mock.callCount(), 3);
  await assert.rejects(fetchText(monitor, "dashboard", [0]), /empty or NUL-filled/);
  assert.equal(request.mock.callCount(), 5);
});

function errors(link_url, overrides = {}) {
  const kinds = [];
  validateNotification({ ...telegram, link_url, ...overrides }, (kind) => kinds.push(kind));
  return kinds;
}

test("retry a partial report or JSON before checking its contents", async t => {
  const full = '<html><body><a href="' + monitor + '">모니터링</a></body></html>';
  const bodies = ["<html><body>report", full, '{"notifications":', '{"notifications":[]}'];
  const request = t.mock.method(globalThis, "fetch", async () => new Response(bodies.shift()));
  const report = base + "reports/daily/2026-12-14-08.html";
  const errors = [];
  validateReportDashboardLinks(await fetchDocument(report, "daily", [0]), report, "08", k => errors.push(k));
  assert.deepEqual(errors, []);
  assert.deepEqual(await fetchJson(base + "data/articles.json", "data", [0]), { notifications: [] });
  assert.equal(request.mock.callCount(), 4);
});

test("a complete report with no dashboard link is a real error, not a network retry", async t => {
  const request = t.mock.method(globalThis, "fetch", async () => new Response("<html><body>report</body></html>"));
  const report = base + "reports/daily/2026-12-14-08.html";
  const errors = [];
  validateReportDashboardLinks(await fetchDocument(report, "daily", [0]), report, "08", k => errors.push(k));
  assert.deepEqual(errors, ["report_dashboard_link_missing"]);
  assert.equal(request.mock.callCount(), 1);
});

test("Telegram negative alerts can store an HTTP or HTTPS article URL", () => {
  assert.deepEqual(errors(article), []);
  assert.deepEqual(errors("https://example.org/article"), []);
  assert.deepEqual(errors(monitor), []);
  assert.deepEqual(errors(base + "dashboard.html"), ["negative_notification_missing_monitoring_section"]);
  assert.deepEqual(errors(base + "weekly.html?section=monitoring"), ["negative_notification_not_dashboard"]);
});

test("Slack and legacy negative alerts still require the monitoring section", () => {
  for (const channel of ["slack", undefined]) {
    assert.deepEqual(errors(monitor, { channel }), []);
    assert.deepEqual(errors(article, { channel }), [
      "negative_notification_not_dashboard",
      "negative_notification_missing_monitoring_section",
    ]);
  }
});

test("Telegram does not bypass malformed, local or non-article URL checks", () => {
  for (const link of ["", "not-a-link", "http:example.org/info", "http://localhost/news",
    "http://127.0.0.1/item", "file:///tmp/article", "ftp://example.org/story",
    "https://user@example.org/story", "https://example.org/bad path", "https://example.org/",
    "https://example.org/" + "a".repeat(2048)]) {
    assert.ok(errors(link).length, link.slice(0, 55));
  }
});

test("daily links on both channels must match the published site, date and slot", () => {
  for (const channel of ["telegram", "slack"]) {
    const row = { channel, message_type: "daily_report", title: "2026-12-11 08:00" };
    const daily = base + "reports/daily/2026-12-11-08.html";
    assert.deepEqual(errors(daily, row), []);
    for (const wrong of [article, daily.replace("-08.html", "-13.html"), daily.replace("12-11", "12-10")]) {
      assert.deepEqual(errors(wrong, row), ["daily_notification_link_mismatch"]);
    }
  }
});

test("dates in article headlines do not create nonexistent daily report checks", () => {
  const rows = [
    { ...telegram, link_url: article, title: "2026-12-10 16:30" },
    { ...telegram, message_type: "daily_report", title: "2026-12-11 08:00" },
  ];
  assert.deepEqual(collectReportUrls({}, rows).map(([key]) => key), ["2026-12-11-08"]);
});
