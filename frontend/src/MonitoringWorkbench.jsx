import React, { Fragment, useEffect, useId, useMemo, useRef, useState } from "react";
import { ArrowUpRight, Bookmark, CalendarDays, Check, ChevronDown, ChevronLeft, ChevronRight, Download, ExternalLink, RotateCcw, Search, X } from "lucide-react";
import { displayHeadline, resolvePublisher } from "./publisherIdentity.js";
import { monitoringCategories, monitoringCategoryKey, monitoringCategoryLabel, monitoringCsv, monitoringDateRange, monitoringPage } from "./monitoringPresentation.js";
import "./monitoring-workbench.css";
import AppSelect from "./AppSelect.jsx";
import { usePhoneViewport } from "./phoneViewport.js";

function PageCheckbox({ mixed = false, ...props }) {
  const input = useRef(null);
  useEffect(() => { if (input.current) input.current.indeterminate = mixed; }, [mixed]);
  return <input ref={input} type="checkbox" {...props} />;
}

export default function MonitoringWorkbench({ rows, exportRows, categoryCounts, filters, onChange, onApply, onReset, onPeriod, isUpdating, updatedLabel,
  normalizeRow, rowKey, timeLabel, onOpenArticle, ScrapButton, isScrapped, scraps, onScrapSaved, Details, onFeedbackSaved, filterKey, focusLabel }) {
  const phone = usePhoneViewport();
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [selected, setSelected] = useState(() => new Set());
  const [expanded, setExpanded] = useState(null);
  const [datesOpen, setDatesOpen] = useState(false);
  const id = useId();
  const scrollBox = useRef(null);
  const filtersBox = useRef(null);
  const dateTrigger = useRef(null);
  const categoryTabs = useRef(null);
  const paginated = useMemo(() => monitoringPage(rows, page, pageSize), [rows, page, pageSize]);
  const pageRows = useMemo(() => paginated.rows.map(normalizeRow), [paginated.rows, normalizeRow]);
  const selectedRows = useMemo(() => phone || !selected.size ? [] : rows.filter(row => selected.has(rowKey(row))), [phone, rows, selected, rowKey]);
  const allSelected = pageRows.length > 0 && pageRows.every(row => selected.has(rowKey(row)));
  const someSelected = pageRows.some(row => selected.has(rowKey(row)));
  const startPage = Math.max(1, Math.min(paginated.current - 2, paginated.pages - 4));
  const pageNumbers = Array.from({ length: Math.min(5, paginated.pages) }, (_, i) => startPage + i);
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Seoul" }).format(new Date());

  useEffect(() => { setPage(1); setSelected(new Set()); setExpanded(null); }, [filterKey, pageSize]);
  useEffect(() => { if (scrollBox.current) scrollBox.current.scrollTop = 0; }, [paginated.current, filterKey, pageSize]);
  useEffect(() => {
    if (!datesOpen) return undefined;
    const closeOutside = event => { if (!filtersBox.current?.contains(event.target)) setDatesOpen(false); };
    const closeOnEscape = event => { if (event.key === "Escape") { setDatesOpen(false); dateTrigger.current?.focus({ preventScroll: true }); } };
    document.addEventListener("pointerdown", closeOutside);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOutside);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [datesOpen]);

  const toggle = (key) => setSelected(current => {
    const next = new Set(current);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });
  const togglePage = () => setSelected(current => {
    const next = new Set(current);
    pageRows.forEach(row => allSelected ? next.delete(rowKey(row)) : next.add(rowKey(row)));
    return next;
  });
  const exportCsv = () => {
    if (phone) return;
    const articles = (selectedRows.length ? selectedRows : exportRows).map(normalizeRow);
    if (!articles.length) return;
    const url = URL.createObjectURL(new Blob([monitoringCsv(articles)], { type: "text/csv;charset=utf-8;" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `news-monitor-${today}${selectedRows.length ? "-selected" : ""}.csv`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const apply = (event) => { event?.preventDefault(); onApply(); setDatesOpen(false); if (datesOpen) dateTrigger.current?.focus({ preventScroll: true }); };
  const toggleDates = event => { dateTrigger.current = event.currentTarget; setDatesOpen(value => !value); };
  const goToPage = (next, size = pageSize) => {
    setPage(next);
    setPageSize(size);
    setExpanded(null);
    if (phone) categoryTabs.current?.scrollIntoView({ block: "start", inline: "nearest" });
  };
  const reset = () => { onReset(); setDatesOpen(false); setSelected(new Set()); setPage(1); setExpanded(null); };
  const clearScope = () => {
    reset();
    requestAnimationFrame(() => categoryTabs.current?.querySelector('[aria-selected="true"]')?.focus({ preventScroll: true }));
  };
  const scopeLabel = focusLabel || (filters.query ? `전체 보관 검색: ${filters.query}` : "");
  const activeCategory = monitoringCategoryKey(filters.category);
  const tabs = monitoringCategories.filter(item => ["own", "ga", "insurance", "policy"].includes(item.key) || categoryCounts[item.key] || (filters.category !== "all" && item.key === activeCategory));
  const rangeLabel = filters.startDateInput === filters.endDateInput
    ? (filters.startDateInput || today).replaceAll("-", ".")
    : `${(filters.startDateInput || "").replaceAll("-", ".")} - ${(filters.endDateInput || "").replaceAll("-", ".")}`;

  return <main className="workspace monitoring-workspace monitoring-workbench">
    <header className="monitor-header"><h1>모니터링</h1><span className="monitor-updated">{updatedLabel}</span></header>
    <section className="monitor-filters" data-mobile-folder="기사 검색" aria-label="기사 검색 조건" ref={filtersBox}>
      <form className="monitor-search" onSubmit={apply}>
      <div className="monitor-search-input"><Search aria-hidden="true"/><input aria-label="검색어" placeholder="제목, 언론사, 키워드 검색" value={filters.queryInput} onChange={event => onChange("queryInput", event.target.value)} /><button className="monitor-search-submit" type="submit" aria-label="조회/검색" title="검색"><Search /></button></div>
      <button type="button" className="monitor-command" onClick={reset} title="검색 초기화" aria-label="검색 초기화"><RotateCcw/><span>초기화</span></button>
      </form>
      <div className="monitor-date-filters">
      <div className="monitor-period" aria-label="조회 기간">{[[1, "오늘"], [7, "7일"], [30, "30일"]].map(([days, label]) => {
        const range = monitoringDateRange(today, days);
        const active = !datesOpen && filters.startDateInput === range.startDate && filters.endDateInput === range.endDate;
        return <button key={days} type="button" aria-pressed={active} onClick={() => { onPeriod(range); setDatesOpen(false); }}>{label}</button>;
      })}<button type="button" aria-expanded={datesOpen} aria-controls={`${id}-dates`} onClick={toggleDates}>기간 선택</button></div>
      <button type="button" className="monitor-date-label" aria-label="조회 날짜 변경" aria-expanded={datesOpen} aria-controls={`${id}-dates`} onClick={toggleDates}>{rangeLabel}<CalendarDays/></button>
      </div>
      <div className="monitor-select-group">
      <label className="monitor-select"><span>논조</span><AppSelect aria-label="논조" value={filters.tone} onChange={event => onChange("tone", event.target.value)}><option value="all">전체</option>{filters.tones.map(tone => <option key={tone}>{tone}</option>)}</AppSelect></label>
      <label className="monitor-select monitor-source"><span>언론사</span><AppSelect aria-label="언론사" value={filters.source} onChange={event => onChange("source", event.target.value)}><option value="all">전체</option>{filters.sources.map(source => <option key={source}>{source}</option>)}</AppSelect></label>
      <label className="monitor-select monitor-sort"><span>정렬</span><AppSelect aria-label="정렬" value={filters.viewMode} onChange={event => onChange("viewMode", event.target.value)}><option value="latest">최신순</option><option value="related">관련순</option></AppSelect></label>
      </div>
      {datesOpen && <form id={`${id}-dates`} className="monitor-custom-dates" onSubmit={apply}>
        <label>시작일<input type="date" value={filters.startDateInput} onInput={event => onChange("startDateInput", event.currentTarget.value)} onChange={event => onChange("startDateInput", event.target.value)}/></label>
        <label>종료일<input type="date" value={filters.endDateInput} onInput={event => onChange("endDateInput", event.currentTarget.value)} onChange={event => onChange("endDateInput", event.target.value)}/></label>
        <button className="monitor-command" type="submit"><Check aria-hidden="true" />적용</button>
      </form>}
    </section>
    <section className="monitor-results" aria-label="수집 기사 목록" aria-busy={isUpdating}>
      <header className="monitor-results-header">
        <div className="monitor-category-tabs" role="tablist" aria-label="기사 분류" ref={categoryTabs}>
          <button type="button" role="tab" aria-selected={filters.category === "all"} onClick={() => onChange("category", "all")}>전체 <b>{Object.values(categoryCounts).reduce((sum, n) => sum + n, 0)}</b></button>
          {tabs.map(item => <button key={item.key} type="button" role="tab" aria-selected={filters.category !== "all" && activeCategory === item.key} onClick={() => onChange("category", item.key)}>{item.label} <b>{categoryCounts[item.key]}</b></button>)}
        </div>
        {!phone && <button type="button" className="monitor-command monitor-export" onClick={exportCsv} disabled={!exportRows.length || isUpdating}><Download aria-hidden="true"/><span>{selectedRows.length ? `선택 ${selectedRows.length}건 CSV` : "CSV 내보내기"}</span></button>}
      </header>
      <div className="monitor-status-bar">
        <div className="monitor-scope">{scopeLabel && <button className="monitor-scope-chip" type="button" aria-label={`${scopeLabel} 필터 해제`} title={`${scopeLabel} · 필터 해제`} onClick={clearScope}><span>{scopeLabel}</span><X size={16} aria-hidden="true" /></button>}</div>
        <div className="monitor-loading" role="status" aria-live="polite">{isUpdating ? "검색 결과 확인 중" : ""}</div>
      </div>
      <div className="monitor-table-scroll" ref={scrollBox}>
        <table className="monitor-table"><caption className="sr-only">수집 기사 목록</caption><colgroup><col className="monitor-col-check"/><col className="monitor-col-time"/><col className="monitor-col-tone"/><col className="monitor-col-category"/><col className="monitor-col-publisher"/><col/><col className="monitor-col-action"/><col className="monitor-col-action"/><col className="monitor-col-expand"/></colgroup>
          <thead><tr><th className="monitor-check">{!phone && <PageCheckbox aria-label="현재 페이지 기사 전체 선택" checked={allSelected} mixed={someSelected && !allSelected} onChange={togglePage}/>}</th><th>작성 시간</th><th>논조</th><th>분류</th><th className="monitor-publisher-column">언론사</th><th className="monitor-title-column">기사 제목</th><th><Bookmark aria-label="스크랩"/></th><th><ExternalLink aria-label="원문"/></th><th><span className="sr-only">상세</span></th></tr></thead>
          <tbody>{pageRows.map((row, index) => {
            const key = rowKey(row);
            const open = expanded === key;
            const headline = displayHeadline(row);
            const safeLink = /^https?:\/\//i.test(row.link || "") ? row.link : "";
            const clock = timeLabel(row);
            const hasClock = /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(clock);
            const publishedAt = /^\d{4}-\d{2}-\d{2}$/.test(row.date || "") ? `${row.date}${hasClock ? `T${clock}:00+09:00` : ""}` : undefined;
            const relatedCount = Array.isArray(row.relatedArticles) ? row.relatedArticles.length : 0;
            const detailId = `${id}-row-${index}`;
            return <Fragment key={key}><tr className="monitor-article-row" data-selected={!phone && selected.has(key)} data-expanded={open}>
              <td className="monitor-check">{!phone && <input type="checkbox" aria-label={`${headline} 선택`} checked={selected.has(key)} onChange={() => toggle(key)}/>}</td>
              <td className="monitor-time"><time dateTime={publishedAt} title={[row.date, hasClock ? clock : ""].filter(Boolean).join(" ")}><small>{String(row.date || "").replaceAll("-", ".") || "날짜 미확인"}</small>{hasClock && <span className="monitor-clock">{clock}</span>}</time></td>
              <td className="monitor-tone-cell"><span className="monitor-tone" data-tone={row.tone}>{row.tone || "중립"}</span></td>
              <td className="monitor-category-cell">{monitoringCategoryLabel(row.category)}</td>
              <td className="monitor-publisher" title={resolvePublisher(row)}>{resolvePublisher(row)}</td>
              <td className="monitor-headline">{safeLink ? <a href={safeLink} target="_blank" rel="noopener noreferrer" title={headline} onClick={event => onOpenArticle(event, safeLink)}>{headline}</a> : <span>{headline}</span>}</td>
              <td className="monitor-action"><ScrapButton article={row} scrapped={isScrapped(row, scraps)} onScrapSaved={onScrapSaved}/></td>
              <td className="monitor-action">{safeLink && <a href={safeLink} target="_blank" rel="noopener noreferrer" aria-label="기사 열기" title="기사 열기" onClick={event => onOpenArticle(event, safeLink)}><ArrowUpRight/></a>}</td>
              <td className="monitor-expand"><button type="button" aria-label={relatedCount > 1 ? `기사 상세 및 묶음 ${relatedCount}건` : "기사 상세"} title={relatedCount > 1 ? `기사 상세 · 관련 ${relatedCount}건` : "기사 상세"} aria-expanded={open} aria-controls={detailId} onClick={() => setExpanded(open ? null : key)}>{open ? <ChevronDown/> : <ChevronRight/>}</button></td>
            </tr>{open && <tr className="monitor-detail-row"><td colSpan={9}><div id={detailId}><Details article={row} onFeedbackSaved={onFeedbackSaved}/></div></td></tr>}</Fragment>;
          })}</tbody>
        </table>
        {!pageRows.length && <div className="monitor-empty" role="status"><Search/><strong>{isUpdating ? "기사를 불러오고 있습니다." : "검색 조건에 맞는 기사가 없습니다."}</strong>{!isUpdating && <button className="monitor-command" type="button" onClick={reset}><RotateCcw/>초기화</button>}</div>}
      </div>
      <footer className="monitor-pagination">
        <span>{paginated.first} - {paginated.last} / {rows.length.toLocaleString("ko-KR")}{filters.viewMode === "related" ? "개 묶음" : "건"}</span>
        <nav aria-label="기사 페이지">
          <button type="button" className="monitor-icon" aria-label="이전 페이지" disabled={paginated.current === 1} onClick={() => goToPage(paginated.current - 1)}><ChevronLeft/></button>
          {pageNumbers.map(n => <button key={n} type="button" aria-label={`${n}페이지`} aria-current={paginated.current === n ? "page" : undefined} onClick={() => goToPage(n)}>{n}</button>)}
          <button type="button" className="monitor-icon" aria-label="다음 페이지" disabled={paginated.current === paginated.pages} onClick={() => goToPage(paginated.current + 1)}><ChevronRight/></button>
        </nav>
        <AppSelect aria-label="페이지당 기사 수" value={pageSize} onChange={event => goToPage(1, Number(event.target.value))}>{[10, 20, 50].map(n => <option key={n} value={n}>{n}개씩 보기</option>)}</AppSelect>
      </footer>
    </section>
  </main>;
}
