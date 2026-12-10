import { issueEventEvidence, sameIssueEvent } from "./issueEventModel.js";
import { mediaArticleKey, mediaArticleUrl, mediaIssueArticles } from "./mediaIssueModel.js";

const day = 86400000;
const prefix = row => String(row.articleHash || "").slice(0, 32);
const linked = row => {
  const href = mediaArticleUrl(row);
  if (!href) return false;
  const url = new URL(href);
  return !url.username && !url.password;
};

// Freeze the selection, not a search term. The first id is always the alert's story.
export function coverageSelections({ leads, rows }) {
  const stories = mediaIssueArticles({ relatedArticles: rows.filter(linked).map(row => {
    const time = Date.parse(row.pub_date);
    return { ...row, date: Number.isFinite(time) ? new Date(time + 9 * 3600000).toISOString().slice(0, 10) : "" };
  }).filter(row => row.date && /^[a-f0-9]{64}$/.test(row.articleHash)) });
  const byLink = new Map();
  for (const row of stories) {
    for (const ref of [row, ...(row.articleAliases || [])]) {
      if (linked(ref)) byLink.set(mediaArticleKey(ref), row);
    }
  }
  const selections = [];
  for (const [key, original, link] of leads) {
    const lead = byLink.get(mediaArticleKey({ link: original })) || byLink.get(mediaArticleKey({ link }));
    if (!lead) continue;
    const evidence = issueEventEvidence(lead);
    const matches = stories.filter(row => row !== lead && sameIssueEvent(evidence, issueEventEvidence(row)));
    if (!matches.length) continue;
    const group = [lead, ...matches].slice(0, 48);
    const dates = group.map(row => row.date).sort();
    selections.push([key, [dates[0], dates.at(-1), ...group.map(prefix)].join(".")]);
  }
  return selections;
}

export function parseCoverage(value) {
  if (!value || value.length > 1605) return null;
  const [startDate, endDate, ...ids] = value.split(".");
  if (ids.length < 2 || ids.length > 48 || new Set(ids).size !== ids.length ||
      !ids.every(id => /^[0-9a-f]{32}$/.test(id))) return null;
  for (const date of [startDate, endDate]) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !Number.isFinite(Date.parse(date)) ||
        new Date(date).toISOString().slice(0, 10) !== date) return null;
  }
  const span = Date.parse(endDate) - Date.parse(startDate);
  return span >= 0 && span <= 6 * day ? { startDate, endDate, ids } : null;
}

export function resolveCoverage(articles, ids) {
  const index = new Map();
  for (const row of articles.filter(linked)) {
    for (const ref of [row, ...(row.articleAliases || [])]) {
      const id = prefix(ref);
      const existing = index.get(id);
      if (!existing || (mediaArticleKey(existing) === mediaArticleKey(row) && row.link.length < existing.link.length)) {
        index.set(id, row);
      }
    }
  }
  const selected = ids.map(id => index.get(id)).filter(Boolean);
  const rows = selected.length ? mediaIssueArticles({ relatedArticles: selected }) : [];
  return { rows, issue: index.get(ids[0]) || { eventLabel: "관련 보도" } };
}
