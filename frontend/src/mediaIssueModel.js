import { collapsePortalArticleAliases } from "./articleAliases.js";
import { displayHeadline, resolvePublisher } from "./publisherIdentity.js";
import { issueEventEvidence, sameIssueEvent } from "./issueEventModel.js";
import { isDashboardPriorityArticle } from "./dashboardRisk.js";
import { hasSubstantiveOwnEvidence, isCreditOnlyCompanyReference, stripSourceCredits } from "./companyReference.js";

const OWN_NAME = /인카금융서비스|인카금융/i;
const CHANNEL_SUBJECT = /\bGA\b|보험\s*대리점|법인보험대리점|보험\s*설계사|모집질서|판매\s*수수료|정착지원금|보험\s*판매|1200\s*%/i;
const POLICY_ACTION = /정책|규제|법안|법령|보험업법|시행|제도|개편|개정|의무|감독|검사|제재|과징금|과태료|영업정지|등록취소|내부통제|불완전판매|부당승환|근로자성|대전환|분급|이연\s*수당/i;
const INSURANCE_AUTHORITY = /금융위원회|금융위|금융감독원|금감원|보험협회|보험대리점협회/;
const INSURANCE_POLICY_SUBJECT = /보험\s*(?:소비자|계약|판매|상품|모집)|보험금|보험료|실손|불완전판매|부당승환/;

export function isCompanyRelevantMediaArticle(article = {}) {
  if (["exclude", "제외"].includes(article.tone) || ["exclude", "제외"].includes(article.category)) return false;
  if (!isDashboardPriorityArticle(article)) return false;
  const raw = article.raw && typeof article.raw === "object" ? article.raw : {};
  const own = article.aiContext?.ownMentioned ?? article.ownMentioned ?? article.own_mentioned;
  const creditOnly = isCreditOnlyCompanyReference(article);
  if (!creditOnly && (own === true || hasSubstantiveOwnEvidence(article))) return true;
  const text = [article.title, article.description, article.summary, raw.title, raw.description, raw.content, raw.body]
    .filter(Boolean).map(stripSourceCredits).join(" ").replace(/<[^>]+>/g, " ");
  if (!creditOnly && own !== false && OWN_NAME.test(text)) return true;
  // Industry coverage belongs here only when it affects the company's sales
  // or regulatory environment, not merely because it is insurance news.
  return POLICY_ACTION.test(text) && (CHANNEL_SUBJECT.test(text)
    || (INSURANCE_AUTHORITY.test(text) && INSURANCE_POLICY_SUBJECT.test(text)));
}

export function mediaIssuePublisher(issue = {}) {
  return resolvePublisher({ ...issue, source: issue.representativeSource || issue.source });
}

export function mediaArticleUrl(article = {}) {
  try {
    const url = new URL(article.link || article.url || "");
    return /^https?:$/.test(url.protocol) ? url.href : "";
  } catch { return ""; }
}

export function mediaArticleKey(article = {}) {
  const href = mediaArticleUrl(article);
  if (href) {
    const url = new URL(href);
    for (const key of [...url.searchParams.keys()]) if (/^(utm_|fbclid$|gclid$)/i.test(key)) url.searchParams.delete(key);
    url.hash = "";
    url.searchParams.sort();
    return `${url.host.replace(/^www\./, "")}${url.pathname}${url.search}`;
  }
  return article.articleHash || article.article_hash || article.id || JSON.stringify([article.date, article.source, article.title]);
}

export function mediaIssueArticles(issue = {}) {
  const rows = issue.relatedArticles?.length ? issue.relatedArticles : [issue];
  const unique = new Map();
  for (const row of collapsePortalArticleAliases(rows)) {
    if (!row?.title) continue;
    const key = mediaArticleKey(row);
    if (!unique.has(key)) unique.set(key, row);
  }
  return [...unique.values()];
}

export function mediaArticleDate(article = {}) {
  if (/^\d{4}-\d{2}-\d{2}$/.test(article.date || "")) return [article.date, /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(article.time || "") ? article.time : ""].filter(Boolean).join(" ");
  const absolute = article.pubDate || article.pub_date;
  if (/(?:T|\s)\d{2}:\d{2}.*(?:Z|[+-]\d{2}:?\d{2})$/i.test(absolute || "") && Number.isFinite(Date.parse(absolute))) return new Date(absolute).toLocaleString("sv-SE", { timeZone: "Asia/Seoul", hour12: false }).slice(0, 16);
  if (/^\d{4}-\d{2}-\d{2}$/.test(absolute || "")) return absolute;
  return "날짜 미확인";
}

export function mediaIssuePage(rows, { query = "", sort = "latest", page = 1, size = 10 } = {}) {
  const needle = query.trim().toLocaleLowerCase();
  const selected = rows.filter(row => !needle || `${displayHeadline(row)} ${resolvePublisher(row)}`.toLocaleLowerCase().includes(needle));
  selected.sort((a, b) => {
    const aDate = mediaArticleDate(a), bDate = mediaArticleDate(b);
    const missingA = aDate === "날짜 미확인", missingB = bDate === "날짜 미확인";
    if (missingA !== missingB) return missingA ? 1 : -1;
    const delta = aDate.localeCompare(bDate);
    return (sort === "oldest" ? delta : -delta) || mediaArticleKey(a).localeCompare(mediaArticleKey(b));
  });
  const limit = Math.max(1, Math.min(100, Math.trunc(Number(size) || 10)));
  const pages = Math.max(1, Math.ceil(selected.length / limit));
  const current = Math.max(1, Math.min(pages, Number(page) || 1));
  return { rows: selected.slice((current - 1) * limit, current * limit), total: selected.length, pages, current, start: selected.length ? (current - 1) * limit + 1 : 0, end: Math.min(current * limit, selected.length) };
}

export function mediaIssuesMeta(issues = []) {
  const keys = new Set(issues.flatMap(issue => mediaIssueArticles(issue).map(mediaArticleKey)));
  return `이슈 ${issues.length}개 · 기사 ${keys.size.toLocaleString("ko-KR")}건`;
}

export function mediaIssueLatestDate(issue = {}) {
  const members = Array.isArray(issue.relatedArticles) ? issue.relatedArticles.filter(row => row?.title) : [];
  return [issue, ...members].map(mediaArticleDate).filter(value => value !== "날짜 미확인").sort().at(-1) || "날짜 미확인";
}

export function sortMediaIssues(issues = [], sort = "latest") {
  const tones = { negative: 3, "부정": 3, caution: 2, "주의": 2, neutral: 1, "중립": 1, positive: 0, "긍정": 0 };
  return issues.map(issue => ({ issue, latest: mediaIssueLatestDate(issue),
    risk: Math.max(tones[issue.tone] ?? 1, ...(issue.relatedArticles || []).map(row => tones[row.tone] ?? 1)),
    relevance: Number(issue.relevanceScore) || 0, key: issue.eventKey || mediaArticleKey(issue) }))
    .sort((a, b) => {
      if (sort === "risk" && a.risk !== b.risk) return b.risk - a.risk;
      if (sort === "related" && a.relevance !== b.relevance) return b.relevance - a.relevance;
      const unknownA = a.latest === "날짜 미확인", unknownB = b.latest === "날짜 미확인";
      if (unknownA !== unknownB) return unknownA ? 1 : -1;
      const date = a.latest.localeCompare(b.latest);
      return (sort === "oldest" ? date : -date) || a.key.localeCompare(b.key);
    }).map(row => row.issue);
}

const names = [
  ["인카금융서비스", "인카금융서비스|인카금융|인카"], ["에이플러스에셋", "에이플러스에셋|에이플러스"],
  ["프라임에셋", "프라임에셋"], ["한화생명금융서비스", "한화생명금융서비스"],
  ["글로벌금융판매", "글로벌금융판매"], ["지에이코리아", "지에이코리아|GA코리아"],
];
const canonicalName = value => names.find(([, pattern]) => new RegExp(`^(?:${pattern})$`, "i").test(value))?.[0] || "";
const namePattern = names.map(([, pattern]) => pattern).join("|");
const rankPatterns = [1, 2, 3].map(rank => [new RegExp(`${rank}\\s*위\\s*(${namePattern})`, "i"), new RegExp(`(${namePattern})(?:(?![1-3]\\s*위).){0,28}?${rank}\\s*위`, "i")]);

function isSeparateBrandRisk(article = {}) {
  const title = String(article.title || "");
  return /브랜드\s*평판|GA\s*평판/i.test(title) && (["부정", "negative"].includes(article.tone)
    || /보험사기|횡령|제재|불법|과징금|영업정지|압수수색|기소|유출|논란|의혹|적자/.test(title));
}

export function brandEventEvidence(article = {}) {
  const title = displayHeadline(article).normalize("NFKC");
  const summary = String(article.summary || article.description || "").slice(0, 800).normalize("NFKC");
  if (isSeparateBrandRisk(article)) return null;
  if (!/브랜드\s*평판|GA\s*평판/i.test(title) || !/보험대리점|\bGA\b/i.test(title)) return null;
  const monthText = /\d{1,2}\s*월/.test(title) ? title : summary;
  const months = [...new Set([...monthText.matchAll(/(?:^|[^\d])(1[0-2]|0?[1-9])\s*월/g)].map(match => Number(match[1])))];
  if (months.length !== 1) return null;
  const month = months[0];
  const explicitYear = monthText.match(/(20\d{2})\s*년\s*\d{1,2}\s*월/)?.[1];
  const published = mediaArticleDate(article).match(/^(20\d{2})-(\d{2})/);
  if (!explicitYear && !published) return null;
  const year = Number(explicitYear || published[1]) - (!explicitYear && month > Number(published[2]) ? 1 : 0);
  const text = `${title} ${summary}`;
  const issuer = text.includes("한국기업평판연구소") ? "한국기업평판연구소" : text.match(/([가-힣A-Za-z]{2,24}(?:연구소|연구원|평가원))/)?.[1] || "";
  const ranks = rankPatterns.map(patterns => canonicalName(patterns.map(pattern => text.match(pattern)?.[1]).find(Boolean) || ""));
  const ordered = summary.split(/전체\s*순위는/)[1];
  if (ordered && ranks.filter(Boolean).length < 2) {
    const order = [...ordered.matchAll(new RegExp(namePattern, "g"))].map(match => canonicalName(match[0]));
    [...new Set(order)].slice(0, 3).forEach((name, index) => { if (!ranks[index]) ranks[index] = name; });
  }
  return { base: `ga-brand:${year}-${String(month).padStart(2, "0")}`, issuer, ranks, label: `${year}년 ${month}월 독립 보험대리점 브랜드평판` };
}

export function coalesceMediaEvents(groups = []) {
  const partitions = [];
  const rebuild = (group, members) => {
    const representative = members.find(row => mediaArticleKey(row) === mediaArticleKey(group)) || members[0];
    const sources = [...new Set(members.map(member => resolvePublisher(member)))];
    return { ...representative, eventKey: undefined, eventLabel: undefined, relatedArticles: members,
      relatedCount: members.length, clusterSize: members.length, relatedSourceCount: sources.length, relatedSources: sources };
  };
  for (const group of groups) {
    const original = group.relatedArticles?.length ? group.relatedArticles : [group];
    const other = [];
    for (const member of original) {
      const evidence = brandEventEvidence(member);
      if (evidence) { partitions.push({ group: rebuild(group, [member]), evidence: [evidence] }); continue; }
      const seed = issueEventEvidence(member);
      const match = other.find(items => items.every(item => sameIssueEvent(item.seed, seed)));
      if (match) match.push({ member, seed });
      else other.push([{ member, seed }]);
    }
    for (const items of other) partitions.push({ group: rebuild(group, items.map(item => item.member)) });
  }
  const anchors = new Map();
  for (const partition of partitions) for (const item of partition.evidence || []) {
    if (!item.issuer || !item.ranks[0] || !item.ranks[1]) continue;
    const key = JSON.stringify([item.base, ...item.ranks.slice(0, 2)]);
    if (!anchors.has(key)) anchors.set(key, new Map());
    const issuers = anchors.get(key);
    if (!issuers.has(item.issuer)) issuers.set(item.issuer, new Set());
    issuers.get(item.issuer).add(item.ranks[2]);
  }
  const merged = new Map();
  const output = [];
  for (const partition of partitions) {
    const evidence = partition.evidence || [];
    const issuers = [...new Set(evidence.map(item => item.issuer).filter(Boolean))];
    let issuer = issuers.length === 1 ? issuers[0] : "";
    if (!issuers.length && evidence.length) {
      // Missing issuer text can join only an unambiguous, explicitly sourced result with two matching ranks.
      const matches = new Set();
      for (const item of evidence) {
        const verified = anchors.get(JSON.stringify([item.base, ...item.ranks.slice(0, 2)]));
        for (const [name, thirdRanks] of verified || []) if (!item.ranks[2] || thirdRanks.has("") || thirdRanks.has(item.ranks[2])) matches.add(name);
      }
      const candidates = [...matches];
      if (candidates.length === 1) issuer = candidates[0];
    }
    if (!issuer || !evidence.length) { output.push(partition.group); continue; }
    const eventKey = `${evidence[0].base}:${issuer}`;
    const candidates = merged.get(eventKey) || [];
    const previous = candidates.find(candidate => candidate.evidence.every(a => evidence.every(b => a.ranks.every((rank, index) => !rank || !b.ranks[index] || rank === b.ranks[index]))));
    if (previous) {
      previous.group.relatedArticles.push(...partition.group.relatedArticles);
      previous.evidence.push(...evidence);
      const identity = { eventKey: previous.group.eventKey, eventLabel: previous.group.eventLabel };
      Object.assign(previous.group, rebuild(previous.group, previous.group.relatedArticles), identity);
    }
    else {
      const group = { ...partition.group, relatedArticles: [...partition.group.relatedArticles],
        eventKey: candidates.length ? `${eventKey}:${mediaArticleKey(partition.group)}` : eventKey, eventLabel: evidence[0].label };
      candidates.push({ group, evidence: [...evidence] }); merged.set(eventKey, candidates); output.push(group);
    }
  }
  return output;
}
