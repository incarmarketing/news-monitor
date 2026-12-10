import { useEffect, useState } from "react";
import { RelatedArticlesDrawer } from "./MediaIssueDigest.jsx";
import MediaSkeleton from "./MediaSkeleton.jsx";
import { parseCoverage, resolveCoverage } from "./alertCoverage.js";
import { loadMediaArticleRange } from "./mediaRange.js";

export default function AlertCoverage({ selection, onClose }) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState(null);
  useEffect(() => {
    const range = parseCoverage(selection);
    if (!range) {
      setResult({ error: "관련 보도 링크가 올바르지 않습니다." });
      return;
    }
    let active = true;
    loadMediaArticleRange({ ...range, force: attempt > 0 }).then(({ articles }) => {
      if (!active) return;
      const resolved = resolveCoverage(articles, range.ids);
      const missing = range.ids.length - resolved.rows.length;
      setResult(resolved.rows.length
        ? { ...resolved, notice: missing ? "통합되거나 조회되지 않는 기사가 있습니다." : "" }
        : { error: "연결된 기사를 찾을 수 없습니다.", retry: true });
    }).catch(() => {
      if (active) setResult({ error: "관련 보도를 불러오지 못했습니다.", retry: true });
    });
    return () => { active = false; };
  }, [selection, attempt]);

  const placeholder = !result ? <div className="alert-coverage-state" aria-busy="true"><MediaSkeleton kind="issues" /></div>
    : result.error && <div className="alert-coverage-state media-related-empty" role="status">
      <span>{result.error}</span>
      {result.retry && <button type="button" onClick={() => { setResult(null); setAttempt(a => a + 1); }}>다시 시도</button>}
    </div>;
  return <RelatedArticlesDrawer issue={result?.issue || { eventLabel: "관련 보도" }} rows={result?.rows || []}
    onClose={onClose} placeholder={placeholder} notice={result?.notice} />;
}
