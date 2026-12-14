import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { documentProblem } from "./qa-pages.mjs";

const DEFAULT_BASE_URL = "https://incarmarketing.github.io/news-monitor/";
const rawBaseUrl = process.env.LINK_QA_BASE_URL || DEFAULT_BASE_URL;
const outDir = process.env.LINK_QA_OUT || ".qa/links";
const requireNotifications = /^true|1|yes|on$/i.test(process.env.LINK_QA_REQUIRE_NOTIFICATIONS || "");

const rootUrl = normalizeRootUrl(rawBaseUrl);
const rootHost = rootUrl.host;
const rootPath = rootUrl.pathname.endsWith("/") ? rootUrl.pathname : `${rootUrl.pathname}/`;
const failures = [];
const checks = [];
const fetchRetryDelays = [1500, 3000, 6000, 10000];

function normalizeRootUrl(value) {
  const url = new URL(value);
  if (url.pathname.endsWith(".html")) {
    url.pathname = url.pathname.replace(/[^/]+$/, "");
  }
  if (!url.pathname.endsWith("/")) {
    url.pathname += "/";
  }
  url.search = "";
  url.hash = "";
  return url;
}

function siteUrl(relativePath) {
  const clean = String(relativePath || "").replace(/^\//, "");
  return new URL(clean, rootUrl).toString();
}

function cacheBust(url) {
  const parsed = new URL(url);
  parsed.searchParams.set("qa", Date.now().toString());
  return parsed.toString();
}

function pushFailure(kind, detail) {
  failures.push({ kind, ...detail });
}

function isLocalLink(value) {
  const lowered = String(value || "").toLowerCase();
  return lowered.includes("localhost") ||
    lowered.includes("127.0.0.1") ||
    lowered.includes("::1") ||
    lowered.startsWith("file:");
}

function isInternalUrl(value) {
  try {
    const parsed = new URL(value);
    return parsed.host === rootHost && parsed.pathname.startsWith(rootPath);
  } catch {
    return false;
  }
}

function normalizeLink(value, currentUrl = rootUrl.toString()) {
  return new URL(String(value || ""), currentUrl).toString();
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function fetchText(url, label, retryDelays = fetchRetryDelays, decode = body => body) {
  let lastError = null;
  for (let attempt = 0; attempt <= retryDelays.length; attempt += 1) {
    const check = { label, url, attempt: attempt + 1, status: "network_error" };
    checks.push(check);
    try {
      const response = await fetch(cacheBust(url), { redirect: "follow", signal: AbortSignal.timeout(15_000) });
      check.status = response.status;
      if (!response.ok) throw new Error(`${label} returned ${response.status}`);
      // Pages can briefly serve an empty or zero-filled file with status 200.
      const body = await response.text();
      if (!body.trim() || body.includes("\0")) {
        throw new Error(`${label} returned empty or NUL-filled content (HTTP ${response.status})`);
      }
      return decode(body);
    } catch (error) {
      lastError = error;
      check.error = error?.message || String(error);
    }
    if (attempt < retryDelays.length) {
      await sleep(retryDelays[attempt]);
    }
  }
  throw lastError || new Error(`${label} fetch failed`);
}

export function fetchJson(url, label, retryDelays) {
  return fetchText(url, label, retryDelays, JSON.parse);
}

export function fetchDocument(url, label, retryDelays) {
  const dashboard = new URL(url).pathname === rootPath + "dashboard.html";
  return fetchText(url, label, retryDelays, html => {
    const problem = documentProblem(html, dashboard);
    if (problem) throw new Error(label + " returned " + problem);
    return html;
  });
}

function notificationDateSlot(row) {
  const title = String(row.title || "");
  const link = String(row.link_url || row.link || "");
  const titleMatch = title.match(/(20\d{2}-\d{2}-\d{2})\s+(\d{2})/);
  if (titleMatch) return { date: titleMatch[1], slot: titleMatch[2] };
  const linkMatch = link.match(/\/reports\/daily\/(20\d{2}-\d{2}-\d{2})-(\d{2})\.html/);
  if (linkMatch) return { date: linkMatch[1], slot: linkMatch[2] };
  return null;
}

export function validateNotification(row, reject) {
  const id = row.id || "";
  const type = String(row.message_type || row.type || "");
  const title = String(row.title || "");
  const link = String(row.link_url || row.link || "").trim();
  if (String(row.status || "").toLowerCase() !== "success") return;
  if (!link) {
    reject("notification_link_missing", { id, type, title });
    return;
  }
  if (isLocalLink(link)) {
    reject("notification_link_local", { id, type, title, link });
    return;
  }

  let parsed;
  try {
    parsed = new URL(link);
  } catch {
    reject("notification_link_invalid", { id, type, title, link });
    return;
  }

  if (!["http:", "https:"].includes(parsed.protocol)) {
    reject("notification_link_protocol", { id, type, title, link });
    return;
  }

  if (parsed.username || parsed.password || /[\s\\]/.test(link) || !/^https?:\/\/[^/]/i.test(link)) {
    reject("notification_link_invalid", { id, type, title });
    return;
  }

  if (type.includes("daily")) {
    const slot = notificationDateSlot(row);
    if (!slot) {
      reject("daily_notification_title_missing_slot", { id, title, link });
      return;
    }
    const expectedPath = `${rootPath}reports/daily/${slot.date}-${slot.slot}.html`;
    if (parsed.host !== rootHost || parsed.pathname !== expectedPath) {
      reject("daily_notification_link_mismatch", { id, title, link, expectedPath });
    }
    return;
  }

  if (type.includes("negative")) {
    // Telegram stores the article button. Slack and legacy rows store the monitoring button.
    if (row.channel === "telegram" && type === "negative_alert" && parsed.hostname !== rootUrl.hostname) {
      if (link.length > 2048 || !parsed.hostname.includes(".") || (parsed.pathname === "/" && !parsed.search)) {
        reject("telegram_article_link_invalid", { id, type, title });
      }
      return;
    }
    if (parsed.host !== rootHost || parsed.pathname !== `${rootPath}dashboard.html`) {
      reject("negative_notification_not_dashboard", { id, title, link });
    }
    if (parsed.searchParams.get("section") !== "monitoring") {
      reject("negative_notification_missing_monitoring_section", { id, title, link });
    }
    return;
  }

  if (type.includes("ai_usage")) {
    const allowed = new Set(["aistudio.google.com", "console.groq.com"]);
    if (!allowed.has(parsed.host)) {
      reject("ai_usage_link_unexpected_host", { id, title, link });
    }
  }
}

export function collectReportUrls(data, notifications) {
  const urls = new Map();
  const reportRuns = Array.isArray(data.report_runs) ? data.report_runs : [];
  const latestReportDate = reportRuns
    .map((row) => String(row.report_date || "").slice(0, 10))
    .filter((date) => /^20\d{2}-\d{2}-\d{2}$/.test(date))
    .sort()
    .pop();
  for (const row of reportRuns) {
    const date = String(row.report_date || "").slice(0, 10);
    const slot = String(row.report_slot || "").padStart(2, "0");
    if (latestReportDate && date !== latestReportDate) continue;
    if (/^20\d{2}-\d{2}-\d{2}$/.test(date) && ["08", "13", "18"].includes(slot)) {
      urls.set(`${date}-${slot}`, siteUrl(`reports/daily/${date}-${slot}.html`));
    }
  }
  for (const row of notifications) {
    if (!String(row.message_type || row.type || "").includes("daily")) continue;
    const slot = notificationDateSlot(row);
    if (slot) {
      urls.set(`${slot.date}-${slot.slot}`, siteUrl(`reports/daily/${slot.date}-${slot.slot}.html`));
    }
  }
  return Array.from(urls.entries()).slice(0, 16);
}

export function validateReportDashboardLinks(html, reportUrl, key, reject = pushFailure) {
  if (html.includes('href="./dashboard.html"')) {
    reject("report_uses_relative_dashboard_link", { key, reportUrl });
  }
  if (html.includes("/reports/daily/dashboard.html")) {
    reject("report_uses_nested_dashboard_link", { key, reportUrl });
  }

  const hrefs = Array.from(html.matchAll(/href=(["'])(.*?)\1/gi)).map((match) => match[2]);
  const dashboardHrefs = hrefs.filter((href) => href.includes("dashboard.html"));
  if (!dashboardHrefs.length) {
    reject("report_dashboard_link_missing", { key, reportUrl });
    return;
  }

  for (const href of dashboardHrefs) {
    const resolved = normalizeLink(href, reportUrl);
    const parsed = new URL(resolved);
    if (parsed.host !== rootHost || parsed.pathname !== `${rootPath}dashboard.html`) {
      reject("report_dashboard_link_wrong_target", { key, reportUrl, href, resolved });
    }
  }
}

async function main() {
  await fs.mkdir(outDir, { recursive: true });

  const dashboardUrl = siteUrl("dashboard.html");
  await fetchDocument(dashboardUrl, "dashboard");
  await fetchDocument(siteUrl("dashboard.html?section=monitoring&query=link-qa"), "dashboard-monitoring-query");
  await fetchDocument(siteUrl("weekly.html"), "weekly-report");
  await fetchDocument(siteUrl("monthly.html"), "monthly-report");

  const data = await fetchJson(siteUrl("data/articles.json"), "dashboard-data");
  const notifications = (Array.isArray(data.notifications) ? data.notifications : []).slice(0, 50);
  if (requireNotifications && !notifications.length) {
    pushFailure("notification_history_empty", { message: "data/articles.json has no notification rows" });
  }

  for (const row of notifications) {
    validateNotification(row, pushFailure);
    const link = String(row.link_url || row.link || "").trim();
    if (link && isInternalUrl(link)) {
      const read = new URL(link).pathname.endsWith(".html") ? fetchDocument : fetchText;
      await read(link, `notification-${row.id || row.title || "link"}`);
    }
  }

  const reports = collectReportUrls(data, notifications);
  for (const [key, url] of reports) {
    const html = await fetchDocument(url, `daily-report-${key}`);
    validateReportDashboardLinks(html, url, key);
  }

  const summary = {
    baseUrl: rootUrl.toString(),
    generatedAt: new Date().toISOString(),
    notificationCount: notifications.length,
    reportCount: reports.length,
    checks,
    failures,
    status: failures.length ? "fail" : "ok",
  };
  const summaryPath = path.join(outDir, "summary.json");
  await fs.writeFile(summaryPath, JSON.stringify(summary, null, 2));

  for (const check of checks) {
    console.log(`${check.error ? "RETRY" : "OK"} ${check.label} ${check.status} ${check.url}`);
  }
  for (const failure of failures) {
    console.error(`FAIL ${failure.kind} ${JSON.stringify(failure)}`);
  }

  if (failures.length) {
    console.error(`Link QA failed. See ${summaryPath}.`);
    process.exit(1);
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((error) => {
    console.error(error);
    process.exit(1);
  });
}
