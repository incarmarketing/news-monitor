import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { readFile, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const root = fileURLToPath(new URL("../", import.meta.url));
const publicData = fileURLToPath(new URL("../../public/data/", import.meta.url));
const datePattern = /^20\d{2}-(0[1-9]|1[0-2])-([012]\d|3[01])$/;
const generatedAtISO = value => new Date(value).toISOString();
const clean = (value, length) => String(value ?? "").replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, length);
const MAX_ROWS = 12000;
const MAX_BYTES = 12 * 1024 * 1024;
const HEADLINE_ROWS = 50;
const HEADLINE_MAX_BYTES = 256 * 1024;

const publicationDate = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit" });

function calendarKey(value) {
  if (!datePattern.test(value)) return "";
  const parsed = new Date(value + "T00:00:00Z");
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value ? value : "";
}

function linkValue(value) {
  const text = String(value || "");
  if (!text || text.length > 2048) return "";
  try {
    const url = new URL(text);
    return ["https:", "http:"].includes(url.protocol) && !url.username && !url.password && url.href.length <= 2048 ? url.href : "";
  } catch {
    return "";
  }
}

function publishedTimestamp(value) {
  const text = String(value || "").trim();
  if (!text) return "";
  const normalized = /^20\d{2}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/.test(text)
    ? text.replace(" ", "T") + "+09:00"
    : text;
  return Number.isFinite(Date.parse(normalized)) ? generatedAtISO(normalized) : "";
}

function validateLabels(labels) {
  if (!Array.isArray(labels) || !labels.length || labels.length > 30) throw new Error("Invalid monitoring taxonomy");
  const keys = new Set();
  return labels.map(({ key, label }) => {
    const text = clean(label, 48);
    if (!/^[a-z][a-z0-9_-]{0,31}$/.test(key) || ["all", "constructor", "prototype"].includes(key)
      || !text || keys.has(key)) throw new Error("Invalid monitoring taxonomy entry");
    keys.add(key);
    return { key, label: text };
  });
}

function boundedPublication(header, view, rows, maxRows, maxBytes) {
  const payload = { ...header, view, limited: false, rows: [] };
  let bytes = Buffer.byteLength(JSON.stringify(payload)) + 1;
  for (const row of rows) {
    const next = Buffer.byteLength(JSON.stringify(row)) + (payload.rows.length ? 1 : 0);
    if (payload.rows.length === maxRows || bytes + next > maxBytes) {
      payload.limited = true;
      break;
    }
    bytes += next;
    payload.rows.push(row);
  }
  return payload;
}

export function buildPublications(projection, { revision, generatedAt = new Date().toISOString(), sourceGeneratedAt }) {
  if (!/^[0-9a-f]{40}$/i.test(revision)) throw new Error("Missing monitoring rules revision");
  const now = new Date(generatedAt);
  const periodEnd = publicationDate.format(now);
  const [year, month] = periodEnd.split("-").map(Number);
  const periodStart = new Date(Date.UTC(year, month - 2, 1)).toISOString().slice(0, 10);
  const categories = validateLabels(projection.categories), tones = validateLabels(projection.tones);
  const categoryKeys = new Set(categories.map(item => item.key)), toneKeys = new Set(tones.map(item => item.key));
  const sorted = projection.articles.flatMap((article) => {
    const date = calendarKey(article.date), url = linkValue(article.url), title = clean(article.title, 1000);
    if (!date || date < periodStart || date > periodEnd || !url || !title) return [];
    if (!categoryKeys.has(article.category) || !toneKeys.has(article.tone)) throw new Error("Unknown article classification");
    const publishedAt = publishedTimestamp(article.publishedAt);
    const id = clean(article.id, 128) || createHash("sha256").update(url).digest("hex");
    return [{
      id, date, publishedAt, title, url, source: clean(article.source, 80), summary: clean(article.summary, 350),
      keyword: clean(article.keyword, 80), category: article.category, tone: article.tone,
        risk: ["LOW", "MEDIUM", "HIGH"].includes(article.risk) ? article.risk : "",
      priority: article.priority === true, clusterSize: Math.max(1, Math.min(10000, Math.trunc(Number(article.clusterSize) || 1))),
    }];
  }).sort((a, b) => b.date.localeCompare(a.date) || b.publishedAt.localeCompare(a.publishedAt) || a.id.localeCompare(b.id));
  const seen = new Set();
  // Use the news monitor's representative, never merge the classification of a duplicate here.
  const unique = sorted.filter(row => !seen.has(row.id) && seen.add(row.id));
  const header = { schemaVersion: 1, classificationRevision: revision, generatedAt: generatedAtISO(now),
    sourceGeneratedAt: publishedTimestamp(sourceGeneratedAt), periodStart, periodEnd, categories, tones };
  return {
    monitoring: boundedPublication(header, "monitoring", unique, MAX_ROWS, MAX_BYTES),
    headlines: boundedPublication(header, "headlines", unique, HEADLINE_ROWS, HEADLINE_MAX_BYTES),
  };
}

export async function readMonitoringProjector() {
  const server = await createServer({ root, configFile: false, appType: "custom",
    server: { middlewareMode: true, hmr: false, watch: null }, optimizeDeps: { noDiscovery: true, include: [] } });
  try {
    const { projectPublicMonitoringArticles } = await server.ssrLoadModule("/src/main.jsx");
    return { project: projectPublicMonitoringArticles, close: () => server.close() };
  } catch (error) {
    await server.close();
    throw error;
  }
}

async function publish() {
  const input = JSON.parse(await readFile(join(publicData, "articles.json"), "utf8"));
  if (!Array.isArray(input.articles)) throw new Error("Published article snapshot is invalid");
  const revision = execFileSync("git", ["rev-parse", "HEAD"], { cwd: root, encoding: "utf8" }).trim();
  const { project, close } = await readMonitoringProjector();
  try {
    const { monitoring, headlines } = buildPublications(project(input.articles), { revision, sourceGeneratedAt: input.summary?.generated_at });
    const body = JSON.stringify(monitoring) + "\n", headlineBody = JSON.stringify(headlines) + "\n";
    if (Buffer.byteLength(body) > MAX_BYTES || Buffer.byteLength(headlineBody) > HEADLINE_MAX_BYTES) {
      throw new Error("Public monitoring feed exceeds its size budget");
    }
    await writeFile(join(publicData, "dashboard-monitoring-v1.json"), body);
    await writeFile(join(publicData, "dashboard-headlines-v1.json"), headlineBody);
    console.log("Published shared monitoring classifications and headline index");
  } finally {
    await close();
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === resolve(process.argv[1])) await publish();
