'use strict';

// Only these two short steps get DB credentials. Chromium and npm never do.
const fs = require('node:fs');
const path = require('node:path');
const { setTimeout: sleep } = require('node:timers/promises');
const { validSource } = require('./probe.cjs');

function validate({ stats, batch }) {
  if (stats.total !== 4674 || stats.prior !== 674 ||
      stats.resolved + stats.pending + stats.manual !== stats.total ||
      !Object.values(stats).every(n => Number.isSafeInteger(n) && n >= 0) ||
      !Array.isArray(batch) || batch.length > 20 ||
      new Set(batch.map(item => item.id)).size !== batch.length ||
      !batch.every(item => Number.isSafeInteger(item.id) && Number.isSafeInteger(item.revision) &&
        validSource(item.url))) throw Error('Invalid audit snapshot');
}

async function exchange(results) {
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY;
  const base = new URL(process.env.SUPABASE_URL);
  if (!key || base.origin !== 'https://moszekksbhprhevxdynb.supabase.co') throw Error('Configuration');
  const headers = { 'Content-Type': 'application/json', apikey: key };
  if (!key.startsWith('sb_secret_')) headers.Authorization = 'Bearer ' + key;
  const rpc = new URL('/rest/v1/rpc/google_redirect_audit_batch', base);
  // A timeout may occur after a successful commit. The RPC guards each revision.
  for (const delay of [0, 2000, 6000]) {
    if (delay) await sleep(delay);
    const response = await fetch(rpc, {
      method: 'POST', headers, redirect: 'error', signal: AbortSignal.timeout(15000),
      body: JSON.stringify({ p_results: results }),
    }).catch(() => null);
    if (response?.ok) {
      const body = await response.json();
      validate(body);
      return body;
    }
    if (response && response.status < 500) {
      console.error('Audit RPC returned HTTP ' + response.status);
      break;
    }
  }
  throw Error('Audit checkpoint unavailable');
}

function readResults(input, text) {
  const results = text.split('\n').filter(Boolean).map(JSON.parse);
  if (!results.length || !results.every((row, i) => row.id === input[i]?.id &&
      row.revision === input[i].revision && /^(resolved|limit|timeout|unavailable|http[45]\d\d)$/.test(row.outcome))) {
    throw Error('Invalid probe result');
  }
  return results;
}

async function main(mode) {
  if (!['prepare', 'save'].includes(mode)) throw Error('Invalid mode');
  const file = name => path.join(process.env.RUNNER_TEMP, name);
  const results = mode === 'save' ? readResults(
    JSON.parse(fs.readFileSync(file('redirect-input.json'), 'utf8')),
    fs.readFileSync(file('redirect-results.jsonl'), 'utf8')) : [];
  const { stats, batch } = await exchange(results);
  if (mode === 'prepare' && batch.length) {
    fs.writeFileSync(file('redirect-input.json'), JSON.stringify(batch), { mode: 0o600, flag: 'wx' });
  }
  fs.appendFileSync(process.env.GITHUB_OUTPUT, 'ready=' + batch.length + '\nfinished=' + (stats.pending === 0) + '\n');
  if (mode === 'save' || !batch.length) {
    const summary = [
      '## Google 뉴스 도착지 점검',
      '전체 ' + stats.total + '건 · 이전 확인 ' + stats.prior + '건 · 추가 확인 ' + (stats.resolved - stats.prior) + '건',
      '', '확인 합계 ' + stats.resolved + '건 · 대기 ' + stats.pending + '건 · 개별 재검토 ' + stats.manual + '건',
      '', '신규 피드 경로 ' + stats.feed + '건 · 이미지/영상 ' + stats.media + '건 · 기타 확인 후보 ' + stats.review + '건',
    ];
    if (stats.limits) summary.push('', '조회 제한으로 대기 중입니다. 다음 실행에서 재개 가능 여부를 확인합니다.');
    fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, summary.join('\n') + '\n');
    console.log(JSON.stringify(stats));
  }
}

if (require.main === module) main(process.argv[2]).catch(() => {
  console.error('Could not verify the private audit checkpoint.');
  process.exitCode = 1;
});
module.exports = { validate, readResults };
