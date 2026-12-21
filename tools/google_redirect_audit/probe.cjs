'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { setTimeout: sleep } = require('node:timers/promises');

function kind(url) {
  let route = url.pathname;
  try { route = decodeURIComponent(route); } catch { return 'review'; }
  if (/^\/+(?:(?:ko|en)\/)?feeds?(?:\/|$)/i.test(route)) return 'feed';
  if (/\.(?:jpe?g|png|gif|webp|svg|avif|mp4|ico|bmp)$|\/(?:img_view|image_view|photo_view|image_popup)\.(?:html?|php)$/i.test(route)) return 'media';
  if (/(?:^|\/)(?:rss|feeds?|shorts?|reels?)(?:\/|\.xml$|$)/i.test(route) || /^\/+$/.test(route)) return 'review';
  return 'other';
}

const googleHost = host => /(^|\.)(?:google\.com|google\.co\.kr|gstatic\.com|googleapis\.com|googleusercontent\.com)$/.test(host);
const validSource = url => /^https:\/\/news\.google\.com\/rss\/articles\/[\w=-]{12,5000}\?oc=5$/.test(url);

function retryAfter(value, now = Date.now()) {
  const header = (value || '').trim();
  const ms = /^\d+$/.test(header) ? now + Number(header) * 1000 : Date.parse(header);
  return Number.isFinite(new Date(ms).getTime()) && ms > now ? new Date(ms).toISOString() : null;
}

async function inspect(context, item) {
  if (!validSource(item.url)) throw Error('Unexpected source');
  const page = await context.newPage();
  let finish, timer, limit;
  const settled = new Promise(resolve => { finish = resolve; });
  page.on('response', response => {
    const nav = response.request().isNavigationRequest();
    const code = response.status();
    const retry = response.headers()['retry-after'];
    if (code === 429 || (nav && code === 403) || (code === 503 && retry)) {
      limit = { outcome: 'limit', code, retry_after: retryAfter(retry) };
      finish(limit);
    } else if (nav && code >= 400) {
      finish({ outcome: 'http' + code, code });
    }
  });

  // Capture the navigation address, not the publisher's page or its subresources.
  await page.route('**/*', async route => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.isNavigationRequest() && req.frame() === page.mainFrame() &&
        (url.hostname !== 'news.google.com' || /^\/sorry\b/.test(url.pathname))) {
      if (/^https?:$/.test(url.protocol) && !url.username && !url.password && !googleHost(url.hostname)) {
        finish({ outcome: 'resolved', target: url.href, kind: kind(url) });
      } else {
        finish({ outcome: 'limit' });
      }
      return route.abort();
    }
    if (url.protocol !== 'https:' || !googleHost(url.hostname) ||
        !['document', 'xhr', 'fetch', 'script'].includes(req.resourceType())) return route.abort();
    return route.continue();
  });
  try {
    timer = setTimeout(() => finish({ outcome: 'timeout' }), 15000);
    page.goto(item.url, { waitUntil: 'domcontentloaded', timeout: 15000 })
      .catch(() => finish({ outcome: 'unavailable' }));
    const result = await settled;
    return limit || result;
  } finally {
    clearTimeout(timer);
    await page.close().catch(() => {});
  }
}

async function runBatch(batch, probe, save, pause = sleep) {
  if (batch.length > 20) throw Error('Unexpected batch size');
  let failures = 0;
  for (const [index, item] of batch.entries()) {
    if (index) await pause(7000);
    const result = await probe(item);
    failures = result.outcome === 'resolved' ? 0 : failures + 1;
    const stop = result.outcome === 'limit' || failures >= 3;
    save({ id: item.id, revision: item.revision, ...result, stop_batch: stop });
    if (stop) break;
  }
}

async function main() {
  const { chromium } = require('playwright-core');
  const dir = process.env.RUNNER_TEMP;
  const input = JSON.parse(fs.readFileSync(path.join(dir, 'redirect-input.json'), 'utf8'));
  const output = path.join(dir, 'redirect-results.jsonl');
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const ctx = await browser.newContext({
      locale: 'ko-KR', timezoneId: 'Asia/Seoul', serviceWorkers: 'block', acceptDownloads: false,
    });
    await runBatch(input, item => inspect(ctx, item), row => {
      fs.appendFileSync(output, JSON.stringify(row) + '\n', { mode: 0o600, flush: true });
    });
  } finally {
    await browser.close();
  }
}

if (require.main === module) main().catch(() => {
  console.error('Browser check interrupted; saving completed rows only.');
  process.exitCode = 1;
});
module.exports = { inspect, runBatch, kind, retryAfter, validSource };
