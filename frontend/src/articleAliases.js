import { displayHeadline, isPublisherPortal, UNKNOWN_PUBLISHER } from "./publisherIdentity.js";

const TRUNCATED = /(?:\.{3}|…)\s*$/;
const MIN_PREFIX_LENGTH = 24;
const LATE_PREFIX_LENGTH = 30;
const LATE_WINDOW = 6 * 60 * 60000;
const EDITION_MARKER = /[①-⑳]|\[\s*(?:속보|종합|단독)\s*\]/;
const MONTHLY = /^\[\d{1,2}월 [^\]]{0,40}m\s*\/\s*s\]/;
const normalize = value => value.normalize("NFKC").toLowerCase().replace(/[‘’]/g, "'").replace(/[“”]/g, '"').replace(/\s+/g, " ").replace(/\s*·\s*/g, "·").trim();
const prefix = value => normalize(value.replace(TRUNCATED, "")).replace(/[^\p{L}\p{N}]/gu, "");

function isArticleLink(value) {
  try {
    const url = new URL(value);
    const path = decodeURIComponent(url.pathname);
    return /^https?:$/.test(url.protocol) && !/\.(?:jpe?g|png|gif|webp|svg|avif|mp4)$|\/(?:img_view|image_view|photo_view|image_popup)\.(?:html?|php)$/i.test(path);
  } catch {
    return false;
  }
}

function publicationTimestamp(row) {
  const value = String(row.pubDate || row.pub_date || "");
  if (!/(?:T|\s)\d{2}:\d{2}.*(?:Z|[+-]\d{2}:?\d{2})$/i.test(value)) return null;
  const stamp = Date.parse(value);
  return Number.isFinite(stamp) ? stamp : null;
}

function sameEdition(a, b) {
  if (a.stamp === null || b.stamp === null) return a.normalized.length >= 20;
  const delta = Math.abs(a.stamp - b.stamp);
  if (a.normalized.length < 20) return a.prefix.length >= 8 && delta <= 5000;
  const series = EDITION_MARKER.test(a.title + b.title);
  const monthly = MONTHLY.test(a.normalized);
  if (!series && !monthly && a.stamp < b.stamp && a.prefix.length >= LATE_PREFIX_LENGTH) return delta < LATE_WINDOW;
  return delta < (!series && (a.stamp < b.stamp || monthly) ? 180 : 30) * 60000;
}

function lateExtension(portal, original) {
  const elapsed = original.stamp - portal.stamp;
  if (elapsed <= 0 || elapsed >= LATE_WINDOW || EDITION_MARKER.test(portal.title) || MONTHLY.test(portal.normalized)) return false;
  const stem = original.normalized.replace(TRUNCATED, "").trimEnd();
  return portal.normalized.startsWith(stem) && /^[가-힣]{1,3}['"]?$/.test(portal.normalized.slice(stem.length));
}

// Match a publication number only on its publisher's exact article path.
export function indexedPublisherKey(link) {
  const match = /^https?:\/\/([a-zA-Z0-9.-]+)\/news\/articleView\.html\?idxno=([0-9]+)(?:#.*)?$/.exec(link);
  if (match) return match[1].toLowerCase() + ":" + match[2];
  // Naver carries view.php?idx=N, the publisher's own page is /news/N.
  const value = /^https?:\/\/(?:www\.|m\.)?thevaluenews\.co\.kr\/news\/(?:view\.php\?idx=)?([0-9]{4,})(?:#.*)?$/i.exec(link);
  if (value) return "thevaluenews.co.kr:" + value[1];
  const nocut = /^https?:\/\/(?:www\.|m\.)?nocutnews\.co\.kr\/news\/([0-9]{5,})(?:\?utm_[^#]*)?(?:#.*)?$/i.exec(link);
  return nocut ? "nocutnews.co.kr:" + nocut[1] : "";
}

function publisherPriority(row) {
  const reviewed = row._feedback_applied || row.raw?._feedback_applied;
  // A search copy often carries only its headline, so it cannot support a tone.
  const evidence = row.aiContext?.evidence;
  const read = evidence && !prefix(row.title || "").includes(prefix(evidence));
  return (reviewed ? 8 : 0) + (["negative", "부정"].includes(row.tone) ? 4 : 0) + (read ? 2 : 0)
    + (row.link.startsWith("https://") ? 1 : 0);
}

function collapsePublisherCopies(rows) {
  const indices = new Map();
  const result = [];
  for (const row of rows) {
    const key = indexedPublisherKey(row.link);
    if (!key || !indices.has(key)) {
      if (key) indices.set(key, result.length);
      result.push(row);
      continue;
    }
    const index = indices.get(key);
    const current = result[index];
    const [first, second] = publisherPriority(row) > publisherPriority(current) ? [row, current] : [current, row];
    const aliases = new Map();
    for (const alias of [...(first.articleAliases || []), ...(second.articleAliases || [])]) {
      aliases.set([alias.articleHash, alias.link].join(":"), alias);
    }
    if (second.link !== first.link) {
      const articleHash = second.articleHash || second.article_hash || second.id || "";
      aliases.set([articleHash, second.link].join(":"), { articleHash, link: second.link });
    }
    result[index] = { ...first, articleAliases: [...aliases.values()] };
  }
  return result;
}

export function collapsePortalArticleAliases(rows) {
  rows = collapsePublisherCopies(rows);
  const registered = new Map();
  for (const row of rows) {
    if (!row.articleAliases?.length || !isArticleLink(row.link) || isPublisherPortal(row.link)) continue;
    for (const alias of row.articleAliases) {
      if (!alias.link || !isPublisherPortal(alias.link)) continue;
      const conflict = registered.has(alias.link) && registered.get(alias.link) !== row.link;
      registered.set(alias.link, conflict ? null : row.link);
    }
  }
  const removed = new Set();
  const groups = new Map();
  for (const row of rows) {
    if (registered.has(row.link)) {
      if (registered.get(row.link)) removed.add(row);
      continue;
    }
    if (!row.source || row.source === UNKNOWN_PUBLISHER || isPublisherPortal(row.source)
      || !/^\d{4}-\d{2}-\d{2}$/.test(row.date || "") || !isArticleLink(row.link)) continue;
    const title = displayHeadline(row);
    const stamp = publicationTimestamp(row);
    const entry = { row, title, normalized: normalize(title), prefix: prefix(title), truncated: TRUNCATED.test(title), stamp, minute: stamp === null ? null : Math.floor(stamp / 60000) };
    if (entry.normalized.length < 8) continue;
    const key = JSON.stringify([row.date, row.source]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(entry);
  }
  const replacements = new Map();
  for (const entries of groups.values()) {
    const feeds = entries.filter(entry => isPublisherPortal(entry.row.link));
    if (!feeds.length) continue;
    const delayed = new Map();
    const exact = new Map();
    const timed = new Map();
    const quoted = new Map();
    for (const entry of entries.filter(item => !isPublisherPortal(item.row.link))) {
      if (!entry.truncated) {
        if (!exact.has(entry.normalized)) exact.set(entry.normalized, []);
        exact.get(entry.normalized).push(entry);
      }
      if (entry.stamp !== null && entry.prefix.length >= 16) {
        const key = entry.stamp + ":" + entry.normalized;
        if (!quoted.has(key)) quoted.set(key, []);
        quoted.get(key).push(entry);
      }
      if (entry.minute !== null && entry.prefix.length >= MIN_PREFIX_LENGTH) {
        const key = `${entry.minute}:${Number(entry.truncated)}:${entry.prefix.slice(0, MIN_PREFIX_LENGTH)}`;
        if (!timed.has(key)) timed.set(key, []);
        timed.get(key).push(entry);
        if (entry.truncated && entry.prefix.length >= LATE_PREFIX_LENGTH) {
          const stem = entry.prefix.slice(0, LATE_PREFIX_LENGTH);
          if (!delayed.has(stem)) delayed.set(stem, []);
          delayed.get(stem).push(entry);
        }
      }
    }
    const matches = new Map();
    for (const portal of feeds) {
      // Complete, long headlines plus one unique publisher original can survive delayed RSS indexing.
      const complete = portal.truncated ? [] : (exact.get(portal.normalized) || []);
      if (complete.length > 1) continue;
      const candidates = new Set(complete.filter(original => sameEdition(portal, original)));
      if (!portal.truncated && portal.stamp !== null) {
        for (const original of delayed.get(portal.prefix.slice(0, LATE_PREFIX_LENGTH)) || []) {
          if (lateExtension(portal, original)) candidates.add(original);
        }
        for (const quote of portal.normalized.matchAll(/['"]/g)) {
          const key = portal.stamp + ":" + portal.normalized.slice(0, quote.index).trimEnd();
          for (const original of quoted.get(key) || []) candidates.add(original);
        }
      }
      if (portal.minute !== null && portal.prefix.length >= MIN_PREFIX_LENGTH) {
        // Minute-rounded publisher times can straddle an RSS timestamp's minute boundary.
        for (const minute of [portal.minute - 1, portal.minute, portal.minute + 1]) {
          for (const original of timed.get(`${minute}:${Number(!portal.truncated)}:${portal.prefix.slice(0, MIN_PREFIX_LENGTH)}`) || []) {
            const shorter = portal.truncated ? portal : original;
            const longer = portal.truncated ? original : portal;
            if (Math.abs(portal.stamp - original.stamp) < 60000 && longer.prefix.startsWith(shorter.prefix)) candidates.add(original);
            if (candidates.size > 1) break;
          }
          if (candidates.size > 1) break;
        }
      }
      if (candidates.size !== 1) continue;
      const original = [...candidates][0];
      if (!matches.has(original)) matches.set(original, []);
      matches.get(original).push(portal);
    }
    for (const [original, portals] of matches) {
      // A truncated original must not join two distinct follow-up headlines.
      const fullTitles = new Set(portals.filter(item => !item.truncated).map(item => item.normalized));
      if (fullTitles.size > 1 || (original.truncated && !fullTitles.size)) continue;
      const aliases = new Map();
      for (const { row } of [original, ...portals]) {
        for (const alias of [...(row.articleAliases || []), ...(row === original.row ? [] : [{ articleHash: row.articleHash || row.id || "", link: row.link }])]) {
          aliases.set(`${alias.articleHash || ""}:${alias.link || ""}`, alias);
        }
      }
      const title = original.truncated ? portals.find(item => !item.truncated).title : original.row.title;
      replacements.set(original.row, { ...original.row, title, articleAliases: [...aliases.values()] });
      portals.forEach(item => removed.add(item.row));
    }
    const variants = new Map();
    for (const entry of feeds) {
      if (removed.has(entry.row) || entry.truncated || entry.minute === null || entry.normalized.length < 20) continue;
      const key = JSON.stringify([entry.minute, entry.normalized]);
      if (!variants.has(key)) variants.set(key, []);
      variants.get(key).push(entry);
    }
    for (const group of variants.values()) {
      const canonical = [...group].sort((a, b) => a.row.link < b.row.link ? -1 : a.row.link > b.row.link ? 1 : 0)[0];
      const aliases = new Map();
      for (const { row } of group) {
        for (const alias of [...(row.articleAliases || []), ...(row.link === canonical.row.link ? [] : [{ articleHash: row.articleHash || row.article_hash || row.id || '', link: row.link }])]) {
          aliases.set(`${alias.articleHash || ''}:${alias.link || ''}`, alias);
        }
        if (row.link !== canonical.row.link) removed.add(row);
      }
      if (group.length > 1) replacements.set(canonical.row, { ...canonical.row, articleAliases: [...aliases.values()] });
    }
  }
  return rows.filter(row => !removed.has(row)).map(row => replacements.get(row) || row);
}
