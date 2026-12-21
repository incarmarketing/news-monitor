'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { inspect, runBatch, kind, retryAfter } = require('./probe.cjs');
const { validate, readResults } = require('./transfer.cjs');

const row = { id: 1, revision: 0, url: 'https://news.google.com/rss/articles/abcdefghijkl?oc=5' };
const items = Array.from({ length: 5 }, (_, id) => ({ ...row, id }));
const stats = { total: 4674, prior: 674, resolved: 674, pending: 4000, manual: 0 };

test('input is a bounded batch of unique Google rows from the fixed snapshot', () => {
  validate({ stats, batch: items });
  for (const batch of [[row, row], [{ ...row, url: 'https://example.com/' }], Array(21).fill(row)]) {
    assert.throws(() => validate({ stats, batch }));
  }
  assert.throws(() => validate({ stats: { ...stats, pending: 3999 }, batch: [] }));
});

test('feed and image destinations do not include ordinary news with feed referrers', () => {
  const check = path => kind(new URL('https://example.org' + path));
  assert.equal(check('/feed/1234'), 'feed');
  assert.equal(check('/ko/%66eeds/1234'), 'feed');
  assert.equal(check('/logo.png?src=article'), 'media');
  assert.equal(check('/tools/image_popup.html?id=321'), 'media');
  assert.equal(check('/news/feed/1'), 'review');
  assert.equal(check('/article/view/1234?src=/feed/'), 'other');
});

test('honor both forms of Retry-After', () => {
  const now = Date.UTC(2026, 11, 21);
  const until = new Date(now + 3600000);
  assert.equal(retryAfter('3600', now), until.toISOString());
  assert.equal(retryAfter(until.toUTCString(), now), until.toISOString());
  assert.equal(retryAfter('not-a-date', now), null);
});

test('submit partial work before rate limiting; no more navigation after 429', async () => {
  const page = new EventEmitter();
  page.route = async () => {};
  page.goto = async () => page.emit('response', {
    request: () => ({isNavigationRequest: () => true}),
    status: () => 429, headers: () => ({'retry-after': '1200'}),
  });
  page.close = async () => {};
  const saved = [], sleeps = [];
  await runBatch(items, item => item.id === 0
    ? { outcome: 'resolved', target: 'https://example.org/1', kind: 'other' }
    : inspect({newPage: async () => page}, item), e => saved.push(e), ms => sleeps.push(ms));
  assert.deepEqual(sleeps, [7000]);
  assert.equal(saved.length, 2);
  assert.equal(saved[1].outcome, 'limit');
  assert.equal(saved[1].code, 429);
  assert.ok(saved[1].retry_after);
  assert.equal(saved[1].stop_batch, true);
  const body = saved.map(r => JSON.stringify(r)).join('\n');
  assert.deepEqual(readResults(items, body), saved);
  assert.throws(() => readResults(items.slice(1), body));
  assert.throws(() => readResults([{...items[0], revision:1}, ...items.slice(1)], body));
});

test('three consecutive unresolved redirects suspend this run without false successes', async () => {
  const saved = [];
  await runBatch(items, () => ({outcome: 'timeout'}), e => saved.push(e), () => {});
  assert.deepEqual(saved.map(e => e.stop_batch), [false, false, true]);
});
