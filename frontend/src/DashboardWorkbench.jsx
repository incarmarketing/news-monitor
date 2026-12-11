import React, { useEffect, useRef, useState } from "react";
import { AlertCircle, ArrowUpRight, CalendarDays, CheckCircle2, ChevronRight, Clock3, Send, X } from "lucide-react";
import { displayHeadline, resolvePublisher } from "./publisherIdentity.js";
import { buildDashboardCompositionRows, formatDashboardCompositionShare } from "./dashboardRisk.js";
import { articleClock, dashboardSeries, latestDeliveryLabel, reportSlotPresentation } from "./dashboardPresentation.js";
import { usePhoneViewport } from "./phoneViewport.js";
import AppSelect from "./AppSelect.jsx";
import OverflowHeadline from "./OverflowHeadline.jsx";

export function DashboardDialog({ title, onClose, children, className = "" }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return <dialog ref={ref} className={`desk-dialog ${className}`} onCancel={(event) => { event.preventDefault(); event.stopPropagation(); onClose(); }} onClick={(event) => { if (event.target === event.currentTarget) onClose(); }} aria-label={title}>
    <header><h2>{title}</h2><button type="button" onClick={onClose} aria-label="닫기" title="닫기"><X /></button></header>
    {children}
  </dialog>;
}

function PhoneOperationsStrip({ watchHealth, notificationHealth, reportState, slots, completed, cadence, onOpenHistory }) {
  const [details, setDetails] = useState(false);
  const watch = watchHealth?.label || "확인 중", delivery = notificationHealth?.label || "확인 중";
  const watchState = watchHealth?.status || "unknown", sendState = notificationHealth?.status || "unknown";
  const lastSent = latestDeliveryLabel(notificationHealth);
  const shortState = (label) => label === "확인 불가" ? "미확인" : label;
  const receipt = sendState === "ok" && lastSent !== "미확인" ? lastSent : shortState(delivery);
  const hasSchedule = slots.some(slot => slot.status !== "unknown");
  const progress = hasSchedule ? `${completed}/${slots.length}` : "미확인";
  return <>
    <section className="desk-operations phone-ops-line" aria-label="운영 현황">
      <strong className="desk-operations-title">운영<span className="phone-ops-long-title"> 현황</span></strong>
      <button type="button" className="phone-ops-watch" onClick={() => setDetails(true)} aria-label={`부정기사 감시 ${watch}, 운영 상세 보기`}>
        <span>감시</span><b className={`desk-health ${watchState}`}>{shortState(watch)}</b>
      </button>
      <button type="button" className="phone-ops-delivery" onClick={onOpenHistory} aria-label={`텔레그램 발송 이력 열기, ${delivery}, 최근 성공 ${lastSent}`}>
        <Send aria-hidden="true"/><span className="phone-ops-channel-name">텔레그램</span><b className={`desk-health ${sendState}`}>{receipt}</b>
      </button>
      <button type="button" className="phone-ops-report" onClick={() => setDetails(true)} aria-label={`일일 보고서 ${progress} 발송, 회차별 상태 보기`}>
        <span>보고서</span><b className={`desk-health ${reportState}`}>{progress}</b><ChevronRight aria-hidden="true"/>
      </button>
    </section>
    {details && <DashboardDialog title="운영 상세" onClose={() => setDetails(false)} className="phone-ops-dialog">
      <dl><dt>부정기사 감시</dt><dd><b className={`desk-health ${watchState}`}>{watch}</b> · {cadence}</dd>
      <dt>텔레그램 발송</dt><dd><b className={`desk-health ${sendState}`}>{delivery}</b> · 최근 성공 {lastSent}</dd></dl>
      <h3>일일 보고서 <span>{hasSchedule ? `${progress} 발송` : "발송 확인 중"}</span></h3>
      <ul>{slots.map(slot => <li key={slot.slot}><time>{slot.slot}:00</time><b className={`desk-health ${slot.status}`}>{slot.state || "확인 중"}</b></li>)}</ul>
    </DashboardDialog>}
  </>;
}

export function DashboardOperationsStrip({ watchHealth, notificationHealth, reportHealth, cadence, onOpenHistory }) {
  const phone = usePhoneViewport();
  const slots = reportSlotPresentation(reportHealth);
  const completed = slots.filter((slot) => slot.notificationOk).length;
  if (phone) return <PhoneOperationsStrip watchHealth={watchHealth} notificationHealth={notificationHealth} reportState={reportHealth?.status || "unknown"}
    slots={slots} completed={completed} cadence={cadence} onOpenHistory={onOpenHistory} />;
  const WatchIcon = watchHealth?.status === "ok" ? CheckCircle2 : AlertCircle;
  return <section className="desk-operations" aria-label="운영 현황">
    <strong className="desk-operations-title">운영 현황</strong>
    <span className="desk-watch" title={watchHealth?.meta || "감시 상태 확인 중"}><WatchIcon className={`desk-health ${watchHealth?.status || "unknown"}`} /><b>감시 {watchHealth?.status === "ok" ? "정상" : watchHealth?.label || "확인 중"}</b><span>· {cadence}</span></span>
    <button type="button" className="desk-delivery" onClick={onOpenHistory} aria-label="텔레그램 발송 이력 열기" title={`${notificationHealth?.detail || "확인 중"} · 최근 ${latestDeliveryLabel(notificationHealth)}`}><Send className="delivery-icon" aria-hidden="true"/><b className={`desk-health ${notificationHealth?.status || "unknown"}`}>텔레그램</b><span>최근 {latestDeliveryLabel(notificationHealth)}</span></button>
    <span className="desk-report-status sr-only"><CalendarDays /><b>일일 보고서</b><strong>{completed}/3 완료</strong></span>
    <span className="desk-slots">{slots.map((slot) => {
      const SlotIcon = slot.notificationOk ? CheckCircle2 : slot.status === "fail" ? AlertCircle : Clock3;
      return <span key={slot.slot}><SlotIcon className={`desk-health ${slot.status}`} /><time>{slot.slot}:00</time><b className={`desk-health ${slot.status}`}>{slot.state || "확인 중"}</b></span>;
    })}</span>
    <button type="button" className="desk-history" onClick={onOpenHistory} title="발송 이력 보기" aria-label="발송 이력 보기"><ChevronRight /></button>
  </section>;
}

export function DashboardAnalysis({ rows, compositionRows, Chart, active = true }) {
  const [detailsOpen, setDetailsOpen] = useState(false);
  const latest = rows.at(-1) || {};
  const previous = rows.at(-2) || {};
  const categories = compositionRows;
  const previousCategories = buildDashboardCompositionRows([previous]);
  const total = categories.reduce((sum, item) => sum + Number(item.value || 0), 0);
  const otherTotal = total - dashboardSeries.reduce((sum, item) => sum + Number(latest[item.key] || 0), 0);
  return <section className="desk-analysis" aria-label="기사 흐름과 분포">
    <header className="desk-section-heading"><h2>최근 7일 기사 흐름</h2><span>오늘 {total.toLocaleString("ko-KR")}건{otherTotal > 0 ? ` · 그 외 ${otherTotal.toLocaleString("ko-KR")}건` : ""}</span><button type="button" onClick={() => setDetailsOpen(true)} title="분류별 건수와 전일 대비 현황">현황<ChevronRight /></button></header>
    <div className="desk-small-multiples">{dashboardSeries.map(item => <section key={item.key} aria-label={`${item.label} 기사 흐름`}>
      <h3><i style={{ background: item.color }} />{item.label}<strong><span className="desk-series-count">{Number(latest[item.key] || 0).toLocaleString("ko-KR")}</span><small>건</small></strong></h3>
      <div className="desk-chart">{rows.length ? <Chart active={active} rows={rows} series={[item]} compact ariaLabel={`${item.label} 최근 7일 기사 수`} /> : <p className="desk-empty">집계 데이터가 없습니다.</p>}</div>
    </section>)}</div>
    {detailsOpen && <DashboardDialog title={`${latest.dateLabel || "오늘"} 분류별 현황`} onClose={() => setDetailsOpen(false)}>
      <table className="desk-delta-table"><thead><tr><th>구분</th><th>오늘</th><th>비중</th><th>전일 대비</th></tr></thead><tbody>{categories.map((item, index) => {
        const count = item.value;
        const delta = count - previousCategories[index].value;
        return <tr key={item.name}><th scope="row">{item.name}</th><td>{count}건</td><td>{formatDashboardCompositionShare(count, total || 1)}</td><td>{delta ? `${delta > 0 ? "증가" : "감소"} ${Math.abs(delta)}건` : "변동 없음"}</td></tr>;
      })}</tbody></table>
    </DashboardDialog>}
  </section>;
}

export function DashboardPriorityTable({ rows, sort, onSort, Action, onOpenMonitoring, categoryLabel, riskScore, loading = false, active = true }) {
  return <section className="desk-priority" aria-label="우선 이슈" aria-busy={loading}>
    <header className="desk-section-heading"><h2>우선 확인 기사</h2><div className="desk-priority-legend" aria-label="논조 범례"><span data-tone="부정">부정</span><span data-tone="주의">주의</span></div><AppSelect aria-label="우선 이슈 정렬 및 보기" value={sort} onChange={(event) => onSort(event.target.value)}>
      <option value="risk">리스크순</option><option value="latest">최신순</option><option value="own">당사언급순</option><option value="spread">관련기사순</option>
    </AppSelect></header>
    {loading && <span className="sr-only" role="status">우선 확인 기사를 불러오는 중입니다.</span>}
    <div className="desk-story-grid">{loading ? [0, 1, 2, 3, 4].map(index => <article className="desk-story-skeleton" key={index} aria-hidden="true"><b className="desk-story-rank"><i className="desk-skeleton-fill" /></b><span className="desk-story-category"><i className="desk-skeleton-fill" /></span><span className="desk-tone"><i className="desk-skeleton-fill" /></span><h3><span className="desk-skeleton-fill" /></h3><span className="desk-story-publisher"><i className="desk-skeleton-fill" /></span><span className="editorial-issue-link"><i className="desk-skeleton-fill" /></span></article>) : rows.map((issue, index) => {
      const headline = displayHeadline(issue);
      return <article key={issue.id || `${issue.source}-${issue.title}`} data-tone={issue.tone || "중립"}>
      <b className="desk-story-rank"><span>{String(index + 1).padStart(2, "0")}</span><time className="mobile-story-time">{articleClock(issue, Date.parse(issue.pubDate || issue.pub_date))}</time></b>
      <span className="desk-story-category">{categoryLabel(issue.category)}</span>
      <span className="desk-tone" title={`리스크 ${riskScore(issue)}점`}>{issue.tone || "중립"}</span>
      <OverflowHeadline active={active} headline={headline}><Action issue={issue} onOpenMonitoring={onOpenMonitoring}>{headline}</Action></OverflowHeadline>
      <span className="desk-story-publisher" title={resolvePublisher(issue)}>{resolvePublisher(issue)}</span>
      <Action issue={issue} onOpenMonitoring={onOpenMonitoring}><ArrowUpRight aria-hidden="true" /><span className="sr-only">{headline} 원문 열기</span></Action>
    </article>;
    })}{!loading && Array.from({ length: Math.max(0, 5 - rows.length) }, (_, index) => <article className="desk-story-empty" key={`empty-${index}`} aria-hidden="true"><b className="desk-story-rank">{String(rows.length + index + 1).padStart(2, "0")}</b><span className="desk-story-category" /><span className="desk-tone" /><h3 /><span className="desk-story-publisher" /><span className="editorial-issue-link" /></article>)}</div>
    {!loading && !rows.length && <p className="sr-only" role="status">{sort === "own" ? "오늘 수집 기사 중 당사 직접 언급 기사가 없습니다." : "오늘 기준으로 표시할 주요 이슈가 없습니다."}</p>}
  </section>;
}
