import { useState } from "react";
import { ChevronLeft, ChevronRight, RefreshCw } from "lucide-react";
import { dailyToneWindow, toneChartSeries, tonePanelStats } from "./toneTrendModel.js";

const shortDate = date => date.slice(-5).replace("-", "/");
const format = value => value.toLocaleString("ko-KR");
const choices = [{ key: "total", label: "전체" }, ...toneChartSeries];

export default function MobileToneBars({ rows = [], rangeKey = "", loading = false, error = "", onRetry, status }) {
  const [tone, setTone] = useState("total");
  const [cursor, setCursor] = useState({ key: "", offset: 0 });
  const { days, fromEnd, pages, max } = dailyToneWindow(rows, tone, cursor.key === rangeKey ? cursor.offset : 0);
  const move = offset => setCursor({ key: rangeKey, offset });
  const label = choices.find(item => item.key === tone).label;
  return <section className="panel mobile-tone-panel" aria-label="일별 논조 흐름" data-mobile-folder="일별 논조 흐름">
    <div className="mobile-tone-head">
      {status ? <span className="mobile-tone-status" role="status" aria-label="언론동향 갱신 상태">
        {status === "stale" ? <>이전 집계<button type="button" aria-label="다시 조회" title="다시 조회" onClick={onRetry}><RefreshCw aria-hidden="true"/></button></> : "갱신 중"}
      </span> : <small>{pages > 1 ? "합계 · 건" : "선택 기간 합계 · 건"}</small>}
      {!loading && !error && pages > 1 && <div className="mobile-tone-pager" role="group" aria-label="그래프 표시 구간">
        <button type="button" aria-label="이전 7일" disabled={fromEnd + 1 >= pages} onClick={() => move(fromEnd + 1)}><ChevronLeft aria-hidden="true"/></button>
        <span aria-live="polite">{pages - fromEnd} / {pages}</span>
        <button type="button" aria-label="다음 7일" disabled={!fromEnd} onClick={() => move(fromEnd - 1)}><ChevronRight aria-hidden="true"/></button>
      </div>}
    </div>
    <div className="mobile-tone-choices" role="group" aria-label="표시할 논조">
      {choices.map(item => <button type="button" key={item.key} aria-pressed={item.key === tone} disabled={loading || Boolean(error)} onClick={() => setTone(item.key)}>
        <span>{item.label}</span>{loading ? <i className="mobile-tone-placeholder" aria-hidden="true"/> : <b>{error ? "–" : format(tonePanelStats(rows, item.key).total)}</b>}
      </button>)}
    </div>
    {loading ? <div className="mobile-tone-pending" aria-hidden="true">{Array.from({length:7}, (_, i) => <i key={i}/>)}</div>
      : error ? <div className="mobile-tone-message" role="alert"><span>{error}</span><button type="button" onClick={onRetry}>다시 조회</button></div>
      : !days.length ? <p className="mobile-tone-message">선택 기간에 집계된 논조가 없습니다.</p>
      : <ol className="mobile-tone-bars" aria-label={label + " 날짜별 기사 수"}>
          {days.map(day => <li key={day.date} aria-label={shortDate(day.date) + " " + label + " " + format(day.count) + "건"}>
            <div aria-hidden="true"><b>{format(day.count)}</b><i style={{height: day.count ? Math.max(2, Math.round(day.count / max * 58)) : 0}}/></div>
            <small aria-hidden="true">{shortDate(day.date)}</small>
          </li>)}
        </ol>}
  </section>;
}
