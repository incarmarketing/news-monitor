import { loadArticleRange } from "./liveData.js";

export function createMediaRangeLoader(readRange = loadArticleRange, now = Date.now) {
  const cache = new Map();
  return ({ startDate, endDate, revision = "", force = false, verifyEmpty = false }) => {
    const rangeKey = [startDate, endDate, ""].join(":");
    const key = rangeKey + revision;
    let cached = cache.get(key);
    // The first snapshot can arrive while the same date-only query is in flight.
    // Never relabel completed data or share across two known revisions.
    if (!cached && revision && cache.get(rangeKey)?.completedAt === null) {
      cached = cache.get(rangeKey);
      cache.delete(rangeKey);
      cached.key = key;
      cache.set(key, cached);
    }
    if (cached?.completedAt === null) {
      if (verifyEmpty) cached.verifyEmpty = true;
      return cached.promise;
    }
    if (!force && cached && now() - cached.completedAt < 120000) return cached.promise;
    const entry = { key, verifyEmpty, completedAt: null };
    const discard = () => { if (cache.get(entry.key) === entry) cache.delete(entry.key); };
    const fetchRange = () => readRange({ startDate, endDate, maxRows: 20000, requireComplete: true });
    entry.promise = Promise.resolve().then(fetchRange)
      .then(articles => entry.verifyEmpty && !articles.length ? fetchRange() : articles)
      .then(articles => {
        entry.completedAt = now();
        // A valid zero is displayable, but should not mask new articles on re-entry.
        if (!articles.length) discard();
        return { articles, startDate, endDate, loadedAt: entry.completedAt };
      })
      .catch(error => { discard(); throw error; });
    cache.delete(key);
    cache.set(key, entry);
    if (cache.size > 4) cache.delete(cache.keys().next().value);
    return entry.promise;
  };
}

export const loadMediaArticleRange = createMediaRangeLoader();
