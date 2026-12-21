import { watchRunDisplayState } from "./watchHealth.js";
import { isDeliveryNotification } from "./operationalPolling.js";
import { resolvePublisher } from "./publisherIdentity.js";
import { collapsePortalArticleAliases, indexedPublisherKey } from "./articleAliases.js";
import { validRegistryPayload } from "./mediaRegistryModel.mjs";
import { isInsurerOnlyContext } from "./articleSector.js";
import { isCreditOnlyCompanyReference } from "./companyReference.js";
import { mapCooperatively } from "./cooperativeWork.js";

const DASHBOARD_SESSION_KEY = "marketing_pr_session_v1";
const CORE_SNAPSHOT_CACHE_KEY = "incar_core_snapshot_v3";
const LEGACY_CORE_SNAPSHOT_CACHE_KEYS = ["incar_core_snapshot_v2"];
const CORE_SNAPSHOT_CACHE_MAX_AGE_MS = 24 * 60 * 60 * 1000;
const CORE_SNAPSHOT_CACHE_ARTICLE_LIMIT = 240;
let coreSnapshotCacheWriteHandle = null;
let coreSnapshotCacheWriteMode = "";

const APP_BASE_URL = import.meta.env?.BASE_URL || "/";

const SUPABASE_CONFIG_PATHS = [
  `${APP_BASE_URL}data/supabase.json`,
  `${APP_BASE_URL}supabase.json`,
  "/data/supabase.json",
  "/public/data/supabase.json",
  "/supabase.json",
];

const STATIC_DATA_PATHS = [
  "https://raw.githubusercontent.com/incarmarketing/news-monitor/main/public/data/operations.json",
  "https://raw.githubusercontent.com/incarmarketing/news-monitor/main/public/data/articles.json",
  `${APP_BASE_URL}data/articles.json`,
  "/data/articles.json",
  "/public/data/articles.json",
];

const STATIC_OPERATIONS_PATHS = [
  "https://raw.githubusercontent.com/incarmarketing/news-monitor/main/public/data/operations.json",
  `${APP_BASE_URL}data/operations.json`,
  "/data/operations.json",
  "/public/data/operations.json",
];

const STOCK_MARKET_DATA_PATHS = [
  `${APP_BASE_URL}data/stock-market.json`,
  "/data/stock-market.json",
  "/public/data/stock-market.json",
];

const ARTICLE_PAGE_SIZE = readPositiveEnvInt("VITE_NEWS_MONITOR_ARTICLE_PAGE_SIZE", 1000, 500, 2000);
const SESSION_ARTICLE_MAX_ROWS = readPositiveEnvInt("VITE_NEWS_MONITOR_SESSION_ARTICLE_MAX_ROWS", 20000, 1000, 50000);
const PUBLIC_ARTICLE_MAX_ROWS = readPositiveEnvInt("VITE_NEWS_MONITOR_PUBLIC_ARTICLE_MAX_ROWS", 12000, 1000, 50000);
const ARTICLE_LOOKBACK_DAYS = readPositiveEnvInt("VITE_NEWS_MONITOR_ARTICLE_LOOKBACK_DAYS", 90, 14, 365);
const CORE_ARTICLE_MAX_ROWS = readPositiveEnvInt("VITE_NEWS_MONITOR_CORE_ARTICLE_MAX_ROWS", 1000, 500, 5000);
const CORE_ARTICLE_LOOKBACK_DAYS = readPositiveEnvInt("VITE_NEWS_MONITOR_CORE_LOOKBACK_DAYS", 8, 3, 30);
const HISTORY_ARTICLE_MAX_ROWS = readPositiveEnvInt("VITE_NEWS_MONITOR_HISTORY_ARTICLE_MAX_ROWS", 8000, 2000, 20000);
const RANGE_ARTICLE_MAX_ROWS = 20000;
const ENGAGEMENT_ARTICLE_MAX_ROWS = readPositiveEnvInt("VITE_NEWS_MONITOR_ENGAGEMENT_ARTICLE_MAX_ROWS", 4000, 1000, 10000);
const REQUEST_TIMEOUT_MS = readPositiveEnvInt("VITE_NEWS_MONITOR_REQUEST_TIMEOUT_MS", 12000, 3000, 30000);
const NEWS_ARTICLE_SELECT = "select=article_hash,report_date,report_slot,window_label,title,link,source,keyword,summary,pub_date,pub_date_raw,score,category,tone,own_mentioned,negative_target,classification_evidence,classification_reason,classification_confidence,classification_provider,clipping_recommended,clipping_reason,risk_level,status,cluster_size";
let supabaseConfigPromise = null;
const articleDateFormatter = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit" });
const articleTimeFormatter = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false });

function readPositiveEnvInt(name, fallback, min, max) {
  const parsed = Number.parseInt(import.meta.env?.[name] || "", 10);
  if (!Number.isFinite(parsed)) return fallback;
  return Math.min(max, Math.max(min, parsed));
}

function articleLookbackStartDateKey(days = ARTICLE_LOOKBACK_DAYS) {
  const date = new Date();
  date.setDate(date.getDate() - (days - 1));
  return date.toISOString().slice(0, 10);
}

function operationalLoadOptions(options = {}, authenticated = false) {
  const profile = options.profile || "core";
  const full = profile === "full";
  const history = profile === "history";
  const engagement = profile === "engagement";
  const management = profile === "management";
  const stocks = profile === "stocks";
  const core = profile === "core";
  const maxRows = authenticated ? SESSION_ARTICLE_MAX_ROWS : PUBLIC_ARTICLE_MAX_ROWS;
  return {
    profile,
    core,
    lookbackDays: history || full
      ? ARTICLE_LOOKBACK_DAYS
      : engagement
        ? Math.min(30, ARTICLE_LOOKBACK_DAYS)
        : CORE_ARTICLE_LOOKBACK_DAYS,
    maxRows: history
      ? Math.min(maxRows, HISTORY_ARTICLE_MAX_ROWS)
      : engagement
        ? Math.min(maxRows, ENGAGEMENT_ARTICLE_MAX_ROWS)
        : full
          ? maxRows
          : CORE_ARTICLE_MAX_ROWS,
    includeStatus: core || full,
    includeArticles: core || history || engagement || full,
    includeScraps: engagement || full,
    includeManagement: management || full,
    includeGaIntel: management || full,
    includeStock: options.includeStock === true || stocks || full,
  };
}

const STOCK_LISTING_NOISE_TITLE_RE = /(?:\[?52주\]?\s*)?(?:최저가|최고가)|장중\s*(?:신저가|신고가)|강세\s*토픽|약세\s*토픽|특징주|오전\s*이슈\s*\[보험\]|\[리스트\]|MVP\s*상위|상위\s*\d+\s*선/;
const INVESTMENT_REPORT_RE = /투자의견|목표주가|목표가|증권가|리포트|애널리스트/;
const OWN_NAME_RE = /인카금융서비스|인카금융/;

function isExpired(session) {
  const expiresAt = new Date(session?.session_expires_at || "").getTime();
  return !Number.isFinite(expiresAt) || expiresAt <= Date.now();
}

export function getStoredSession() {
  try {
    const session = JSON.parse(sessionStorage.getItem(DASHBOARD_SESSION_KEY) || "null");
    if (!session?.session_token || isExpired(session)) {
      sessionStorage.removeItem(DASHBOARD_SESSION_KEY);
      return null;
    }
    return session;
  } catch {
    // Storage may be disabled by browser policy, including removeItem itself.
    try { sessionStorage.removeItem(DASHBOARD_SESSION_KEY); } catch { /* Read-only access still works. */ }
    return null;
  }
}

export function dashboardSessionLabel(session) {
  if (!session?.session_token || isExpired(session)) return "로그인 안 됨 · 조회 전용";
  const role = { admin: "관리자", editor: "편집자", viewer: "조회 전용" }[session.role] || "권한 확인 필요";
  return `${session.display_name || session.employee_no || "로그인 사용자"} · ${role}`;
}

export function saveDashboardSession(session) {
  if (session?.session_token) {
    sessionStorage.setItem(DASHBOARD_SESSION_KEY, JSON.stringify(session));
  }
}

export function loadCachedCoreSnapshot() {
  if (typeof window === "undefined") return null;
  for (const cacheKey of [CORE_SNAPSHOT_CACHE_KEY, ...LEGACY_CORE_SNAPSHOT_CACHE_KEYS]) {
    try {
      const cached = JSON.parse(window.localStorage.getItem(cacheKey) || "null");
      const cachedAt = Number(cached?.cachedAt || 0);
      if (!cachedAt || Date.now() - cachedAt > CORE_SNAPSHOT_CACHE_MAX_AGE_MS || !cached?.data) continue;
      const articles = Array.isArray(cached.data.articles)
        ? deduplicateArticles(cached.data.articles.slice(0, CORE_SNAPSHOT_CACHE_ARTICLE_LIMIT))
        : [];
      if (!articles.length) continue;
      return {
        ...cached.data,
        articles,
        notifications: (cached.data.notifications || []).filter(isDeliveryNotification),
        source: "cache",
        dataLoadWarnings: ["cached_snapshot"],
        status: "live",
        message: "최근 정상 데이터 표시 · 최신 데이터 확인 중",
        cachedAt: new Date(cachedAt).toISOString(),
        session: getStoredSession(),
      };
    } catch {
      // A malformed legacy cache should not prevent checking the next key.
    }
  }
  return null;
}

export function saveCachedCoreSnapshot(snapshot) {
  if (typeof window === "undefined" || snapshot?.status !== "live") return;
  const articles = Array.isArray(snapshot.articles)
    ? snapshot.articles.slice(0, CORE_SNAPSHOT_CACHE_ARTICLE_LIMIT)
    : [];
  if (!articles.length) return;
  const data = {
    source: "cache",
    generatedAt: snapshot.generatedAt || "",
    articlesGeneratedAt: snapshot.articlesGeneratedAt || "",
    status: "live",
    message: "최근 정상 데이터",
    articles,
    notifications: Array.isArray(snapshot.notifications) ? snapshot.notifications.slice(0, 60) : [],
    watchRuns: Array.isArray(snapshot.watchRuns) ? snapshot.watchRuns.slice(0, 40) : [],
    reportRuns: Array.isArray(snapshot.reportRuns) ? snapshot.reportRuns.slice(0, 160) : [],
    jobRuns: Array.isArray(snapshot.jobRuns) ? snapshot.jobRuns.slice(0, 120) : [],
    scraps: [],
    scrapAnalysisReports: [],
    mediaRelations: [],
    reporters: [],
    ads: [],
    aliases: [],
    keywords: [],
    riskDrafts: [],
    feedback: [],
    feedbackGeneratedAt: "",
    aiStatus: null,
    qualityChecks: null,
    stockMarket: null,
    gaIntel: null,
    session: null,
  };
  const write = () => {
    coreSnapshotCacheWriteHandle = null;
    coreSnapshotCacheWriteMode = "";
    try {
      window.localStorage.setItem(CORE_SNAPSHOT_CACHE_KEY, JSON.stringify({ cachedAt: Date.now(), data }));
    } catch {
      // A full or unavailable localStorage must never block live data rendering.
    }
  };
  if (coreSnapshotCacheWriteHandle !== null) {
    if (coreSnapshotCacheWriteMode === "idle") window.cancelIdleCallback?.(coreSnapshotCacheWriteHandle);
    else window.clearTimeout(coreSnapshotCacheWriteHandle);
  }
  if (typeof window.requestIdleCallback === "function") {
    coreSnapshotCacheWriteMode = "idle";
    coreSnapshotCacheWriteHandle = window.requestIdleCallback(write, { timeout: 3000 });
  } else {
    coreSnapshotCacheWriteMode = "timeout";
    coreSnapshotCacheWriteHandle = window.setTimeout(write, 0);
  }
}

async function fetchWithTimeout(url, options = {}, timeoutMs = REQUEST_TIMEOUT_MS, consume = response => response) {
  const controller = new AbortController();
  const upstreamSignal = options.signal;
  const abortFromUpstream = () => controller.abort(upstreamSignal?.reason);
  if (upstreamSignal?.aborted) abortFromUpstream();
  else upstreamSignal?.addEventListener?.("abort", abortFromUpstream, { once: true });
  const timeout = window.setTimeout(() => controller.abort("request_timeout"), timeoutMs);
  try {
    const response = await fetch(url, { ...options, signal: controller.signal });
    // fetch resolves on headers. Keep the deadline active while reading JSON bodies.
    return await consume(response);
  } catch (error) {
    if (controller.signal.aborted && !upstreamSignal?.aborted) {
      throw new Error("request_timeout");
    }
    throw error;
  } finally {
    window.clearTimeout(timeout);
    upstreamSignal?.removeEventListener?.("abort", abortFromUpstream);
  }
}

async function readResponseText(response) {
  return { response, text: await response.text() };
}

async function fetchJson(path, options) {
  const { response, text } = await fetchWithTimeout(path, { cache: "no-store", ...options }, REQUEST_TIMEOUT_MS, readResponseText);
  if (!response.ok) throw new Error(`request_${response.status}`);
  return text ? JSON.parse(text) : null;
}

function supabaseApiHeaders(apiKey, extraHeaders = {}) {
  const key = String(apiKey || "").trim();
  const headers = { apikey: key, ...extraHeaders };
  if (key.split(".").length === 3) {
    headers.Authorization = `Bearer ${key}`;
  }
  return headers;
}

export async function loadSupabaseConfig() {
  if (!supabaseConfigPromise) {
    supabaseConfigPromise = (async () => {
      for (const path of SUPABASE_CONFIG_PATHS) {
        try {
          const config = await fetchJson(path);
          if (config?.url && config?.anon_key) return config;
        } catch {
          // Try the next path. The Vite dev server exposes /data through vite.config.js.
        }
      }
      return null;
    })();
  }
  const config = await supabaseConfigPromise;
  if (!config) supabaseConfigPromise = null;
  return config;
}

async function dashboardApi(config, session, action, payload = {}, options = {}) {
  if (!config?.url || !config?.anon_key) throw new Error("missing_supabase_config");
  if (!session?.session_token && !options.allowAnonymous) throw new Error("missing_dashboard_session");
  const headers = supabaseApiHeaders(config.anon_key, {
    "Content-Type": "application/json",
  });
  if (session?.session_token) {
    headers["X-Dashboard-Session"] = session.session_token;
  }
  const { response, text } = await fetchWithTimeout(`${config.url.replace(/\/$/, "")}/functions/v1/dashboard-api`, {
    method: "POST",
    cache: "no-store",
    headers,
    body: JSON.stringify({ action, payload }),
  }, REQUEST_TIMEOUT_MS, readResponseText);
  let data = {};
  try {
    if (text) data = JSON.parse(text);
  } catch (error) {
    if (response.ok) throw error;
    // Proxies may return plain text or HTML instead of the API error envelope.
  }
  if (!response.ok) {
    if (response.status === 401) {
      try { sessionStorage.removeItem(DASHBOARD_SESSION_KEY); } catch { /* Keep the API error. */ }
    }
    const pieces = [
      data?.error || `dashboard_api_${response.status}`,
      data?.status ? `status_${data.status}` : "",
      data?.detail ? String(data.detail).slice(0, 220) : "",
    ].filter(Boolean);
    const error = new Error(pieces.join(" · "));
    error.status = response.status;
    const retryAfter = response.headers?.get?.("Retry-After");
    if (retryAfter) error.retryAt = /^\d+$/.test(retryAfter) ? Date.now() + Number(retryAfter) * 1000 : Date.parse(retryAfter);
    throw error;
  }
  return data;
}

async function rest(config, session, path) {
  const result = await dashboardApi(config, session, "rest", { path, method: "GET" });
  return result && Object.prototype.hasOwnProperty.call(result, "data") ? result.data : result;
}

async function publicRest(config, path) {
  if (!config?.url || !config?.anon_key) throw new Error("missing_supabase_config");
  const response = await fetchWithTimeout(`${config.url.replace(/\/$/, "")}/rest/v1/${path}`, {
    method: "GET",
    cache: "no-store",
    headers: supabaseApiHeaders(config.anon_key, {
      Accept: "application/json",
    }),
  });
  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) throw new Error(data?.message || data?.error || `supabase_public_${response.status}`);
  return data;
}

const MONITOR_KEYWORDS_EXTENDED_PATH = "monitor_keywords?select=keyword,category,subcategory,entity_type,enabled,is_search_keyword,require_article_mention,match_target,match_mode,context_terms,exclude_terms,default_tone,analysis_excluded,priority,memo&enabled=eq.true&order=category.asc,priority.asc,created_at.asc&limit=1000";
const MONITOR_KEYWORDS_BASIC_PATH = "monitor_keywords?select=keyword,category,enabled&enabled=eq.true&order=category.asc,created_at.asc&limit=1000";

async function loadMonitorKeywords(config, session) {
  try {
    return await rest(config, session, MONITOR_KEYWORDS_EXTENDED_PATH);
  } catch {
    return rest(config, session, MONITOR_KEYWORDS_BASIC_PATH);
  }
}

async function loadPublicMonitorKeywords(config) {
  try {
    return await publicRest(config, MONITOR_KEYWORDS_EXTENDED_PATH);
  } catch {
    return publicRest(config, MONITOR_KEYWORDS_BASIC_PATH);
  }
}

export async function triggerNewsCollection(payload = {}) {
  const config = await loadSupabaseConfig();
  const session = getStoredSession();
  const workflow = payload.workflow || "dashboard-refresh.yml";
  const requestPayload = {
    workflow,
    period_reports: payload.period_reports || "none",
    send_slack: payload.send_slack === true,
    force_slack_send: payload.force_slack_send === true,
    dashboard_send: payload.dashboard_send === true,
    report_slot: payload.report_slot || "auto",
    report_month: payload.report_month || "",
    source: payload.source || "dashboard_manual_refresh",
  };
  const allowAnonymous = workflow === "dashboard-refresh.yml"
    && requestPayload.period_reports === "none"
    && requestPayload.send_slack === false
    && requestPayload.force_slack_send === false
    && requestPayload.dashboard_send === false;
  return dashboardApi(config, session, "trigger_collection", requestPayload, { allowAnonymous });
}

async function writeRest(path, method, body, headers = {}) {
  const config = await loadSupabaseConfig();
  const session = getStoredSession();
  if (!config?.url || !config?.anon_key) throw new Error("missing_supabase_config");
  if (!session?.session_token) throw new Error("missing_dashboard_session");
  const result = await dashboardApi(config, session, "rest", { path, method, body, headers });
  return result && Object.prototype.hasOwnProperty.call(result, "data") ? result.data : result;
}

export async function savePressAlias(host, pressName) {
  const cleanHost = String(host || "").trim().toLowerCase().replace(/^www\./, "");
  const cleanName = String(pressName || "").trim();
  if (!cleanHost || !cleanName) throw new Error("host_and_press_required");
  if (/(^|\.)(google\.[a-z.]+|naver\.com|daum\.net|nate\.com|msn\.com|googleusercontent\.com|bing\.com|yahoo\.com)$/.test(cleanHost)) {
    throw new Error("portal_requires_article_resolution");
  }
  return writeRest(
    "press_aliases?on_conflict=host",
    "POST",
    [{ host: cleanHost, press_name: cleanName }],
    { Prefer: "resolution=merge-duplicates,return=representation" },
  );
}

export async function saveMediaRelation(media = {}) {
  const name = String(media.name || "").trim();
  if (!name) throw new Error("media_name_required");
  const body = {
    name,
    url: String(media.url || "").trim(),
    status: String(media.status || "중립").trim() || "중립",
    grade: String(media.grade || "B").trim() || "B",
    owner: String(media.owner || "").trim(),
    contact_date: media.contactDate || media.contact_date || null,
    beat: String(media.beat || "").trim(),
    lead_reporter: String(media.leadReporter || media.lead_reporter || "").trim(),
    email: String(media.email || "").trim(),
    phone: String(media.phone || "").trim(),
    memo: String(media.memo || "").trim(),
    hidden: media.hidden === true,
  };
  return writeRest(
    "media_relations?on_conflict=name",
    "POST",
    [body],
    { Prefer: "resolution=merge-duplicates,return=representation" },
  );
}

export async function saveMonitorKeyword(keyword, category = "other", options = {}) {
  const payload = typeof keyword === "object" && keyword !== null
    ? keyword
    : { keyword, category, ...options };
  const cleanKeyword = String(payload.keyword || "").trim();
  const cleanCategory = String(payload.category || "other").trim() || "other";
  if (!cleanKeyword) throw new Error("keyword_required");
  const previousKeyword = String(payload.previousKeyword || payload.previous_keyword || "").trim();
  const previousCategory = String(payload.previousCategory || payload.previous_category || "").trim();
  const body = {
    keyword: cleanKeyword,
    category: cleanCategory,
    subcategory: String(payload.subcategory || payload.subCategory || "").trim(),
    entity_type: normalizeKeywordEntityType(payload.entityType || payload.entity_type),
    enabled: payload.enabled !== false,
    is_search_keyword: payload.isSearchKeyword !== false && payload.is_search_keyword !== false,
    require_article_mention: payload.requireArticleMention === true || payload.require_article_mention === true,
    match_target: normalizeKeywordMatchTarget(payload.matchTarget || payload.match_target),
    match_mode: normalizeKeywordMatchMode(payload.matchMode || payload.match_mode),
    context_terms: normalizeTermArray(payload.contextTerms || payload.context_terms),
    exclude_terms: normalizeTermArray(payload.excludeTerms || payload.exclude_terms),
    default_tone: normalizeKeywordDefaultTone(payload.defaultTone || payload.default_tone),
    analysis_excluded: payload.analysisExcluded === true || payload.analysis_excluded === true,
    priority: normalizePriority(payload.priority),
    memo: String(payload.memo || "").trim(),
  };
  if (
    previousKeyword
    && previousCategory
    && (previousKeyword !== cleanKeyword || previousCategory !== cleanCategory)
  ) {
    const moved = await writeRest(
      `monitor_keywords?keyword=eq.${encodeURIComponent(previousKeyword)}&category=eq.${encodeURIComponent(previousCategory)}`,
      "PATCH",
      body,
      { Prefer: "return=representation" },
    );
    if (Array.isArray(moved) && moved.length) return moved;
  }
  return writeRest(
    "monitor_keywords?on_conflict=keyword,category",
    "POST",
    [body],
    { Prefer: "resolution=merge-duplicates,return=representation" },
  );
}

export async function saveClassificationFeedback(article = {}, correction = {}) {
  const title = String(article.title || "").trim();
  const articleHash = stableArticleHash(article);
  if (!title && !articleHash) throw new Error("feedback_article_required");
  const feedback = await writeRest(
    "classification_feedback",
    "POST",
    [{
      article_hash: articleHash || null,
      title,
      link: String(article.link || "").trim(),
      previous_category: String(article.category || article.category_label || "").trim(),
      previous_tone: String(article.tone || article.tone_label || "").trim(),
      corrected_category: String(correction.category || "").trim(),
      corrected_tone: String(correction.tone || "").trim(),
      reason: String(correction.reason || "").trim(),
      created_by: String(correction.createdBy || "").trim(),
    }],
    { Prefer: "return=representation" },
  );
  const patch = articlePatchFromCorrection(correction);
  let patched = false;
  let patchError = "";
  if (Object.keys(patch).length) {
    const target = articleHash
      ? `news_articles?article_hash=eq.${encodeURIComponent(articleHash)}`
      : article.link
        ? `news_articles?link=eq.${encodeURIComponent(String(article.link).trim())}`
        : "";
    if (target) {
      try {
        await writeRest(target, "PATCH", patch, { Prefer: "return=minimal" });
        patched = true;
      } catch (error) {
        patchError = error?.message || "article_patch_failed";
      }
    }
  }
  return { feedback, patched, patchError };
}

export async function saveArticleScrap(article = {}) {
  const articleHash = stableArticleHash(article) || stableArticleKey(article);
  const title = String(article.title || "").trim();
  if (!articleHash || !title) throw new Error("scrap_article_required");
  const snapshot = articleSnapshotForScrap(article, articleHash);
  return writeRest(
    "article_scraps?on_conflict=article_hash",
    "POST",
    [{
      article_hash: articleHash,
      article_snapshot: snapshot,
      created_by: "dashboard",
    }],
    { Prefer: "resolution=merge-duplicates,return=representation" },
  );
}

export async function generateScrapAnalysisWithGemini(payload = {}) {
  const config = await loadSupabaseConfig();
  if (!config?.url || !config?.anon_key) throw new Error("missing_supabase_config");
  const session = getStoredSession();
  const headers = supabaseApiHeaders(config.anon_key, {
    "Content-Type": "application/json",
  });
  if (session?.session_token) {
    headers["X-Dashboard-Session"] = session.session_token;
  }
  const response = await fetchWithTimeout(`${config.url.replace(/\/$/, "")}/functions/v1/analyze-scraps`, {
    method: "POST",
    cache: "no-store",
    headers,
    body: JSON.stringify(payload),
  });
  const text = await response.text();
  const data = text ? JSON.parse(text) : {};
  if (!response.ok) {
    throw new Error(data?.detail || data?.error || `analyze_scraps_${response.status}`);
  }
  return data;
}

export async function saveScrapAnalysisReport(payload = {}) {
  const report = payload.report && typeof payload.report === "object" ? payload.report : {};
  const articles = Array.isArray(payload.articles) ? payload.articles : [];
  const articleHashes = articles
    .map((article) => stableArticleHash(article) || stableArticleKey(article))
    .filter(Boolean);
  const title = String(report.title || payload.title || "스크랩 기사 분석 보고서").trim();
  const row = {
    title,
    prompt: String(payload.prompt || "").trim(),
    report,
    analysis: String(payload.analysis || "").trim(),
    article_count: Number(payload.articleCount || articles.length || 0),
    article_hashes: articleHashes,
    model: String(payload.model || "").trim(),
    usage: payload.usageMetadata || payload.usage || {},
    status: "completed",
    created_by: "dashboard",
  };
  try {
    const saved = await writeRest(
      "clipping_analysis_reports",
      "POST",
      [row],
      { Prefer: "return=representation" },
    );
    return normalizeClippingAnalysisReport(Array.isArray(saved) ? saved[0] : saved);
  } catch (error) {
    const fallbackHash = `clip_report_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
    const fallback = await writeRest(
      "article_scraps?on_conflict=article_hash",
      "POST",
      [{
        article_hash: fallbackHash,
        article_snapshot: {
          type: "analysis_report",
          ...row,
        },
        created_by: "dashboard",
      }],
      { Prefer: "resolution=merge-duplicates,return=representation" },
    );
    return normalizeClippingAnalysisReportFromScrap(Array.isArray(fallback) ? fallback[0] : fallback);
  }
}

export async function generatePressReleaseWithGemini(payload = {}) {
  const config = await loadSupabaseConfig();
  if (!config?.url || !config?.anon_key) throw new Error("missing_supabase_config");
  const session = getStoredSession();
  const headers = supabaseApiHeaders(config.anon_key, {
    "Content-Type": "application/json",
  });
  if (session?.session_token) {
    headers["X-Dashboard-Session"] = session.session_token;
  }
  const response = await fetchWithTimeout(`${config.url.replace(/\/$/, "")}/functions/v1/generate-press-release`, {
    method: "POST",
    cache: "no-store",
    headers,
    body: JSON.stringify(payload),
  });
  const text = await response.text();
  const data = text ? JSON.parse(text) : {};
  if (!response.ok) {
    throw new Error(data?.error || `generate_press_release_${response.status}`);
  }
  return data;
}

function stableArticleHash(article = {}) {
  const candidates = [article.article_hash, article.articleHash, article.id]
    .map((value) => String(value || "").trim())
    .filter(Boolean);
  return candidates.find((value) => /^[a-f0-9]{32,64}$/i.test(value)) || "";
}

function stableArticleKey(article = {}) {
  const raw = [
    article.link,
    article.title,
    article.source,
    article.date || article.report_date || article.pubDate,
  ].map((value) => String(value || "").trim()).filter(Boolean).join("|");
  if (!raw) return "";
  let hash = 2166136261;
  for (let i = 0; i < raw.length; i += 1) {
    hash ^= raw.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return `scrap_${(hash >>> 0).toString(16).padStart(8, "0")}`;
}

function articleSnapshotForScrap(article = {}, articleHash = "") {
  return {
    article_hash: articleHash,
    title: article.title || "",
    link: article.link || "",
    source: article.source || "",
    keyword: article.keyword || "",
    summary: article.summary || "",
    pub_date: article.pubDate || article.pub_date || article.date || "",
    report_date: article.date || article.report_date || "",
    report_slot: article.slot || article.report_slot || "",
    score: article.score || 0,
    category: article.category || article.category_label || "",
    tone: article.tone || article.tone_label || "",
    ai_context: article.aiContext || {},
    clipping_recommended: article.clippingRecommended === true,
    clipping_reason: article.clippingReason || "",
    risk_level: article.riskLevel || article.risk_level || "",
    cluster_size: article.relatedCount || article.cluster_size || article.clusterSize || 1,
  };
}

function articlePatchFromCorrection(correction = {}) {
  const category = backendCategory(correction.category);
  const tone = backendTone(correction.tone);
  const patch = {};
  if (category) patch.category = category;
  if (tone) patch.tone = tone;
  if (tone === "exclude") patch.status = "excluded_by_feedback";
  return patch;
}

function backendCategory(value) {
  const text = String(value || "").trim();
  const canonical = text.toLowerCase();
  if (!text) return "";
  if (["own", "company"].includes(canonical) || /당사|인카/.test(text)) return "own";
  if (["regulation", "policy"].includes(canonical) || /정책|규제|당국|수수료/.test(text)) return "regulation";
  if (["competitor"].includes(canonical) || /ga|보험사|경쟁사|글로벌금융|메가|설계사/i.test(text)) return "competitor";
  if (["industry", "market"].includes(canonical) || /업계|동향|시장/.test(text)) return "industry";
  if (["exclude", "noise"].includes(canonical) || /제외|노이즈/.test(text)) return "other";
  if (["other"].includes(canonical) || /기타/.test(text)) return "other";
  return "";
}

function backendTone(value) {
  const text = String(value || "").trim();
  const canonical = text.toLowerCase();
  if (!text) return "";
  if (["exclude", "noise", "excluded"].includes(canonical) || /제외|노이즈/.test(text)) return "exclude";
  if (["negative", "high"].includes(canonical) || /부정|위험|악재/.test(text)) return "negative";
  if (["caution", "medium", "warning"].includes(canonical) || /주의|경계/.test(text)) return "caution";
  if (["positive"].includes(canonical) || /긍정|호재/.test(text)) return "positive";
  if (["neutral"].includes(canonical) || /중립/.test(text)) return "neutral";
  return "";
}

export async function saveReporterProfile(reporter = {}) {
  const name = String(reporter.name || "").trim();
  const media = String(reporter.media || reporter.outlet || "").trim();
  if (!name || !media) throw new Error("reporter_required");
  const body = {
    name,
    media,
    beat: String(reporter.beat || "").trim(),
    status: String(reporter.status || "중립").trim() || "중립",
    contact_date: reporter.contactDate || reporter.contact_date || null,
    email: String(reporter.email || "").trim(),
    phone: String(reporter.phone || "").trim(),
    request: String(reporter.request || "").trim(),
    memo: String(reporter.memo || "").trim(),
  };
  const id = reporter.id && /^\d+$/.test(String(reporter.id)) ? String(reporter.id) : "";
  if (id) {
    return writeRest(
      `reporters?id=eq.${encodeURIComponent(id)}`,
      "PATCH",
      body,
      { Prefer: "return=representation" },
    );
  }
  return writeRest(
    "reporters",
    "POST",
    [body],
    { Prefer: "return=representation" },
  );
}

export async function deleteReporterProfile(id) {
  const cleanId = String(id || "").trim();
  if (!cleanId || !/^\d+$/.test(cleanId)) throw new Error("remote_reporter_id_required");
  return writeRest(
    `reporters?id=eq.${encodeURIComponent(cleanId)}`,
    "DELETE",
    null,
    { Prefer: "return=minimal" },
  );
}

async function fetchTable(config, session, table, query, pageSize = 1000, maxRows = 50000) {
  const rows = [];
  for (let offset = 0; offset < maxRows; offset += pageSize) {
    const connector = query ? "&" : "";
    const page = await rest(config, session, `${table}?${query}${connector}limit=${pageSize}&offset=${offset}`);
    if (!Array.isArray(page)) return offset === 0 ? [] : rows;
    rows.push(...page);
    if (page.length < pageSize) break;
  }
  return rows;
}

async function fetchPublicTable(config, table, query, pageSize = 1000, maxRows = 50000) {
  const rows = [];
  for (let offset = 0; offset < maxRows; offset += pageSize) {
    const connector = query ? "&" : "";
    const page = await publicRest(config, `${table}?${query}${connector}limit=${pageSize}&offset=${offset}`);
    if (!Array.isArray(page)) return offset === 0 ? [] : rows;
    rows.push(...page);
    if (page.length < pageSize) break;
  }
  return rows;
}

export async function verifyDashboardLogin(employeeNo, password) {
  const config = await loadSupabaseConfig();
  if (!config?.url || !config?.anon_key) throw new Error("missing_supabase_config");
  const session = await fetchJson(`${config.url.replace(/\/$/, "")}/rest/v1/rpc/verify_dashboard_login`, {
    method: "POST",
    headers: supabaseApiHeaders(config.anon_key, {
      "Content-Type": "application/json",
    }),
    body: JSON.stringify({ p_employee_no: employeeNo, p_password: password }),
  });
  if (session?.ok) saveDashboardSession(session);
  return session;
}

export async function loadOperationalData(options = {}) {
  const base = {
    source: "static",
    status: "loading",
    message: "누적 데이터 확인 중",
    articles: [],
    notifications: [],
    watchRuns: [],
    reportRuns: [],
    jobRuns: [],
    scraps: [],
    scrapAnalysisReports: [],
    mediaRelations: [],
    reporters: [],
    ads: [],
    aliases: [],
    keywords: [],
    riskDrafts: [],
    feedback: [],
    feedbackGeneratedAt: "",
    aiStatus: null,
    qualityChecks: null,
    stockMarket: null,
    gaIntel: null,
    session: null,
  };

  try {
    const session = getStoredSession();
    const loadOptions = operationalLoadOptions(options, Boolean(session?.session_token));
    const stockMarketPromise = loadOptions.includeStock
      ? loadStockMarketData().catch(() => null)
      : Promise.resolve(null);
    if (session?.session_token) {
      const remoteData = await loadOperationalDataFromSupabaseSession(loadOptions);
      if (remoteData?.status === "live") {
        return { ...remoteData, stockMarket: await stockMarketPromise };
      }
    }
    const publicData = await loadOperationalDataFromSupabasePublic(loadOptions);
    if (publicData?.status === "live") {
      return { ...publicData, stockMarket: await stockMarketPromise };
    }
    const stockMarket = await stockMarketPromise;
    const staticData = await loadStaticOperationalData();
    if (staticData) return { ...staticData, stockMarket: staticData.stockMarket || stockMarket };
    return { ...base, stockMarket, status: "empty", message: "누적 데이터 없음" };
  } catch (error) {
    return { ...base, status: "error", message: error?.message || "누적 데이터 연결 실패" };
  }
}

export function isRetryableArticleRead(error) {
  if (error?.status) return error.status === 408 || error.status === 429 || error.status >= 500;
  return error instanceof TypeError || error instanceof SyntaxError || error?.name === "AbortError"
    || ["request_timeout", "article_range_unavailable", "missing_supabase_config"].includes(error?.message);
}

// Retry only the idempotent page read, never an action such as collect or send.
async function readArticlePage(config, session, payload) {
  const delays = [350, 1100];
  for (let attempt = 0; ; attempt++) {
    try {
      const page = await dashboardApi(config, session, "article_range", payload, { allowAnonymous: true });
      if (!page?.ok || !Array.isArray(page.articles) || !Object.hasOwn(page, "next_offset")) {
        throw new Error("article_range_unavailable");
      }
      return page;
    } catch (error) {
      if (attempt >= delays.length || !isRetryableArticleRead(error) || globalThis.navigator?.onLine === false) throw error;
      const wait = Math.max(delays[attempt], (error.retryAt || 0) - Date.now());
      if (wait > REQUEST_TIMEOUT_MS) throw error;
      await new Promise(resolve => window.setTimeout(resolve, wait));
    }
  }
}

export async function loadArticleRange({ startDate = "", endDate = "", maxRows = HISTORY_ARTICLE_MAX_ROWS, requireComplete = false } = {}) {
  const config = await loadSupabaseConfig();
  if (!config?.url || !config?.anon_key) {
    if (requireComplete) throw new Error("missing_supabase_config");
    return [];
  }

  const start = String(startDate || "").trim();
  const end = String(endDate || "").trim();
  const safeMaxRows = Math.min(RANGE_ARTICLE_MAX_ROWS, Math.max(100, Number(maxRows || HISTORY_ARTICLE_MAX_ROWS)));
  const session = getStoredSession();
  const rows = [];
  let offset = 0;
  let hasMore = false;
  while (rows.length < safeMaxRows) {
    const page = await readArticlePage(config, session, {
      start_date: start, end_date: end,
      limit: Math.min(1000, safeMaxRows - rows.length), offset,
    });
    rows.push(...page.articles);
    hasMore = page.next_offset !== null && page.next_offset !== undefined;
    if (!hasMore) break;
    if (!Number.isInteger(page.next_offset) || page.next_offset <= offset || !page.articles.length) throw new Error("invalid_article_range_cursor");
    offset = page.next_offset;
  }
  if (requireComplete && hasMore) throw new Error("article_range_limit_reached");
  return deduplicateArticles((await mapCooperatively(rows, normalizeArticle)).filter(Boolean));
}

function mergeOperationalData(primary, fallback) {
  if (!fallback) return primary;
  const merged = { ...primary };
  const arrayFields = [
    "articles",
    "notifications",
    "watchRuns",
    "reportRuns",
    "jobRuns",
    "scraps",
    "scrapAnalysisReports",
    "mediaRelations",
    "reporters",
    "ads",
    "aliases",
    "keywords",
    "riskDrafts",
    "feedback",
  ];
  arrayFields.forEach((field) => {
    if ((!Array.isArray(merged[field]) || merged[field].length === 0) && Array.isArray(fallback[field]) && fallback[field].length) {
      merged[field] = fallback[field];
    }
  });
  if (!merged.feedbackGeneratedAt && fallback.feedbackGeneratedAt) merged.feedbackGeneratedAt = fallback.feedbackGeneratedAt;
  if (!merged.aiStatus && fallback.aiStatus) merged.aiStatus = fallback.aiStatus;
  if (!merged.qualityChecks && fallback.qualityChecks) merged.qualityChecks = fallback.qualityChecks;
  if (!merged.stockMarket && fallback.stockMarket) merged.stockMarket = fallback.stockMarket;
  if (!merged.gaIntel && fallback.gaIntel) merged.gaIntel = fallback.gaIntel;
  if (fallback.source && fallback.source !== merged.source) merged.fallbackSource = fallback.source;
  return merged;
}

export async function loadStockMarketData() {
  for (const path of STOCK_MARKET_DATA_PATHS) {
    try {
      const payload = await fetchJson(path);
      if (payload?.company || payload?.indices?.length) return normalizeStockMarket(payload);
    } catch {
      // Try the next path.
    }
  }
  return null;
}

function normalizeStockMarket(payload) {
  return {
    ...payload,
    indices: Array.isArray(payload?.indices) ? payload.indices : [],
    peerGroups: Array.isArray(payload?.peer_groups) ? payload.peer_groups : [],
    relativeTrend: Array.isArray(payload?.relative_trend) ? payload.relative_trend : [],
    dartDisclosures: normalizeDartDisclosures(payload?.dart_disclosures || payload?.dartDisclosures),
    summary: payload?.summary || {},
  };
}

function normalizeDartDisclosures(payload) {
  if (Array.isArray(payload)) {
    return { status: payload.length ? "ok" : "empty", items: payload };
  }
  return {
    ...(payload || {}),
    status: payload?.status || (Array.isArray(payload?.items) && payload.items.length ? "ok" : "empty"),
    items: Array.isArray(payload?.items) ? payload.items : [],
  };
}

function normalizeGaIntel(payload = {}) {
  return {
    ...payload,
    labels: Array.isArray(payload.labels) ? payload.labels : [],
    companies: Array.isArray(payload.companies) ? payload.companies : [],
    market: Array.isArray(payload.market) ? payload.market : [],
    revenueTracker: Array.isArray(payload.revenueTracker || payload.revenue_tracker)
      ? (payload.revenueTracker || payload.revenue_tracker)
      : [],
  };
}

function normalizeGaIntelFromTables({ companies = [], disclosureMetrics = [], revenueMetrics = [], marketMetrics = [] }) {
  if (!Array.isArray(companies) || !companies.length || !Array.isArray(disclosureMetrics) || !disclosureMetrics.length) {
    return null;
  }
  const periods = Array.from(new Set(disclosureMetrics.map((row) => row.period_label || standMmLabel(row.stand_mm)).filter(Boolean)));
  const order = new Map(periods.map((label, index) => [label, index]));
  const byCompany = new Map();
  companies.forEach((row) => {
    const name = String(row.name || "").trim();
    if (!name) return;
    byCompany.set(name, {
      name,
      short: row.short_name || name,
      displayOrder: Number(row.display_order || 999),
      plannerTrend: Array(periods.length).fill(null),
      stayTrend: Array(periods.length).fill(null),
      retention13LifeTrend: Array(periods.length).fill(null),
      retention25LifeTrend: Array(periods.length).fill(null),
      poorSalesLifeTrend: Array(periods.length).fill(null),
    });
  });
  disclosureMetrics.forEach((row) => {
    const name = String(row.company_name || "").trim();
    const label = row.period_label || standMmLabel(row.stand_mm);
    const index = order.get(label);
    if (!name || index === undefined) return;
    if (!byCompany.has(name)) {
      byCompany.set(name, {
        name,
        short: name,
        displayOrder: 999,
        plannerTrend: Array(periods.length).fill(null),
        stayTrend: Array(periods.length).fill(null),
        retention13LifeTrend: Array(periods.length).fill(null),
        retention25LifeTrend: Array(periods.length).fill(null),
        poorSalesLifeTrend: Array(periods.length).fill(null),
      });
    }
    const target = byCompany.get(name);
    target.plannerTrend[index] = numberOrNull(row.planners);
    target.stayTrend[index] = numberOrNull(row.stay_rate);
    target.retention13LifeTrend[index] = numberOrNull(row.retention_13_life);
    target.retention25LifeTrend[index] = numberOrNull(row.retention_25_life);
    target.poorSalesLifeTrend[index] = numberOrNull(row.poor_sales_life);
  });
  const companyRows = Array.from(byCompany.values()).sort((a, b) => {
    const left = Number(a.displayOrder || 999);
    const right = Number(b.displayOrder || 999);
    if (left !== right) return left - right;
    return String(a.short).localeCompare(String(b.short), "ko");
  });
  const revenueTracker = (Array.isArray(revenueMetrics) ? revenueMetrics : [])
    .map((row) => ({
      companyName: row.company_name || "",
      period: row.period_key || row.period_label || "",
      label: row.period_label || row.period_key || "",
      amount: row.amount_krw_100m,
      status: row.status || "",
      sourceLabel: row.source_label || "",
      sourceUrl: row.source_url || "",
      note: row.note || "",
    }));
  const market = (Array.isArray(marketMetrics) ? marketMetrics : []).map((row) => ({
    period: row.period_label || standMmLabel(row.stand_mm),
    standMm: row.stand_mm || "",
    companies: numberOrNull(row.companies_count),
    planners: numberOrNull(row.total_planners),
    stay: numberOrNull(row.stay_rate),
    retention13Life: numberOrNull(row.retention_13_life),
    retention25Life: numberOrNull(row.retention_25_life),
    poorSalesLife: numberOrNull(row.poor_sales_life),
  }));
  return {
    source: {
      title: "Supabase GA 업계 동향 원장",
      updatedAt: new Date().toISOString().slice(0, 10),
      note: "운영 DB에서 읽은 통합공시·매출 추적 데이터입니다.",
    },
    labels: periods,
    companyKey: "인카금융서비스",
    companies: companyRows,
    revenueTracker,
    market,
  };
}

function standMmLabel(value) {
  const text = String(value || "").trim();
  if (!/^\d{6}$/.test(text)) return text;
  const year = text.slice(0, 4);
  const month = text.slice(4, 6);
  return month === "06" ? `${year}.6` : year;
}

function numberOrNull(value) {
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

export function normalizeOperationalStatusPayload(payload = {}) {
  if (Array.isArray(payload?.warnings) && payload.warnings.some((warning) => String(warning).startsWith("articles_"))) {
    throw new Error("snapshot_articles_failed");
  }
  const data = Array.isArray(payload)
    ? payload[0] || {}
    : payload?.data && typeof payload.data === "object"
      ? payload.data
      : payload;
  return {
    generatedAt: data?.generated_at || "",
    articlesGeneratedAt: data?.articles_generated_at || "",
    articlesRefreshStatus: data?.articles_refresh_status || "",
    articles: Array.isArray(data?.articles)
      ? deduplicateArticles(data.articles.map(normalizeArticle).filter(Boolean))
      : [],
    notifications: Array.isArray(data?.notifications)
      ? data.notifications.map(normalizeNotification).filter(isDeliveryNotification)
      : [],
    watchRuns: Array.isArray(data?.watch_runs) ? data.watch_runs.map(normalizeWatchRun) : [],
    reportRuns: Array.isArray(data?.report_runs) ? data.report_runs.map(normalizeReportRun) : [],
    jobRuns: Array.isArray(data?.job_runs) ? data.job_runs.map(normalizeJobRun) : [],
  };
}

async function loadStaticOperationalStatus() {
  let operationalSnapshot = null;
  let articleSnapshot = null;
  for (const path of STATIC_OPERATIONS_PATHS) {
    try {
      const cacheBustedPath = path.startsWith("https://raw.githubusercontent.com/")
        ? `${path}?ts=${Date.now()}`
        : path;
      const snapshot = normalizeOperationalStatusPayload(await fetchJson(cacheBustedPath));
      if (!operationalSnapshot) operationalSnapshot = snapshot;
      if (snapshot.articles.length) {
        const currentTime = new Date(articleSnapshot?.articlesGeneratedAt || 0).getTime() || 0;
        const nextTime = new Date(snapshot.articlesGeneratedAt || 0).getTime() || 0;
        if (!articleSnapshot || nextTime >= currentTime) articleSnapshot = snapshot;
      }
    } catch {
      // Try the next path.
    }
  }
  if (!operationalSnapshot) return null;
  if (!articleSnapshot) return operationalSnapshot;
  return {
    ...operationalSnapshot,
    articles: articleSnapshot.articles,
    articlesGeneratedAt: articleSnapshot.articlesGeneratedAt,
    articlesRefreshStatus: articleSnapshot.articlesRefreshStatus,
  };
}

async function loadPublicOperationalStatus(config, loadOptions) {
  try {
    const snapshot = await dashboardApi(config, null, "snapshot", {
      lookback_days: loadOptions?.lookbackDays || CORE_ARTICLE_LOOKBACK_DAYS,
      max_rows: loadOptions?.maxRows || CORE_ARTICLE_MAX_ROWS,
    }, { allowAnonymous: true });
    const normalized = normalizeOperationalStatusPayload(snapshot);
    return {
      ...normalized,
      generatedAt: snapshot?.snapshot_at || normalized.generatedAt,
      source: "supabase_snapshot",
    };
  } catch {
    const fallback = await loadStaticOperationalStatus();
    return fallback ? { ...fallback, source: "static", dataLoadWarnings: ["database_unavailable"] } : null;
  }
}

async function loadStaticOperationalData() {
  for (const path of STATIC_DATA_PATHS) {
    try {
      const payload = await fetchJson(path);
      const articles = normalizeMonitoringSourceRows(payload?.articles);
      const reportRuns = Array.isArray(payload?.report_runs) ? payload.report_runs.map(normalizeReportRun) : [];
      const jobRuns = Array.isArray(payload?.job_runs) ? payload.job_runs.map(normalizeJobRun) : [];
      if (!articles.length && !reportRuns.length) continue;
      const rawScraps = Array.isArray(payload?.scraps) ? payload.scraps : [];
      const storedScrapReports = rawScraps.map(normalizeClippingAnalysisReportFromScrap).filter(Boolean);
      const directScrapReports = Array.isArray(payload?.clipping_analysis_reports)
        ? payload.clipping_analysis_reports.map(normalizeClippingAnalysisReport).filter(Boolean)
        : [];
      return {
        source: "static",
        status: "live",
        generatedAt: payload?.generated_at || "",
        articlesGeneratedAt: payload?.articles_generated_at || "",
        dataLoadWarnings: ["static_snapshot"],
        message: `누적 데이터 ${articles.length.toLocaleString("ko-KR")}건`,
        articles,
        notifications: Array.isArray(payload?.notifications) ? payload.notifications.map(normalizeNotification).filter(isDeliveryNotification) : [],
        watchRuns: Array.isArray(payload?.watch_runs) ? payload.watch_runs.map(normalizeWatchRun) : [],
        reportRuns,
        jobRuns,
        scraps: rawScraps.map(normalizeScrap).filter(Boolean),
        scrapAnalysisReports: mergeScrapAnalysisReportRows(directScrapReports, storedScrapReports),
        mediaRelations: Array.isArray(payload?.media_relations)
          ? payload.media_relations.filter((row) => !row.hidden).map(normalizeMedia)
          : [],
        reporters: Array.isArray(payload?.reporters) ? payload.reporters.map(normalizeReporter) : [],
        ads: Array.isArray(payload?.ads) ? payload.ads.map(normalizeAd) : [],
        aliases: Array.isArray(payload?.aliases) ? payload.aliases : [],
        keywords: Array.isArray(payload?.keywords) ? payload.keywords.map(normalizeKeyword).filter(Boolean) : [],
        feedback: Array.isArray(payload?.classification_feedback) ? payload.classification_feedback.map(normalizeFeedback).filter(Boolean) : [],
        feedbackGeneratedAt: payload?.classification_feedback_generated_at || "",
        aiStatus: payload?.ai_status || null,
        qualityChecks: payload?.quality_checks || null,
        stockMarket: payload?.stock_market ? normalizeStockMarket(payload.stock_market) : null,
        gaIntel: payload?.ga_competitor ? normalizeGaIntel(payload.ga_competitor) : null,
        session: null,
      };
    } catch {
      // Try the next path.
    }
  }
  return null;
}

function normalizeCoreSnapshotResponse(snapshot, base, session) {
  normalizeOperationalStatusPayload(snapshot);
  const payload = snapshot?.data && typeof snapshot.data === "object" ? snapshot.data : {};
  const warnings = Array.isArray(snapshot?.warnings) ? snapshot.warnings : [];
  const articles = normalizeMonitoringSourceRows(payload.articles);

  return {
    scraps: [],
    scrapAnalysisReports: [],
    mediaRelations: [],
    reporters: [],
    ads: [],
    aliases: [],
    keywords: [],
    riskDrafts: [],
    feedback: [],
    feedbackGeneratedAt: "",
    aiStatus: null,
    qualityChecks: null,
    gaIntel: null,
    ...base,
    source: "supabase",
    status: "live",
    message: warnings.length ? `운영 DB 연결 · 일부 원장 확인 필요 ${warnings.length}건` : "운영 DB 연결",
    articles,
    notifications: Array.isArray(payload.notifications)
      ? payload.notifications.map(normalizeNotification).filter(isDeliveryNotification)
      : [],
    watchRuns: Array.isArray(payload.watch_runs) ? payload.watch_runs.map(normalizeWatchRun) : [],
    reportRuns: Array.isArray(payload.report_runs) ? payload.report_runs.map(normalizeReportRun) : [],
    jobRuns: Array.isArray(payload.job_runs) ? payload.job_runs.map(normalizeJobRun) : [],
    dataLoadWarnings: warnings,
    generatedAt: snapshot?.snapshot_at || "",
    snapshotAt: snapshot?.snapshot_at || new Date().toISOString(),
    session,
  };
}

async function loadOperationalDataFromSupabaseSession(loadOptions = operationalLoadOptions({ profile: "full" }, true)) {
  const base = {
    source: "sample",
    status: "sample",
    message: "샘플 데이터",
    articles: [],
    notifications: [],
    watchRuns: [],
    reportRuns: [],
    jobRuns: [],
    scraps: [],
    scrapAnalysisReports: [],
    mediaRelations: [],
    reporters: [],
    ads: [],
    aliases: [],
    keywords: [],
    feedback: [],
    feedbackGeneratedAt: "",
    aiStatus: null,
    qualityChecks: null,
    gaIntel: null,
    session: getStoredSession(),
  };

  try {
    const config = await loadSupabaseConfig();
    const session = getStoredSession();
    if (!config?.url || !config?.anon_key) {
      return { ...base, message: "Supabase 설정 대기" };
    }
    if (!session?.session_token) {
      return { ...base, message: "운영 로그인 필요" };
    }

    if (loadOptions.core) {
      try {
        const snapshot = await dashboardApi(config, session, "snapshot", {
          lookback_days: loadOptions.lookbackDays,
          max_rows: loadOptions.maxRows,
        });
        return normalizeCoreSnapshotResponse(snapshot, base, session);
      } catch {
        // Keep legacy requests as a deploy-order and transient-error fallback.
      }
    }

    const articlesRequest = loadOptions.includeArticles
      ? fetchTable(
          config,
          session,
          "news_articles",
          [
            NEWS_ARTICLE_SELECT,
            "raw->>_duplicate_of=is.null",
            `report_date=gte.${articleLookbackStartDateKey(loadOptions.lookbackDays)}`,
            "order=report_date.desc,score.desc",
          ].join("&"),
          ARTICLE_PAGE_SIZE,
          loadOptions.maxRows,
        )
      : Promise.resolve([]);
    const optional = (enabled, request) => enabled ? request() : Promise.resolve([]);
    const optionalRequests = {
      notifications: optional(loadOptions.includeStatus, () => rest(
        config,
        session,
        "notification_sends?select=id,sent_at,channel,message_type,dedupe_key,title,body,link_url,status,error,created_at&order=sent_at.desc&limit=120",
      )),
      watchRuns: optional(loadOptions.includeStatus, () => rest(
        config,
        session,
        "negative_watch_runs?select=run_key,scanned_at,minutes_back,scanned_count,negative_count,new_negative_count,status,message&order=scanned_at.desc&limit=20",
      )),
      reportRuns: optional(loadOptions.includeStatus, () => rest(
        config,
        session,
        "report_runs?select=run_key,report_date,report_slot,timestamp,window_label,risk_level,metrics&order=report_date.desc,report_slot.desc&limit=500",
      )),
      jobRuns: optional(loadOptions.includeStatus, () => rest(
        config,
        session,
        "job_runs?select=run_key,job_type,report_date,report_slot,workflow,status,started_at,finished_at,last_seen_at,error,details,created_at,updated_at&job_type=in.(daily_report,period_report,weekly_report,monthly_report)&order=started_at.desc,created_at.desc&limit=200",
      ).catch(() => [])),
      scraps: optional(loadOptions.includeScraps, () => rest(
        config,
        session,
        "article_scraps?select=article_hash,article_snapshot,created_at&order=created_at.desc&limit=100",
      )),
      scrapAnalysisReports: optional(loadOptions.includeScraps, () => rest(
        config,
        session,
        "clipping_analysis_reports?select=id,title,prompt,report,analysis,article_count,article_hashes,model,usage,status,created_by,created_at,updated_at&order=created_at.desc&limit=50",
      )),
      mediaRelations: optional(loadOptions.includeManagement, () => rest(config, session, "media_relations?select=name,url,status,grade,owner,contact_date,beat,lead_reporter,email,phone,memo,hidden&order=name.asc")),
      reporters: optional(loadOptions.includeManagement, () => rest(config, session, "reporters?select=id,name,media,beat,status,contact_date,email,phone,request,memo,updated_at&order=updated_at.desc&limit=500")),
      ads: optional(loadOptions.includeManagement, () => rest(config, session, "ad_spends?select=id,media,spend_month,amount,spend_type,memo,updated_at&order=spend_month.desc,updated_at.desc&limit=500")),
      aliases: optional(loadOptions.includeManagement, () => rest(config, session, "press_aliases?select=host,press_name&order=press_name.asc,host.asc&limit=1000")),
      keywords: optional(loadOptions.includeManagement, () => loadMonitorKeywords(config, session)),
      riskDrafts: optional(loadOptions.includeManagement, () => rest(config, session, "risk_response_drafts?select=id,article_hash,draft_type,title,link,source,tone,risk_level,issue,draft,status,model,context,created_by,created_at,updated_at&order=created_at.desc&limit=200")),
      feedback: optional(loadOptions.includeManagement, () => rest(config, session, "classification_feedback?select=id,article_hash,title,link,previous_category,previous_tone,corrected_category,corrected_tone,reason,created_by,created_at&order=created_at.desc&limit=500")),
      gaCompanies: optional(loadOptions.includeGaIntel, () => rest(config, session, "ga_companies?select=name,short_name,display_order,active&active=eq.true&order=display_order.asc,name.asc&limit=200")),
      gaDisclosureMetrics: optional(loadOptions.includeGaIntel, () => rest(config, session, "ga_disclosure_metrics?select=company_name,stand_mm,period_label,planners,stay_rate,retention_13_life,retention_25_life,poor_sales_life,source_url,collected_at&order=stand_mm.asc,company_name.asc&limit=5000")),
      gaRevenueMetrics: optional(loadOptions.includeGaIntel, () => rest(config, session, "ga_revenue_metrics?select=company_name,period_key,period_label,amount_krw_100m,status,source_label,source_url,note,confirmed_at&order=period_key.asc&limit=500")),
      gaMarketMetrics: optional(loadOptions.includeGaIntel, () => rest(config, session, "ga_market_metrics?select=stand_mm,period_label,companies_count,total_planners,stay_rate,retention_13_life,retention_25_life,poor_sales_life,collected_at&order=stand_mm.asc&limit=500")),
    };
    const [articlesEntry, ...optionalEntries] = await Promise.allSettled([
      articlesRequest,
      ...Object.entries(optionalRequests).map(async ([key, promise]) => [key, await promise]),
    ]);
    const articles = articlesEntry.status === "fulfilled" ? articlesEntry.value : [];
    const optionalData = {};
    const optionalErrors = [];
    if (articlesEntry.status === "rejected") {
      optionalErrors.push(articlesEntry.reason?.message || "article_load_failed");
    }
    optionalEntries.forEach((entry) => {
      if (entry.status === "fulfilled") {
        optionalData[entry.value[0]] = entry.value[1];
      } else {
        optionalErrors.push(entry.reason?.message || "optional_load_failed");
      }
    });
    const {
      notifications = [],
      watchRuns = [],
      reportRuns = [],
      jobRuns = [],
      scraps = [],
      scrapAnalysisReports = [],
      mediaRelations = [],
      reporters = [],
      ads = [],
      aliases = [],
      keywords = [],
      riskDrafts = [],
      feedback = [],
      gaCompanies = [],
      gaDisclosureMetrics = [],
      gaRevenueMetrics = [],
      gaMarketMetrics = [],
    } = optionalData;
    const message = optionalErrors.length
      ? `운영 DB 연결 · 일부 원장 확인 필요 ${optionalErrors.length}건`
      : "운영 DB 연결";

    const rawScraps = Array.isArray(scraps) ? scraps : [];
    const storedScrapReports = rawScraps.map(normalizeClippingAnalysisReportFromScrap).filter(Boolean);
    const directScrapReports = Array.isArray(scrapAnalysisReports)
      ? scrapAnalysisReports.map(normalizeClippingAnalysisReport).filter(Boolean)
      : [];

    return {
      source: "supabase",
      status: "live",
      message,
      articles: Array.isArray(articles) ? deduplicateArticles(articles.map(normalizeArticle).filter(Boolean)) : [],
      notifications: Array.isArray(notifications) ? notifications.map(normalizeNotification).filter(isDeliveryNotification) : [],
      watchRuns: Array.isArray(watchRuns) ? watchRuns.map(normalizeWatchRun) : [],
      reportRuns: Array.isArray(reportRuns) ? reportRuns.map(normalizeReportRun) : [],
      jobRuns: Array.isArray(jobRuns) ? jobRuns.map(normalizeJobRun) : [],
      scraps: rawScraps.map(normalizeScrap).filter(Boolean),
      scrapAnalysisReports: mergeScrapAnalysisReportRows(directScrapReports, storedScrapReports),
      mediaRelations: Array.isArray(mediaRelations) ? mediaRelations.filter((row) => !row.hidden).map(normalizeMedia) : [],
      reporters: Array.isArray(reporters) ? reporters.map(normalizeReporter) : [],
      ads: Array.isArray(ads) ? ads.map(normalizeAd) : [],
      aliases: Array.isArray(aliases) ? aliases : [],
      keywords: Array.isArray(keywords) ? keywords.map(normalizeKeyword).filter(Boolean) : [],
      riskDrafts: Array.isArray(riskDrafts) ? riskDrafts.map(normalizeRiskDraft).filter(Boolean) : [],
      feedback: Array.isArray(feedback) ? feedback.map(normalizeFeedback).filter(Boolean) : [],
      feedbackGeneratedAt: new Date().toISOString(),
      dataLoadWarnings: optionalErrors,
      aiStatus: null,
      qualityChecks: null,
      gaIntel: normalizeGaIntelFromTables({
        companies: gaCompanies,
        disclosureMetrics: gaDisclosureMetrics,
        revenueMetrics: gaRevenueMetrics,
        marketMetrics: gaMarketMetrics,
      }),
      session,
    };
  } catch (error) {
    return { ...base, status: "error", message: error?.message || "운영 데이터 연결 실패" };
  }
}

async function loadOperationalDataFromSupabasePublic(loadOptions = operationalLoadOptions({ profile: "full" }, false)) {
  const config = await loadSupabaseConfig();
  if (!config?.url || !config?.anon_key) return null;

  try {
    const operationalStatusPromise = loadOptions.includeStatus
      ? loadPublicOperationalStatus(config, loadOptions)
      : Promise.resolve(null);
    const articlesRequest = loadOptions.includeArticles
      ? operationalStatusPromise.then((snapshot) => {
          if (Array.isArray(snapshot?.articles) && (snapshot.articles.length || snapshot.source === "supabase_snapshot")) return snapshot.articles;
          return fetchPublicTable(
            config,
            "news_articles",
            [
              NEWS_ARTICLE_SELECT,
              "raw->>_duplicate_of=is.null",
              `report_date=gte.${articleLookbackStartDateKey(loadOptions.lookbackDays)}`,
              "order=report_date.desc,score.desc",
            ].join("&"),
            ARTICLE_PAGE_SIZE,
            loadOptions.maxRows,
          );
        })
      : Promise.resolve([]);
    const optional = (enabled, request) => enabled ? request() : Promise.resolve([]);
    const optionalRequests = {
      operationalStatus: operationalStatusPromise,
      mediaRelations: optional(loadOptions.includeManagement, () => publicRest(config, "media_relations?select=name,url,status,grade,owner,contact_date,beat,lead_reporter,email,phone,memo,hidden&order=name.asc")),
      aliases: optional(loadOptions.includeManagement, () => publicRest(config, "press_aliases?select=host,press_name&order=press_name.asc,host.asc&limit=1000")),
      keywords: optional(loadOptions.includeManagement, () => loadPublicMonitorKeywords(config)),
    };
    const [articlesEntry, ...optionalEntries] = await Promise.allSettled([
      articlesRequest,
      ...Object.entries(optionalRequests).map(async ([key, promise]) => [key, await promise]),
    ]);
    const articles = articlesEntry.status === "fulfilled" ? articlesEntry.value : [];
    const optionalData = {};
    optionalEntries.forEach((entry) => {
      if (entry.status === "fulfilled") optionalData[entry.value[0]] = entry.value[1];
    });
    const directArticles = Array.isArray(articles)
      ? deduplicateArticles(articles.map(normalizeArticle).filter(Boolean))
      : [];
    const operationalStatus = optionalData.operationalStatus || {};
    const normalizedArticles = directArticles.length
      ? directArticles
      : Array.isArray(operationalStatus.articles)
        ? operationalStatus.articles
        : [];
    if (!normalizedArticles.length && !Array.isArray(operationalStatus.reportRuns)) return null;
    return {
      source: operationalStatus.source === "static" ? "static" : "supabase",
      status: "live",
      generatedAt: operationalStatus.generatedAt || "",
      articlesGeneratedAt: operationalStatus.articlesGeneratedAt || "",
      dataLoadWarnings: operationalStatus.dataLoadWarnings || [],
      message: operationalStatus.source === "static"
        ? `운영 DB 연결 실패 · 저장본 기사 ${normalizedArticles.length.toLocaleString("ko-KR")}건`
        : directArticles.length
        ? `운영 DB 연결 · 기사 ${normalizedArticles.length.toLocaleString("ko-KR")}건`
        : `운영 스냅샷 연결 · 기사 ${normalizedArticles.length.toLocaleString("ko-KR")}건`,
      articles: normalizedArticles,
      notifications: Array.isArray(operationalStatus.notifications) ? operationalStatus.notifications : [],
      watchRuns: Array.isArray(operationalStatus.watchRuns) ? operationalStatus.watchRuns : [],
      reportRuns: Array.isArray(operationalStatus.reportRuns) ? operationalStatus.reportRuns : [],
      jobRuns: Array.isArray(operationalStatus.jobRuns) ? operationalStatus.jobRuns : [],
      scraps: [],
      scrapAnalysisReports: [],
      mediaRelations: Array.isArray(optionalData.mediaRelations)
        ? optionalData.mediaRelations.filter((row) => !row.hidden).map(normalizeMedia)
        : [],
      reporters: [],
      ads: [],
      aliases: Array.isArray(optionalData.aliases) ? optionalData.aliases : [],
      keywords: Array.isArray(optionalData.keywords) ? optionalData.keywords.map(normalizeKeyword).filter(Boolean) : [],
      feedback: [],
      feedbackGeneratedAt: "",
      aiStatus: null,
      qualityChecks: null,
      gaIntel: null,
      session: null,
    };
  } catch {
    return null;
  }
}

export async function generateRiskResponseWithGemini(payload = {}) {
  const config = await loadSupabaseConfig();
  if (!config?.url || !config?.anon_key) throw new Error("missing_supabase_config");
  const session = getStoredSession();
  const headers = supabaseApiHeaders(config.anon_key, {
    "Content-Type": "application/json",
  });
  if (session?.session_token) {
    headers["X-Dashboard-Session"] = session.session_token;
  }
  const response = await fetchWithTimeout(`${config.url.replace(/\/$/, "")}/functions/v1/generate-risk-response`, {
    method: "POST",
    cache: "no-store",
    headers,
    body: JSON.stringify(payload),
  });
  const text = await response.text();
  const data = text ? JSON.parse(text) : {};
  if (!response.ok) {
    throw new Error(data?.error || `generate_risk_response_${response.status}`);
  }
  return data;
}

function normalizeKeyword(row) {
  const keyword = typeof row === "string" ? row : row?.keyword;
  if (!keyword) return null;
  const category = row?.category || "other";
  const hasRequireFlag = row?.requireArticleMention !== undefined || row?.require_article_mention !== undefined;
  const hasSearchFlag = row?.isSearchKeyword !== undefined || row?.is_search_keyword !== undefined;
  const hasExcludeFlag = row?.analysisExcluded !== undefined || row?.analysis_excluded !== undefined;
  return {
    keyword: String(keyword).trim(),
    category,
    subcategory: String(row?.subcategory || row?.subCategory || "").trim(),
    entityType: normalizeKeywordEntityType(row?.entity_type || row?.entityType || (category === "own" || category === "competitor" ? "organization" : category === "exclude" ? "noise" : "keyword")),
    enabled: row?.enabled !== false,
    isSearchKeyword: hasSearchFlag ? row?.is_search_keyword !== false && row?.isSearchKeyword !== false : category !== "exclude",
    requireArticleMention: hasRequireFlag ? row?.require_article_mention === true || row?.requireArticleMention === true : category === "own" || category === "competitor",
    matchTarget: normalizeKeywordMatchTarget(row?.match_target || row?.matchTarget),
    matchMode: normalizeKeywordMatchMode(row?.match_mode || row?.matchMode),
    contextTerms: normalizeTermArray(row?.context_terms || row?.contextTerms),
    excludeTerms: normalizeTermArray(row?.exclude_terms || row?.excludeTerms),
    defaultTone: normalizeKeywordDefaultTone(row?.default_tone || row?.defaultTone || (category === "regulation" ? "caution" : category === "exclude" ? "exclude" : "neutral")),
    analysisExcluded: hasExcludeFlag ? row?.analysis_excluded === true || row?.analysisExcluded === true : category === "exclude",
    priority: normalizePriority(row?.priority),
    memo: String(row?.memo || "").trim(),
  };
}

function normalizeKeywordEntityType(value) {
  const item = String(value || "keyword").trim();
  return ["keyword", "organization", "person", "location", "topic", "noise"].includes(item) ? item : "keyword";
}

function normalizeKeywordMatchTarget(value) {
  const item = String(value || "title_summary").trim();
  return ["title_summary", "title_only", "summary_only", "source", "keyword", "all"].includes(item) ? item : "title_summary";
}

function normalizeKeywordMatchMode(value) {
  const mode = String(value || "keyword").trim();
  return ["keyword", "context", "strict", "exact"].includes(mode) ? mode : "keyword";
}

function normalizeKeywordDefaultTone(value) {
  const item = String(value || "neutral").trim();
  return ["positive", "neutral", "caution", "negative", "exclude"].includes(item) ? item : "neutral";
}

function normalizeTermArray(value) {
  const items = Array.isArray(value)
    ? value
    : String(value || "").split(/[,|\n]/);
  return items.map((item) => String(item || "").trim()).filter(Boolean);
}

function normalizePriority(value) {
  const priority = Number(value);
  return Number.isFinite(priority) ? Math.max(1, Math.min(999, Math.round(priority))) : 100;
}

function normalizeRiskDraft(row) {
  if (!row?.draft || !row?.title) return null;
  return {
    id: row.id || `${row.article_hash || row.link || row.title}-${row.draft_type}`,
    articleHash: row.article_hash || "",
    draftType: row.draft_type || "press",
    title: row.title || "",
    link: row.link || "",
    source: row.source || "",
    tone: normalizeTone(row.tone) || "부정",
    riskLevel: String(row.risk_level || "").toUpperCase(),
    issue: row.issue || "",
    draft: row.draft || "",
    status: row.status || "draft",
    model: row.model || "",
    context: row.context || {},
    createdBy: row.created_by || "",
    createdAt: row.created_at || "",
    updatedAt: row.updated_at || "",
    date: formatArticleDate(row.created_at) || String(row.created_at || "").slice(0, 10),
    time: formatTime(row.created_at),
  };
}

function normalizeClippingAnalysisReport(row) {
  if (!row?.report && !row?.analysis && !row?.title) return null;
  const report = row.report && typeof row.report === "object" ? row.report : {};
  const createdAt = row.created_at || row.createdAt || "";
  return {
    id: row.id || `${createdAt}-${row.title || "clipping"}`,
    title: row.title || report.title || "스크랩 기사 분석 보고서",
    prompt: row.prompt || "",
    report,
    analysis: row.analysis || "",
    articleCount: Number(row.article_count || row.articleCount || 0),
    articleHashes: Array.isArray(row.article_hashes) ? row.article_hashes : [],
    model: row.model || "",
    usage: row.usage || {},
    status: row.status || "completed",
    createdBy: row.created_by || "",
    createdAt,
    updatedAt: row.updated_at || "",
    date: formatArticleDate(createdAt) || String(createdAt || "").slice(0, 10),
    time: formatTime(createdAt),
  };
}

function normalizeClippingAnalysisReportFromScrap(row) {
  const snapshot = row?.article_snapshot || {};
  if (snapshot.type !== "analysis_report") return null;
  return normalizeClippingAnalysisReport({
    id: row.article_hash || snapshot.id,
    title: snapshot.title,
    prompt: snapshot.prompt,
    report: snapshot.report,
    analysis: snapshot.analysis,
    article_count: snapshot.article_count,
    article_hashes: snapshot.article_hashes,
    model: snapshot.model,
    usage: snapshot.usage,
    status: snapshot.status,
    created_by: row.created_by || snapshot.created_by,
    created_at: row.created_at || snapshot.created_at,
    updated_at: row.updated_at || snapshot.updated_at,
  });
}

function mergeScrapAnalysisReportRows(...groups) {
  const map = new Map();
  groups.flat().filter(Boolean).forEach((row) => {
    const key = String(row.id || `${row.createdAt}-${row.title}`).trim();
    if (key) map.set(key, row);
  });
  return Array.from(map.values()).sort((a, b) => String(b.createdAt || "").localeCompare(String(a.createdAt || "")));
}

function normalizeFeedback(row) {
  if (!row?.title && !row?.article_hash && !row?.link) return null;
  return {
    id: row.id || `${row.article_hash || row.link || row.title}-${row.created_at || ""}`,
    articleHash: row.article_hash || "",
    title: row.title || "",
    link: row.link || "",
    previousCategory: row.previous_category || "",
    previousTone: row.previous_tone || "",
    correctedCategory: row.corrected_category || "",
    correctedTone: row.corrected_tone || "",
    reason: feedbackReasonLabel(row.reason),
    createdBy: row.created_by || "",
    createdAt: row.created_at || "",
    date: formatArticleDate(row.created_at) || String(row.created_at || "").slice(0, 10),
    time: formatTime(row.created_at),
  };
}

function feedbackReasonLabel(value) {
  const text = String(value || "").trim();
  if (!text) return "";
  return {
    dashboard_manual_correction: "수동 분류 수정",
  }[text] || text;
}

function normalizeScrap(row) {
  const snapshot = row?.article_snapshot || {};
  if (snapshot.type === "analysis_report") return null;
  const article = normalizeArticle({
    ...snapshot,
    article_hash: row?.article_hash || snapshot.article_hash || snapshot.id,
  });
  if (!article) return null;
  return {
    ...article,
    scrapedAt: row?.created_at ? String(row.created_at).slice(0, 10) : "",
  };
}

export function normalizeMonitoringSourceRows(rows) {
  return Array.isArray(rows) ? deduplicateArticles(rows.map(normalizeArticle).filter(Boolean)) : [];
}

function isPublisherFeedPath(value) {
  if (!value || !/feed|%/i.test(value)) return false;
  try {
    return /^\/+(?:ko\/|en\/)?feeds?(?:\/|$)/i.test(decodeURIComponent(new URL(value).pathname));
  } catch {
    return false;
  }
}

function normalizeArticle(row) {
  if (!row?.title || row.status === "excluded_feed") return null;
  if (isPublisherFeedPath(row.link || row.url) ||
      isPublisherFeedPath(row._original_url || row.original_url || row.raw?._original_url || row.raw?.original_url)) return null;
  if (isStockListingNoise(row)) return null;
  const publicationSource = row.pub_date || row.pub_date_raw || row.pubDate || row.published_at || row.published_date || "";
  const dateSource = publicationSource || row.date || row.report_date || "";
  const showTime = shouldShowArticleTime(row, publicationSource || row.date || row.report_date);
  const aiContext = normalizeAiContext(row);
  // Keep source-role exclusions out of live aggregates, just like static builds.
  if (aiContext.provider === "rules:source-role-v1" && aiContext.category === "other") return null;
  const storedCategory = normalizeCategory(aiContext.category || row.category_label || row.category);
  const category = storedCategory === "GA" && isInsurerOnlyContext(row) ? "보험사" : storedCategory;
  const tone = normalizeArticleTone(row, category, aiContext);
  return {
    id: row.article_hash || row.id || row.link || row.title,
    articleHash: row.article_hash || row.articleHash || "",
    _feedback_applied: Boolean(row._feedback_applied || row.raw?._feedback_applied),
    articleAliases: [row.articleAliases, row.raw?.articleAliases, row.raw?._article_aliases].find(Array.isArray) || [],
    date: formatArticleDate(dateSource) || String(row.report_date || row.date || "").slice(0, 10),
    reportDate: String(row.report_date || row.date || "").slice(0, 10),
    time: showTime ? formatTime(publicationSource || row.date || row.report_date) : "",
    pubDate: publicationSource || "",
    slot: row.report_slot || row.slot || row.window_label || row.window || "",
    reportSlot: row.report_slot || row.slot || "",
    source: resolvePublisher(row),
    title: row.title,
    link: row.link || "#",
    keyword: row.keyword || "",
    summary: row.summary || "",
    issueSummary: row.issue_summary || row.issueSummary || "",
    category,
    tone,
    aiContext,
    clippingRecommended: Boolean(aiContext.clippingRecommended),
    clippingReason: aiContext.clippingReason || "",
    riskLevel: String(row.risk_level || row.risk || "").toUpperCase(),
    score: Number(row.score || 0),
    status: row.status || "분석 완료",
    clusterSize: Number(row.cluster_size || row.clusterSize || 1),
  };
}

function normalizeArticleTone(row, category, aiContext = {}) {
  let tone = normalizeTone(aiContext.tone || row.tone || row.risk_level || row.risk || row.status);
  if (isReliefSupportArticle(row)) return category === "당사" ? "긍정" : "중립";
  if (category !== "당사" && tone === "긍정") return "중립";
  if (
    tone === "부정"
    && (
      category !== "당사"
      || aiContext.negativeTarget && aiContext.negativeTarget !== "own"
      || aiContext.ownMentioned === false
      || aiContext.tone && !aiContext.evidence
    )
  ) {
    return category === "당사" ? "주의" : "주의";
  }
  return tone;
}

function normalizeAiContext(row = {}) {
  const raw = row.raw && typeof row.raw === "object" ? row.raw : {};
  const context = row.ai_context || row.aiContext || raw._ai_context || raw.ai_context || {};
  const source = context && typeof context === "object" ? context : {};
  const merged = {
    ...source,
    category: source.category ?? row.category,
    tone: source.tone ?? row.tone,
    own_mentioned: source.own_mentioned ?? source.ownMentioned ?? row.own_mentioned,
    negative_target: source.negative_target ?? source.negativeTarget ?? row.negative_target,
    evidence: source.evidence ?? row.classification_evidence,
    reason: source.reason ?? row.classification_reason,
    confidence: source.confidence ?? row.classification_confidence,
    provider: source.provider ?? row.classification_provider,
    clipping_recommended: source.clipping_recommended ?? source.clippingRecommended ?? row.clipping_recommended,
    clipping_reason: source.clipping_reason ?? source.clippingReason ?? row.clipping_reason,
  };
  const creditOnly = isCreditOnlyCompanyReference(row);
  const category = normalizeBackendCategory(merged.category);
  return {
    category: creditOnly && ["own", "sponsorship"].includes(category) ? "industry" : category,
    tone: normalizeBackendTone(merged.tone),
    ownMentioned: creditOnly ? false : normalizeContextBool(merged.own_mentioned),
    negativeTarget: normalizeNegativeTarget(merged.negative_target),
    evidence: String(merged.evidence || "").trim(),
    reason: String(merged.reason || "").trim(),
    confidence: Number(merged.confidence || 0) || 0,
    provider: creditOnly ? "rules:source-credit-v1" : merged.provider || "",
    clippingRecommended: normalizeContextBool(merged.clipping_recommended) === true,
    clippingReason: String(merged.clipping_reason || "").trim(),
  };
}

function normalizeContextBool(value) {
  if (typeof value === "boolean") return value;
  const text = String(value ?? "").trim().toLowerCase();
  if (["true", "1", "yes", "y"].includes(text)) return true;
  if (["false", "0", "no", "n"].includes(text)) return false;
  return undefined;
}

function normalizeBackendCategory(value) {
  const text = String(value || "").trim().toLowerCase();
  if (!text) return "";
  if (["own", "company", "incar"].includes(text)) return "own";
  if (["regulation", "policy"].includes(text)) return "regulation";
  if (["competitor", "ga"].includes(text)) return "competitor";
  if (["industry", "market"].includes(text)) return "industry";
  if (["exclude", "noise"].includes(text)) return "other";
  if (text === "other") return "other";
  return value;
}

function normalizeBackendTone(value) {
  const text = String(value || "").trim().toLowerCase();
  if (!text) return "";
  if (["negative", "high"].includes(text)) return "negative";
  if (["caution", "warning", "risk", "medium"].includes(text)) return "caution";
  if (text === "positive") return "positive";
  if (text === "neutral") return "neutral";
  if (["exclude", "noise"].includes(text)) return "exclude";
  return value;
}

function normalizeNegativeTarget(value) {
  const text = String(value || "").trim().toLowerCase();
  if (!text) return "";
  if (["own", "company", "incar"].includes(text)) return "own";
  if (["industry", "market"].includes(text)) return "industry";
  if (["competitor", "ga"].includes(text)) return "competitor";
  if (["policy", "regulation"].includes(text)) return "policy";
  if (["none", "no", "없음"].includes(text)) return "none";
  return text;
}

function isReliefSupportArticle(row = {}) {
  const text = `${row.title || ""} ${row.summary || ""} ${row.description || ""} ${row.keyword || ""}`;
  const reliefTarget = /전세사기|사기\s*피해|피해\s*(?:청년|가구|계층|자|지원|복구)|금융취약계층|취약계층|재난|재해|수해|화재\s*피해|구호|구제/i.test(text);
  const supportAction = /지원|후원|기부|성금|사회공헌|구호|구제|보호|돕|나눔|캠페인|협약|ESG/i.test(text);
  const accusation = /혐의|연루|가해|횡령|배임|고발|수사|제재|처분|논란|불법|사칭|피의|압수수색|기관주의|과태료|과징금/i.test(text);
  return reliefTarget && supportAction && !accusation;
}

function isStockListingNoise(row = {}) {
  const title = String(row.title || "");
  const sourceLink = `${row.source || ""} ${row.link || ""}`.toLowerCase();
  const text = `${title} ${sourceLink} ${row.summary || ""} ${row.description || ""} ${row.keyword || ""}`;
  const isItoozaListing = sourceLink.includes("itooza") && /52주|최고가|최저가|MVP|리스트|상위\s*\d+\s*선/.test(title);
  if (!STOCK_LISTING_NOISE_TITLE_RE.test(title) && !isItoozaListing) return false;
  if (OWN_NAME_RE.test(title) && INVESTMENT_REPORT_RE.test(text)) return false;
  return true;
}

function normalizeArticleSource(source, link = "", title = "") {
  return resolvePublisher({ source, link, title });
}

export async function loadOperationalChanges(revisions = {}) {
  const config = await loadSupabaseConfig();
  const result = await dashboardApi(config, getStoredSession(), "changes", { revisions }, { allowAnonymous: true });
  if (!result.ok || !result.revisions?.news_articles || !result.data) throw new Error("changes_unavailable");
  const normalized = normalizeOperationalStatusPayload(result);
  const fields = { notifications: "notifications", watch_runs: "watchRuns", report_runs: "reportRuns", job_runs: "jobRuns" };
  const patch = Object.fromEntries(Object.entries(fields)
    .filter(([key]) => Object.hasOwn(result.data, key))
    .map(([, field]) => [field, normalized[field]]));
  return { revisions: result.revisions, patch, warnings: result.warnings || [],
    watchJob: Object.hasOwn(result.data, "watch_job") ? result.data.watch_job : undefined };
}

export async function loadGithubWorkflowHealth(workflows = ["negative-watch.yml", "dashboard-refresh.yml", "news-briefing.yml", "regulator-releases.yml", "pages-dashboard.yml"]) {
  const config = await loadSupabaseConfig();
  const session = getStoredSession();
  const results = [];
  for (const workflow of workflows) {
    try {
      const result = await dashboardApi(config, session, "workflow_health", { workflow }, { allowAnonymous: true });
      results.push({ ...result.workflow, checkedAt: result.checkedAt });
    } catch {
      results.push({ id: workflow, status: "error", latest: null, previousFailures: 0 });
    }
  }
  return { status: results.some((row) => row.status === "live") ? "live" : "error", checkedAt: new Date().toISOString(), workflows: results };
}

export async function loadClassificationMaintenance(runId = "", mode = "reviews", offset = 0) {
  const config = await loadSupabaseConfig();
  const result = await dashboardApi(config, getStoredSession(), "classification_maintenance", { run_id: runId, mode, offset });
  const data = result?.data;
  if (!result?.ok || !data || !Array.isArray(data.runs) || !Array.isArray(data.items)
      || !Number.isInteger(data.total) || data.total < 0 || data.page_size !== 25
      || !(data.run === null || (typeof data.run === "object" && typeof data.run.run_id === "string"))) {
    throw new Error("classification_audit_load_failed");
  }
  return data;
}

export async function loadMediaRegistry(mode = "summary", key = "", offset = 0) {
  const config = await loadSupabaseConfig();
  const result = await dashboardApi(config, getStoredSession(), "media_registry", { mode, key, offset }, { allowAnonymous: true });
  if (!result?.ok || !validRegistryPayload(result.data, mode)) throw new Error("media_registry_load_failed");
  return result.data;
}

export async function saveArticlePublisher(articleHash, pressName) {
  if (!articleHash || !String(pressName || "").trim()) throw new Error("article_and_press_required");
  return writeRest("article_publisher_overrides?on_conflict=article_hash", "POST",
    [{ article_hash: articleHash, press_name: pressName.trim(), updated_at: new Date().toISOString() }],
    { Prefer: "resolution=merge-duplicates,return=representation" });
}

function isPortalSource(value) {
  const text = String(value || "").trim().toLowerCase();
  return text === "google" || text === "naver" || text === "daum" || text === "bing" || text.includes("google.");
}

function safeHost(value) {
  try {
    return new URL(String(value || "")).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

function formatArticleDate(value) {
  if (!value) return "";
  const raw = String(value).trim();
  const dateOnly = raw.match(/^(\d{4})[-./](\d{1,2})[-./](\d{1,2})/);
  if (dateOnly && !hasExplicitTime(raw)) {
    return `${dateOnly[1]}-${dateOnly[2].padStart(2, "0")}-${dateOnly[3].padStart(2, "0")}`;
  }
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) {
    return dateOnly
      ? `${dateOnly[1]}-${dateOnly[2].padStart(2, "0")}-${dateOnly[3].padStart(2, "0")}`
      : "";
  }
  const parts = articleDateFormatter.formatToParts(date);
  const get = (type) => parts.find((part) => part.type === type)?.value || "";
  return `${get("year")}-${get("month")}-${get("day")}`;
}

function shouldShowArticleTime(row, value) {
  if (!hasExplicitTime(value)) return false;
  if (isOfficialRegulatorArticle(row) && isDateOnlyRegulatorTimestamp(value)) return false;
  return true;
}

function hasExplicitTime(value) {
  return /(?:T|\s)\d{1,2}:\d{2}/.test(String(value || ""));
}

function isDateOnlyRegulatorTimestamp(value) {
  return /(?:T|\s)00:00(?::00)?(?:\.000)?(?:Z|\+00:00)?$/i.test(String(value || "").trim());
}

function deduplicateArticles(rows = []) {
  const byKey = new Map();
  rows.forEach((row) => {
    const key = articleDedupKey(row);
    if (!key) return;
    const current = byKey.get(key);
    if (!current || shouldReplaceDedupedArticle(current, row)) {
      byKey.set(key, row);
    }
  });
  return collapsePortalArticleAliases(Array.from(byKey.values()));
}

function articleDedupKey(row) {
  // A newspaper can cover regulation without being a mirrored regulator release.
  if (isOfficialRegulatorArticle(row) && !indexedPublisherKey(row.link)) {
    const title = normalizeRegulatorTitle(row.title);
    if (title) return `regulator:${row.date || ""}:${title.slice(0, 44)}`;
  }
  const link = normalizeArticleLink(row.link);
  if (link) return `link:${link}`;
  const title = normalizeRegulatorTitle(row.title);
  return title ? `article:${row.date || ""}:${row.source || ""}:${title}` : "";
}

function isOfficialRegulatorArticle(row) {
  const text = `${row.source || ""} ${row.keyword || ""} ${row.category || ""} ${row.category_label || ""} ${row.link || ""}`;
  return /금융감독원|금융위원회|금융당국|정책\/규제|fss\.or\.kr|fsc\.go\.kr/.test(text);
}

function normalizeRegulatorTitle(value) {
  return String(value || "")
    .toLowerCase()
    .replace(/[“”"''「」『』()[\]{}]/g, " ")
    .replace(/금융위원회\s*,?/g, " ")
    .replace(/금융위\s*,?/g, " ")
    .replace(/금감원\s*,?/g, " ")
    .replace(/-\s*(금융위|금융위원회|금감원|금융감독원).*$/g, " ")
    .replace(/\b\d{1,2}월\s*\d{1,2}일\b/g, " ")
    .replace(/[^\p{L}\p{N}\s]/gu, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function normalizeArticleLink(value) {
  const raw = String(value || "").trim();
  if (!raw || raw === "#") return "";
  try {
    const url = new URL(raw);
    url.hash = "";
    for (const key of [...url.searchParams.keys()]) {
      if (/^utm_|^(?:fbclid|gclid|dclid|msclkid|mc_eid|mc_cid|igshid)$/i.test(key)) url.searchParams.delete(key);
    }
    url.searchParams.sort();
    return `${url.origin}${url.pathname.replace(/\/$/, "")}${url.search}`;
  } catch {
    return raw.split("#")[0];
  }
}

function shouldReplaceDedupedArticle(current, next) {
  const toneRank = { 부정: 4, 주의: 3, 긍정: 2, 중립: 1, 제외: 0 };
  const currentTone = toneRank[current.tone] || 0;
  const nextTone = toneRank[next.tone] || 0;
  if (nextTone !== currentTone) return nextTone > currentTone;
  const currentScore = Number(current.score || 0);
  const nextScore = Number(next.score || 0);
  if (nextScore !== currentScore) return nextScore > currentScore;
  const currentSummary = String(current.summary || "").length;
  const nextSummary = String(next.summary || "").length;
  return nextSummary > currentSummary;
}

function normalizeNotification(row) {
  const rawTitle = row.title || row.message_type || row.channel || "발송";
  return {
    id: row.id || `${row.sent_at}-${row.message_type}`,
    sentAt: row.sent_at || row.created_at || "",
    rawStatus: row.status || "",
    rawTitle,
    messageType: row.message_type || "",
    dedupeKey: row.dedupe_key || "",
    channel: row.channel || "",
    time: formatTime(row.sent_at || row.created_at),
    type: compactNotificationTitle(row),
    status: row.status === "success" || row.status === "sent" || row.status === "성공" ? "성공" : row.status || "확인",
    body: row.body || row.error || "",
    link: row.link_url || "",
  };
}

function compactNotificationTitle(row) {
  const rawTitle = String(row?.title || row?.message_type || row?.channel || "발송").trim();
  const dateText = compactNotificationDate(rawTitle) || compactNotificationDate(row?.sent_at || row?.created_at);
  const titleKey = `${rawTitle} ${row?.message_type || ""}`.toLowerCase();
  if (/ai_usage_alert|ai\s*요약\s*사용량|ai.*사용량/.test(titleKey)) {
    return dateText ? `API 사용량 확인 ${dateText}` : "API 사용량 확인";
  }
  if (/daily_report|일일\s*언론\s*동향/.test(titleKey)) {
    return dateText ? `일일 언론 동향 ${dateText}` : "일일 언론 동향";
  }
  if (/weekly_report|주간\s*언론\s*동향/.test(titleKey)) {
    return dateText ? `주간 언론 동향 ${dateText}` : "주간 언론 동향";
  }
  if (/monthly_report|월간\s*언론\s*동향/.test(titleKey)) {
    return dateText ? `월간 언론 동향 ${dateText}` : "월간 언론 동향";
  }
  return rawTitle;
}

function compactNotificationDate(value) {
  const text = String(value || "");
  const match = text.match(/(20\d{2})[-.](\d{2})[-.](\d{2})/);
  if (!match) return "";
  return `${match[1].slice(2)}.${match[2]}.${match[3]}`;
}

function normalizeWatchRun(row) {
  return {
    id: row.run_key || row.scanned_at,
    label: "부정기사 감시",
    cadence: "24시간 · 10분",
    scannedAt: row.scanned_at || "",
    rawStatus: row.status || "",
    minutesBack: Number(row.minutes_back || 0),
    latest: formatTime(row.scanned_at),
    state: watchRunDisplayState(row.status, row.message),
    scanned: Number(row.scanned_count || 0),
    negative: Number(row.negative_count || 0),
    fresh: Number(row.new_negative_count || 0),
    message: row.message || "",
  };
}

function normalizeReportRun(row) {
  const metrics = row?.metrics && typeof row.metrics === "object"
    ? row.metrics
    : row?.dashboard_metrics && typeof row.dashboard_metrics === "object"
      ? row.dashboard_metrics
      : {};
  return {
    id: row?.run_key || row?.id || `${row?.report_date || row?.date || ""}-${row?.report_slot || row?.slot || ""}`,
    date: String(row?.report_date || row?.date || row?.timestamp || "").slice(0, 10),
    slot: row?.report_slot || row?.slot || row?.window_label || "",
    timestamp: row?.timestamp || "",
    riskLevel: String(row?.risk_level || row?.riskLevel || metrics.risk_level || "").toUpperCase(),
    metrics,
  };
}

function normalizeJobRun(row) {
  const startedAt = row?.started_at || row?.created_at || "";
  const finishedAt = row?.finished_at || row?.last_seen_at || row?.updated_at || "";
  return {
    id: row?.run_key || row?.id || `${row?.job_type || ""}-${row?.report_date || ""}-${row?.report_slot || ""}`,
    runKey: row?.run_key || "",
    jobType: row?.job_type || "",
    date: String(row?.report_date || startedAt || finishedAt || "").slice(0, 10),
    slot: String(row?.report_slot || ""),
    workflow: row?.workflow || "",
    status: String(row?.status || "").toLowerCase(),
    startedAt,
    finishedAt,
    lastSeenAt: row?.last_seen_at || row?.updated_at || finishedAt,
    error: row?.error || "",
    details: row?.details && typeof row.details === "object" ? row.details : {},
  };
}

function normalizeMedia(row) {
  return {
    name: row.name || "미확인",
    url: row.url || "",
    status: row.status || "중립",
    grade: row.grade || "B",
    owner: row.owner || "",
    contactDate: row.contact_date || "",
    beat: row.beat || "",
    leadReporter: row.lead_reporter || "",
    email: row.email || "",
    phone: row.phone || "",
    memo: row.memo || "",
  };
}

function normalizeReporter(row) {
  return {
    id: row.id || `${row.media}-${row.name}`,
    name: row.name || "미확인",
    media: row.media || "미확인",
    outlet: row.media || "미확인",
    beat: row.beat || "",
    recent: "-",
    status: row.status || "중립",
    contactDate: row.contact_date || "",
    email: row.email || "",
    phone: row.phone || "",
    request: row.request || "",
    memo: row.memo || "",
  };
}

function normalizeAd(row) {
  return {
    id: row.id || `${row.media}-${row.spend_month}`,
    month: row.spend_month || "",
    media: row.media || "미확인",
    amount: Number(row.amount || 0),
    type: row.spend_type || "광고",
    memo: row.memo || "",
  };
}

export function normalizeTone(value) {
  const text = String(value || "").trim();
  const canonical = text.toLowerCase();
  if (["exclude", "noise", "excluded"].includes(canonical) || /제외|노이즈/.test(text)) return "제외";
  if (["negative", "high"].includes(canonical) || /부정|위험|악재/.test(text)) return "부정";
  if (["caution", "medium", "warning"].includes(canonical) || /주의|경계/.test(text)) return "주의";
  if (["positive"].includes(canonical) || /긍정|호재/.test(text)) return "긍정";
  return "중립";
}

function normalizeToneLegacy(value) {
  const text = String(value || "").toLowerCase();
  if (text.includes("exclude") || text.includes("제외") || text.includes("노이즈")) return "제외";
  if (text.includes("negative") || text.includes("부정") || text.includes("high")) return "부정";
  if (text.includes("caution") || text.includes("주의") || text.includes("medium")) return "주의";
  if (text.includes("positive") || text.includes("긍정")) return "긍정";
  return "중립";
}

function normalizeCategory(value) {
  const text = String(value || "").trim();
  const canonical = text.toLowerCase();
  if (!text) return "미분류";
  if (["own", "company"].includes(canonical) || /당사|인카/.test(text)) return "당사";
  if (["regulation", "policy"].includes(canonical) || /정책|규제|당국|수수료/.test(text)) return "정책/규제";
  if (["competitor"].includes(canonical)) return "GA";
  if (["industry", "market"].includes(canonical) || /업계|동향|시장/.test(text)) return "업계동향";
  if (["other"].includes(canonical)) return "기타";
  if (["exclude", "noise"].includes(canonical) || /제외|노이즈/.test(text)) return "제외";
  if (/ga|글로벌금융|메가|설계사/.test(canonical)) return "GA";
  if (/보험|생명|손해/.test(text)) return "보험사";
  return text;
}

function normalizeCategoryLegacy(value) {
  const text = String(value || "").trim();
  if (!text) return "미분류";
  if (/own|company|당사|인카/i.test(text)) return "당사";
  if (/ga|글로벌금융|메가금융|설계사/i.test(text)) return "GA";
  if (/보험사|생명|손해/i.test(text)) return "보험사";
  if (/정책|규제|당국|수수료|룰/i.test(text)) return "정책/규제";
  if (/exclude|noise|제외|노이즈/i.test(text)) return "제외";
  return text;
}

function formatTime(value) {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    const raw = String(value);
    const match = raw.match(/(\d{1,2}):(\d{2})/);
    return match ? `${match[1].padStart(2, "0")}:${match[2]}` : raw.slice(0, 5);
  }
  return articleTimeFormatter.format(date);
}
