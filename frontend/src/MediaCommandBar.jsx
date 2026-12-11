import { useId, useState } from "react";
import { CalendarDays, Check, Download } from "lucide-react";

export default function MediaCommandBar({ days = 30, range = { start: "", end: "" }, onRangeChange, onApply, onDownload, disabled = false, downloadDisabled = false, compact = false }) {
  const [datesOpen, setDatesOpen] = useState(false);
  const rangeId = useId();
  const apply = days => { onApply?.(days); setDatesOpen(false); };
  return <header className="page-title media-command-panel">
    <h1>언론동향</h1>
    <div className="media-range-actions">
      {[7, 30, 90].map(value => <button key={value} type="button" className={`ghost-button compact-button ${days === value ? "active" : ""}`} aria-pressed={days === value} disabled={disabled} onClick={() => apply(value)}>{value}일</button>)}
      {compact && <button className="ghost-button media-calendar" type="button" disabled={disabled} aria-label="기간 직접 선택" aria-controls={rangeId} aria-expanded={datesOpen} onClick={() => setDatesOpen(!datesOpen)}><CalendarDays aria-hidden="true"/></button>}
    </div>
    {(!compact || datesOpen) && <div className="media-range-panel" id={rangeId}>
      <label><span className="sr-only">시작 기준일</span><input type="date" value={range.start} disabled={disabled} onChange={event => onRangeChange?.(current => ({ ...current, start: event.target.value }))} /></label>
      <span aria-hidden="true">~</span>
      <label><span className="sr-only">종료 기준일</span><input type="date" value={range.end} disabled={disabled} onChange={event => onRangeChange?.(current => ({ ...current, end: event.target.value }))} /></label>
      <button type="button" className="primary-button" disabled={disabled} onClick={() => apply()}><Check />적용</button>
    </div>}
    {!compact && <button type="button" className="ghost-button media-export" disabled={disabled || downloadDisabled} onClick={onDownload}><Download />다운로드</button>}
  </header>;
}
