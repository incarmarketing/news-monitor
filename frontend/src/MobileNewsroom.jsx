import { useEffect, useRef, useState } from "react";
import { Bookmark, ChartNoAxesColumn, ChevronRight, FileText, House, Landmark, LayoutGrid, Newspaper, Star, TrendingUp, X } from "lucide-react";
import { buildDashboardCompositionRows } from "./dashboardRisk.js";

const icons = { overview: House, monitoring: Newspaper, media: ChartNoAxesColumn, clipping: Bookmark, regulators: Landmark, scraps: Star, reports: FileText, stocks: TrendingUp };
const primary = new Set(["overview", "monitoring", "media", "clipping"]);

export function MobileNavIcon({ section }) {
  const Icon = icons[section];
  return primary.has(section) ? <Icon className="mobile-nav-icon" aria-hidden="true"/> : null;
}

export function MobileMore({ items, active, navigate }) {
  const moreItems = items.filter(item => !primary.has(item.id) && item.id !== "management");
  const dialog = useRef(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const phone = window.matchMedia("(max-width: 760px)");
    const onResize = () => { if (!phone.matches) dialog.current?.close(); };
    phone.addEventListener("change", onResize);
    return () => phone.removeEventListener("change", onResize);
  }, []);
  return <>
    <button type="button" className="mobile-more-trigger" data-current={moreItems.some(item => item.id === active)} aria-haspopup="dialog" aria-expanded={open} onClick={() => { dialog.current.showModal(); setOpen(true); }}><LayoutGrid aria-hidden="true"/><span>더보기</span></button>
    <dialog className="mobile-menu-sheet" ref={dialog} aria-label="더보기" onClose={() => setOpen(false)} onClick={event => { if (event.target === dialog.current) dialog.current.close(); }}>
      <div><header><strong>더보기</strong><button type="button" aria-label="닫기" onClick={() => dialog.current.close()}><X/></button></header>
        {moreItems.map(item => {
          const Icon = icons[item.id];
          return <button type="button" key={item.id} data-mobile-section={item.id} aria-current={active === item.id ? "page" : undefined} onClick={() => { dialog.current.close(); navigate(item.id); }}><Icon aria-hidden="true"/><span>{item.id === "stocks" ? "주가·시장" : item.label}</span><ChevronRight aria-hidden="true"/></button>;
        })}
      </div>
    </dialog>
  </>;
}

export function MobileVolumeChart({ rows, loading }) {
  const days = rows.slice(-7).map(row => ({ date: row.date, count: buildDashboardCompositionRows([row]).reduce((sum, category) => sum + category.value, 0) }));
  const max = Math.max(1, ...days.map(row => row.count));
  return <div className="mobile-volume" aria-label="최근 7일 기사 수">
    {loading ? <ol className="volume-skeleton" aria-hidden="true">{Array.from({length: 7}, (_, i) => <li key={i}><i/></li>)}</ol> : !days.length ? <span>집계 자료 없음</span> : <ol>{days.map(day => <li key={day.date} title={day.date + " · " + day.count + "건"} aria-label={day.date + " 기사 " + day.count + "건"}>
      <b>{day.count}</b><i aria-hidden="true" style={{height: Math.round(day.count / max * 52) + "px"}}/><small>{day.date.slice(-2)}</small>
    </li>)}</ol>}
  </div>;
}

export function MobileFacts({ values }) {
  return <dl className="mobile-facts">{values.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{Number(value).toLocaleString("ko-KR")}<small>건</small></dd></div>)}</dl>;
}
