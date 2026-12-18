import { useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { Newspaper } from "lucide-react";
import { monitoringCsv } from "./monitoringPresentation.js";
import { loadMediaArticleRange } from "./mediaRange.js";
import { isRetryableArticleRead } from "./liveData.js";
import MediaSkeleton from "./MediaSkeleton.jsx";
import MediaIssueDigest from "./MediaIssueDigest.jsx";
import AppSelect from "./AppSelect.jsx";
import MediaCommandBar from "./MediaCommandBar.jsx";
import MobileToneBars from "./MobileToneBars.jsx";
import { usePhoneViewport } from "./phoneViewport.js";
import { mediaDefaultDays } from "./toneTrendModel.js";

let mediaHelpers = {};

function callHelper(name, fallback, ...args) {
  const fn = mediaHelpers?.[name];
  return typeof fn === "function" ? fn(...args) : fallback(...args);
}

function HelperComponent({ name, fallback: Fallback = "div", props = {}, children }) {
  const Component = mediaHelpers?.[name] || Fallback;
  const componentProps = { ...props };
  // Lazy helper wrappers receive children through props; keep panel bodies alive.
  const resolvedChildren = children ?? componentProps.children;
  delete componentProps.children;
  return <Component {...componentProps}>{resolvedChildren}</Component>;
}

function Panel(props) { return <HelperComponent name="Panel" fallback="section" props={props} />; }
function ToneTrend(props) { return <HelperComponent name="ToneTrend" fallback="div" props={props} />; }
function PressInfluence(props) { return <HelperComponent name="PressInfluence" fallback="div" props={props} />; }

function isOfficialRegulatorSource(...args) { return callHelper("isOfficialRegulatorSource", () => false, ...args); }
function addDaysToDateKey(...args) { return callHelper("addDaysToDateKey", (key = "") => key, ...args); }
function filterArticlesByDateRange(...args) { return callHelper("filterArticlesByDateRange", (rows = []) => rows || [], ...args); }
function dateRangeDayCount(...args) { return callHelper("dateRangeDayCount", () => 0, ...args); }
function composeMediaAnalysisDataAsync(...args) { return callHelper("composeMediaAnalysisDataAsync", async (base = {}) => base, ...args); }
function selectDashboardKeywords(...args) { return callHelper("selectDashboardKeywords", () => [], ...args); }
function buildDateRangeToneTrend(...args) { return callHelper("buildDateRangeToneTrend", () => [], ...args); }
function buildKeywordFlow(...args) { return callHelper("buildKeywordFlow", () => [], ...args); }
function buildMediaAnalysisIssuesAsync(...args) { return callHelper("buildMediaAnalysisIssuesAsync", async () => [], ...args); }
function normalizeAnalysisDateRange(...args) { return callHelper("normalizeAnalysisDateRange", (start = "", end = "") => ({ start, end, clamped: false }), ...args); }

const mediaAnalysisCache = new Map();
const MEDIA_ANALYSIS_CACHE_LIMIT = 8;

function articleCacheToken(article = {}) {
  return article.url || article.link || article.id || article.title || "";
}

function mediaAnalysisCacheKey({ articles = [], start = "", end = "", selectedKeywords = [], scopeLabel = "", cacheVersion = "" }) {
  const first = articleCacheToken(articles[0]);
  const last = articleCacheToken(articles[articles.length - 1]);
  return [start, end, scopeLabel, cacheVersion, articles.length, first, last, selectedKeywords.join("|")].join("::");
}

async function getCachedMediaAnalysis(input) {
  const key = mediaAnalysisCacheKey(input);
  if (mediaAnalysisCache.has(key)) return mediaAnalysisCache.get(key);
  const { data, articles, scopeLabel, selectedKeywords, start, end, analysisDays, signal, onProgress } = input;
  const mediaSummaryData = await composeMediaAnalysisDataAsync(data, articles, scopeLabel, { signal });
  const baseValue = {
    mediaSummaryData,
    dailyTrend: buildDateRangeToneTrend(articles, start, end, Math.min(analysisDays, 90), []),
    keywordRows: buildKeywordFlow(articles, selectedKeywords),
    issueRows: [],
  };
  onProgress?.(baseValue);
  const issueRows = await buildMediaAnalysisIssuesAsync(articles, "custom", { signal });
  const value = {
    ...baseValue,
    issueRows,
  };
  mediaAnalysisCache.set(key, value);
  if (mediaAnalysisCache.size > MEDIA_ANALYSIS_CACHE_LIMIT) {
    mediaAnalysisCache.delete(mediaAnalysisCache.keys().next().value);
  }
  return value;
}

export default function MediaAnalysis({ data, onOpenMonitoring, operations, helpers = {}, active = true }) {
  mediaHelpers = helpers;
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Seoul" }).format(new Date());
  const phone = usePhoneViewport();
  const [entryDays] = useState(() => mediaDefaultDays(phone));
  const [selection, setSelection] = useState(null);
  const [draft, setDraft] = useState(null);
  const rollingDays = selection ? selection.days : entryDays;
  const [rangeNotice, setRangeNotice] = useState("");
  const [detailTab, setDetailTab] = useState("keywords");
  const [issueSort, setIssueSort] = useState("latest");
  const [rangeRead, setRangeRead] = useState({ status: "loading", articles: [], loadedAt: 0 });
  const [retry, setRetry] = useState(0);
  const recoveredOnCheck = useRef("");
  const [analysisRead, setAnalysisRead] = useState({ status: "loading", key: "" });
  const [presented, setPresented] = useState(null);
  const effectiveRange = useMemo(() => rollingDays
    ? { start: addDaysToDateKey(today, 1 - rollingDays) || today, end: today }
    : selection.range, [rollingDays, selection, today]);
  const rangeDraft = draft ?? effectiveRange;
  const setRangeDraft = update => setDraft(current => update(current ?? effectiveRange));
  const revision = operations?.coreCheckPending ? "" : operations?.articleRevision || operations?.articlesGeneratedAt || "";
  const verifyEmpty = useMemo(() => {
    if (operations?.articleConnection !== "ok") return false;
    return Boolean(operations.articles?.some(article => article.date >= effectiveRange.start && article.date <= effectiveRange.end
      && article.tone !== "제외" && !isOfficialRegulatorSource(article.source)));
  }, [operations?.articleConnection, operations?.articles, effectiveRange.start, effectiveRange.end]);
  useEffect(() => {
    if (!active || !effectiveRange.start || !effectiveRange.end) return undefined;
    let requestActive = true;
    const requestedRange = { startDate: effectiveRange.start, endDate: effectiveRange.end };
    setRangeRead(current => ({ ...requestedRange, status: "loading",
      articles: current.startDate === requestedRange.startDate && current.endDate === requestedRange.endDate ? current.articles : [], loadedAt: current.loadedAt }));
    loadMediaArticleRange({ ...requestedRange, revision, verifyEmpty })
      .then(result => { if (requestActive) setRangeRead({ ...result, status: "ready" }); })
      .catch(error => { if (requestActive) setRangeRead(current => ({ ...current, ...requestedRange, status: "error",
        retryable: isRetryableArticleRead(error), retryAfter: Math.max(Date.now(), error.retryAt || 0),
        error: error.message === "article_range_limit_reached" ? "기사량이 조회 한도를 초과했습니다. 기간을 나누어 조회해 주세요." : "선택 기간의 기사를 불러오지 못했습니다." })); });
    return () => { requestActive = false; };
  }, [active, effectiveRange.start, effectiveRange.end, revision, retry, verifyEmpty]);
  useEffect(() => {
    if (!active || rangeRead.status === "ready") recoveredOnCheck.current = "";
    if (!active || rangeRead.status !== "error" || !rangeRead.retryable) return undefined;
    // Reconnecting does not necessarily change the article revision.
    const resume = () => {
      if (document.visibilityState === "hidden" || navigator.onLine === false || Date.now() < rangeRead.retryAfter) return;
      setRetry(value => value + 1);
    };
    // A server-side outage has no browser online event. Reuse one healthy poll, not a second timer.
    const key = [rangeRead.startDate, rangeRead.endDate, revision].join(":");
    if (!operations?.statusReadFailed && Date.parse(operations?.statusCheckedAt) > rangeRead.retryAfter && recoveredOnCheck.current !== key) {
      recoveredOnCheck.current = key;
      resume();
    }
    window.addEventListener("online", resume);
    document.addEventListener("visibilitychange", resume);
    return () => {
      window.removeEventListener("online", resume);
      document.removeEventListener("visibilitychange", resume);
    };
  }, [active, rangeRead, revision, operations?.statusCheckedAt, operations?.statusReadFailed]);
  const mediaSourceArticles = useMemo(() => rangeRead.articles.filter(article => !isOfficialRegulatorSource(article.source)), [rangeRead.articles]);
  const analysisArticles = useMemo(
    () => {
      if (!effectiveRange.start || !effectiveRange.end) return [];
      return filterArticlesByDateRange(mediaSourceArticles, effectiveRange.start, effectiveRange.end);
    },
    [effectiveRange.end, effectiveRange.start, mediaSourceArticles],
  );
  const deferredAnalysisArticles = useDeferredValue(analysisArticles);
  const loadingArticles = rangeRead.startDate !== effectiveRange.start || rangeRead.endDate !== effectiveRange.end
    || rangeRead.status === "loading" || deferredAnalysisArticles !== analysisArticles;
  const analysisDays = dateRangeDayCount(effectiveRange.start, effectiveRange.end) || 30;
  const scopeLabel = effectiveRange.start && effectiveRange.end
    ? `${effectiveRange.start} ~ ${effectiveRange.end}`
    : "선택 기간";
  const selectedKeywords = useMemo(() => selectDashboardKeywords(operations?.keywords), [operations?.keywords]);
  const analysisInput = useMemo(
    () => ({
      data,
      articles: deferredAnalysisArticles,
      scopeLabel,
      selectedKeywords,
      start: effectiveRange.start,
      end: effectiveRange.end,
      analysisDays,
      cacheVersion: rangeRead.loadedAt,
    }),
    [analysisDays, data, deferredAnalysisArticles, effectiveRange.end, effectiveRange.start, scopeLabel, selectedKeywords, rangeRead.loadedAt],
  );
  const analysisKey = mediaAnalysisCacheKey(analysisInput);
  useEffect(() => {
    if (!active || loadingArticles || rangeRead.status !== "ready") return undefined;
    const controller = new AbortController();
    setAnalysisRead({ status: "loading", key: analysisKey });
    getCachedMediaAnalysis({ ...analysisInput, signal: controller.signal,
      onProgress: value => { if (!controller.signal.aborted) setAnalysisRead({ status: "partial", key: analysisKey, value }); },
    })
      .then(value => { if (!controller.signal.aborted) {
        setAnalysisRead({ status: "ready", key: analysisKey, value });
        setPresented({ start: effectiveRange.start, end: effectiveRange.end, articles: deferredAnalysisArticles, value });
      } })
      .catch(() => { if (!controller.signal.aborted) setAnalysisRead({ status: "error", key: analysisKey }); });
    return () => controller.abort();
  }, [active, analysisInput, analysisKey, loadingArticles, rangeRead.status]);
  const loadingRange = loadingArticles || (rangeRead.status === "ready" && (analysisRead.key !== analysisKey || analysisRead.status === "loading"));
  const issuesLoading = rangeRead.status === "ready" && analysisRead.key === analysisKey && analysisRead.status === "partial";
  const analysisError = rangeRead.status === "error" ? rangeRead.error
    : analysisRead.key === analysisKey && analysisRead.status === "error" ? "선택 기간의 기사 집계를 완료하지 못했습니다." : "";
  const retained = presented?.start === effectiveRange.start && presented?.end === effectiveRange.end;
  const visibleLoading = !retained && loadingRange;
  const visibleIssuesLoading = !retained && issuesLoading;
  const detailLoading = visibleLoading || (phone && visibleIssuesLoading);
  const blockingError = retained ? "" : analysisError;
  const displayedArticles = retained ? presented.articles : deferredAnalysisArticles;
  // Publish a complete refresh atomically; never replace a usable view with intermediate work.
  const mediaAnalysis = retained ? presented.value : !loadingRange && !analysisError && analysisRead.key === analysisKey && ["partial", "ready"].includes(analysisRead.status)
    ? analysisRead.value : { mediaSummaryData: { pressInfluence: [] }, dailyTrend: [], keywordRows: [], issueRows: [] };
  const { mediaSummaryData, dailyTrend, keywordRows, issueRows } = mediaAnalysis;
  const maxKeywordCount = Math.max(1, ...keywordRows.map(row => Number(row.value) || 0));
  const openPeriodMonitoring = preset => onOpenMonitoring?.({
    ...preset, startDate: effectiveRange.start, endDate: effectiveRange.end,
    mediaScope: true, rangeRevision: revision,
  });
  const downloadArticles = () => {
    const url = URL.createObjectURL(new Blob([monitoringCsv(displayedArticles)], { type: "text/csv;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `media-analysis-${effectiveRange.start}-${effectiveRange.end}.csv`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const retryRange = () => {
    setRangeRead(current => ({ ...current, status: "loading" }));
    setRetry(value => value + 1);
  };
  const applyRange = (days = null) => {
    const fallbackEnd = today;
    let nextStart = rangeDraft.start;
    let nextEnd = rangeDraft.end || fallbackEnd;
    if (days && fallbackEnd) {
      nextEnd = fallbackEnd;
      nextStart = addDaysToDateKey(fallbackEnd, -(days - 1)) || fallbackEnd;
    }
    const normalized = normalizeAnalysisDateRange(nextStart, nextEnd, 90);
    setSelection({ days, range: normalized });
    setDraft(null);
    setRangeNotice(normalized.clamped ? "최대 90일 기준으로 시작일을 조정했습니다." : "");
  };
  const issuePanel = <div key="issues" className="media-issues">
    <Panel title="주요 보도 이슈" icon={Newspaper} meta={<AppSelect aria-label="주요 보도 이슈 정렬" value={issueSort} onChange={event => setIssueSort(event.target.value)}><option value="latest">최신순</option><option value="related">관련순</option><option value="risk">리스크순</option></AppSelect>}>
      <div className="media-issue-content"><MediaIssueDigest active={active} issues={issueRows} sort={issueSort} scopeKey={`${effectiveRange.start}:${effectiveRange.end}`} loading={visibleLoading || visibleIssuesLoading} error={blockingError} /></div>
    </Panel>
  </div>;
  return (
    <main className="workspace media-page" hidden={!active}>
      <MediaCommandBar days={analysisDays} compact={phone} range={rangeDraft} onRangeChange={setRangeDraft} onApply={applyRange} onDownload={downloadArticles} downloadDisabled={visibleLoading || Boolean(blockingError) || !displayedArticles.length} />
      {rangeNotice && <p className="media-range-notice" role="status">{rangeNotice}</p>}
      <section className="media-analysis-layout media-intel-board" aria-busy={loadingRange || issuesLoading}>
        {(loadingRange || issuesLoading) && <span className="sr-only" role="status">기사 데이터를 불러오는 중입니다.</span>}
        <div className="media-main-trend">
          {phone ? <MobileToneBars rows={dailyTrend} rangeKey={scopeLabel} loading={visibleLoading} error={blockingError} onRetry={retryRange}
            status={retained && (analysisError ? "stale" : (loadingRange || issuesLoading) ? "updating" : "")}/>
            : <section className="panel media-trend-panel">
            <header className="media-trend-heading"><h2>일별 논조 흐름</h2><span>{visibleLoading ? <MediaSkeleton kind="count" /> : blockingError ? "조회 실패" : `${displayedArticles.length.toLocaleString("ko-KR")}건`}</span><small className="tone-axis-note media-refresh-status" role="status" aria-label="언론동향 갱신 상태">{retained && analysisError ? <>갱신 실패 · 이전 집계 유지<button type="button" onClick={retryRange}>다시 조회</button></> : retained && (loadingRange || issuesLoading) ? "최신 기사 갱신 중" : "논조별 개별 눈금 · 기사 수(건)"}</small></header>
            {visibleLoading ? <MediaSkeleton kind="trend" /> : blockingError ? <div className="media-trend-message" role="alert"><p>{blockingError}</p><button type="button" className="ghost-button" onClick={retryRange}>다시 조회</button></div> : <ToneTrend active={active} rows={dailyTrend} />}
          </section>}
        </div>
        {phone && issuePanel}
        <div className="media-keywords">
          <div className="newsroom-content-tabs" role="tablist" aria-label="기사량 집계 기준"><button type="button" role="tab" id="media-keywords-tab" aria-controls="media-detail-panel" aria-selected={detailTab === "keywords"} onClick={() => setDetailTab("keywords")}>주요 키워드</button><button type="button" role="tab" id="media-publishers-tab" aria-controls="media-detail-panel" aria-selected={detailTab === "publishers"} onClick={() => setDetailTab("publishers")}>언론사별 보도량</button></div>
          <div className="media-keyword-content" id="media-detail-panel" role="tabpanel" aria-labelledby={`media-${detailTab}-tab`}>
          {detailTab === "keywords" ? detailLoading ? <MediaSkeleton kind="keywords" /> : <div className="media-keyword-bars">
            {keywordRows.filter(row => Number(row.value) > 0).slice(0, 10).map(row => <button type="button" key={row.keyword || row.name} onClick={() => openPeriodMonitoring({ query: row.keyword || row.name })}><b>{row.name}</b><span><i style={{ width: `${Math.max(1, Number(row.value) / maxKeywordCount * 100)}%` }} /></span><strong>{Number(row.value).toLocaleString("ko-KR")}건</strong></button>)}
            {!keywordRows.some(row => Number(row.value) > 0) && <p className="empty-list-note">{blockingError ? "선택 기간 조회를 완료하지 못했습니다." : "해당 기간의 키워드 기사가 없습니다."}</p>}
          </div> : detailLoading ? <MediaSkeleton kind="publishers" /> : blockingError ? <p className="empty-list-note">선택 기간 조회를 완료하지 못했습니다.</p> : <PressInfluence rows={mediaSummaryData.pressInfluence} onOpenMonitoring={openPeriodMonitoring} />}
          </div>
        </div>
        {!phone && issuePanel}
      </section>
    </main>
  );
}
