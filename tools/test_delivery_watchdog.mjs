import assert from "node:assert/strict";
import { test } from "node:test";

// Exercise the Edge request handler with a fixed clock and no network.
let handler;
const envVars = {
  SUPABASE_URL: "https://db.invalid", SUPABASE_SERVICE_ROLE_KEY: "stub",
  SUPABASE_ANON_KEY: "test", GITHUB_DISPATCH_TOKEN: "stub",
};
globalThis.Deno = {
  env: { get: key => envVars[key] },
  serve: fn => { handler = fn; },
};
await import("../supabase/functions/trigger-news-collection/index.ts");

function simulate(t, kst, { scan, scanStatus = "success", scanMessage = "", started, githubStatus = 204, failCheckpoint = false, failClaims = false, missing, reportStart, ticketMode, held } = {}) {
  const claims = new Map();
  const requests = [];
  let now = Date.parse(kst + "+09:00");
  const tick = "scheduler:tick:" + new Date(Math.floor(now / 600000) * 600000).toISOString();
  if (ticketMode) claims.set(tick, { status: "started", details: { mode: ticketMode } });
  t.mock.method(Date, "now", () => now);
  t.mock.method(globalThis, "fetch", async (url, init) => {
    const { hostname, pathname, searchParams } = new URL(url);
    if (hostname === "api.github.com") {
      requests.push({ workflow: pathname.split("/").at(-2), ...JSON.parse(init.body) });
      return new Response(null, { status: githubStatus });
    }
    assert.equal(hostname, "db.invalid");
    const table = pathname.split("/").at(-1);
    if (init.method === "PATCH") {
      assert.equal(table, "job_runs");
      assert.equal(searchParams.get("provider"), "eq.supabase_cron");
      assert.equal(searchParams.get("triggered_by"), "eq.pg_cron");
      const key = searchParams.get("run_key").slice(3);
      const row = claims.get(key);
      if (!row || "eq." + row.status !== searchParams.get("status")) return Response.json([]);
      Object.assign(row, JSON.parse(init.body));
      return Response.json([row]);
    }
    if (init.method === "POST") {
      assert.equal(table, "job_runs");
      const [row] = JSON.parse(init.body);
      if (failClaims) return new Response(null, { status: 503 });
      if (init.headers.Prefer.includes("ignore-duplicates") && claims.has(row.run_key)) return Response.json([]);
      claims.set(row.run_key, row);
      return Response.json([row]);
    }
    if (table === "negative_watch_runs" && failCheckpoint) return new Response(null, { status: 503 });
    if (table === "negative_watch_runs" || searchParams.has("started_at")) {
      const checkpoint = table === "negative_watch_runs";
      assert.equal(searchParams.get("status"), checkpoint ? "in.(success,alert_sent,partial)" : "eq.started");
      const lower = searchParams.get(checkpoint ? "scanned_at" : "started_at");
      const actual = checkpoint ? scan : started;
      const row = checkpoint ? { scanned_at: scan, status: scanStatus, message: scanMessage } : {};
      return Response.json(actual && Date.parse(actual) >= Date.parse(lower.slice(4)) ? [row] : []);
    }
    if (table === "notification_sends") {
      const title = searchParams.get("title") || "";
      if (searchParams.get("status") === "in.(unknown,pending)") {
        return Response.json(held && title.endsWith(held) ? [{ status: "unknown", sent_at: "2026-12-10T09:02:40Z" }] : []);
      }
      const currentHour = new Date(now + 9 * 3600000).getUTCHours();
      return Response.json(title && title.slice(-2) !== missing && Number(title.slice(-2)) <= currentHour ? [{ id: 1 }] : []);
    }
    if (reportStart && table === "job_runs" && searchParams.get("run_key")?.startsWith("eq.daily_report:")) {
      return Response.json([{ status: "started", last_seen_at: reportStart }]);
    }
    return Response.json(table === "report_runs" ? [{ run_key: "earlier" }] : []);
  });
  async function check(source) {
    const res = await handler(new Request("https://edge.invalid", {
      method: "POST", headers: { apikey: "test" },
      body: JSON.stringify({ action: "watchdog", source, workflow: "ignored", inputs: { force_slack_send: "true" } }),
    }));
    assert.equal(res.status, 200);
    return res.json();
  }
  return { check, tick, claims, requests, advance: minutes => { now += minutes * 60000; } };
}

test("a caller cannot invent a primary tick with a publishable key", async t => {
  const job = simulate(t, "2026-12-14T08:00:00", { missing: "08" });
  await job.check("supabase_cron");
  assert.equal(job.requests.length, 0);
  assert.equal(job.claims.size, 0);
});

test("observation mode acknowledges the scheduled tick but does not dispatch", async t => {
  const job = simulate(t, "2026-12-14T08:00:22", { ticketMode: "observe", missing: "08" });
  await job.check("supabase_cron");
  assert.equal(job.requests.length, 0);
  assert.equal(job.claims.get(job.tick).status, "success");
});

test("a primary ticket is single-use, and an unconfirmed scan still gets a +5 fallback", async t => {
  const job = simulate(t, "2026-12-14T00:00:01", { ticketMode: "primary" });
  await Promise.all([job.check("supabase_cron"), job.check("supabase_cron")]);
  assert.deepEqual(job.requests, [{ workflow: "negative-watch.yml", ref: "main",
    inputs: { recover_slot: "2026-12-13T15:00:00.000Z" } }]);
  job.advance(5);
  await job.check("supabase_cron");
  assert.equal(job.requests.length, 2);
  assert.deepEqual(job.requests[0], job.requests[1]);
});

test("an unreadable scan checkpoint suppresses neither the on-time scan nor the report", async t => {
  // The external scheduler never read the ledger, so a ledger hiccup must not cost a slot.
  const job = simulate(t, "2026-12-10T13:00:00", { ticketMode: "primary", missing: "13", failCheckpoint: true });
  assert.equal((await job.check("supabase_cron")).ok, true);
  assert.equal(job.claims.get(job.tick).status, "success");
  assert.deepEqual(job.requests.map(r => r.workflow).sort(), ["negative-watch.yml", "news-briefing.yml"]);
  assert.deepEqual(job.requests.find(r => r.workflow === "news-briefing.yml").inputs,
    { period_reports: "none", send_slack: "true", report_slot: "13" });
});

test("the on-time tick sends the external scheduler's request even while a warmup runs", async t => {
  // news-briefing.yml queues it behind the warmup; schedule_guard.py skips it once delivered,
  // or runs it at once when the warmup failed. The +5 recovery keeps its own in-flight guard.
  const job = simulate(t, "2026-12-10T18:00:02", { ticketMode: "primary", missing: "18",
    scan: "2026-12-10T18:00:01+09:00", reportStart: "2026-12-10T17:46:00+09:00" });
  await job.check("supabase_cron");
  assert.deepEqual(job.requests, [{ workflow: "news-briefing.yml", ref: "main",
    inputs: { period_reports: "none", send_slack: "true", report_slot: "18" } }]);
  job.advance(5);
  await job.check("supabase_cron");
  assert.equal(job.requests.length, 1);
});

test("accepting the on-time request never suppresses the +5 report fallback", async t => {
  // GitHub accepted the request but no run ever started: same +5 backup as with cron-job.org.
  const job = simulate(t, "2026-12-10T13:00:03", { ticketMode: "primary", missing: "13", scan: "2026-12-10T13:00:01+09:00" });
  await job.check("supabase_cron");
  assert.equal(job.requests.length, 1);
  assert.ok(job.claims.has("watchdog:scheduled_daily_report:2026-12-10T04:00:00.000Z"));
  job.advance(5);
  await job.check("supabase_cron");
  assert.deepEqual(job.requests.map(r => r.inputs.report_slot), ["13", "13"]);
});

test("a delivered slot gets no on-time request", async t => {
  const job = simulate(t, "2026-12-10T08:00:03", { ticketMode: "primary", scan: "2026-12-10T08:00:01+09:00" });
  await job.check("supabase_cron");
  assert.equal(job.requests.length, 0);
});

test("an unwritable ledger does not cancel on-time requests", async t => {
  const job = simulate(t, "2026-12-10T13:00:03", { ticketMode: "primary", missing: "13", failClaims: true });
  assert.equal((await job.check("supabase_cron")).ok, true);
  assert.deepEqual(job.requests.map(r => r.workflow).sort(), ["negative-watch.yml", "news-briefing.yml"]);
});

test("the recovery watchdog still fails loudly on an unwritable ledger", async t => {
  const job = simulate(t, "2026-12-10T03:05:00", { failClaims: true });
  assert.equal((await job.check()).ok, false);
  assert.equal(job.requests.length, 0);
});

test("Monday on day one schedules both period reports without a forced send", async t => {
  const job = simulate(t, "2027-02-01T07:00:05", { ticketMode: "primary", scan: "2027-02-01T07:00:01+09:00" });
  await job.check("supabase_cron");
  assert.deepEqual(job.requests.map(r => r.inputs).sort((a, b) => a.period_reports.localeCompare(b.period_reports)), [
    { period_reports: "monthly", send_slack: "true", report_slot: "07" },
    { period_reports: "weekly", send_slack: "true", report_slot: "07" },
  ]);
});

function health(t, kst, { scanAt, scans, owner, tick, down = false, undelivered = [] } = {}) {
  const now = Date.parse(kst + "+09:00");
  t.mock.method(Date, "now", () => now);
  t.mock.method(globalThis, "fetch", async (url, init) => {
    const { hostname, pathname, searchParams } = new URL(url);
    assert.equal(hostname, "db.invalid");
    assert.equal(init.method, "GET");
    if (down) return new Response(null, { status: 503 });
    const table = pathname.split("/").at(-1);
    if (table === "notification_sends") {
      assert.equal(searchParams.get("status"), "eq.success");
      const title = searchParams.get("title") || "";
      const kind = title ? title.slice(-2) : searchParams.get("message_type").startsWith("in.(weekly") ? "weekly" : "monthly";
      return Response.json(undelivered.includes(kind) ? [] : [{ id: 1 }]);
    }
    if (table === "negative_watch_runs") {
      assert.equal(searchParams.get("status"), "in.(success,alert_sent,partial,failed)");
      return Response.json(scans || (scanAt ? [{ scanned_at: scanAt, status: "success" }] : []));
    }
    if (searchParams.get("run_key") === "eq.scheduler:external-paused") return Response.json(owner ? [{ status: owner }] : []);
    assert.equal(searchParams.get("run_key"), "like.scheduler:tick:*");
    return Response.json(tick ? [tick] : []);
  });
  return handler(new Request("https://edge.invalid", {
    method: "POST", headers: { apikey: "test" }, body: JSON.stringify({ action: "health" }),
  }));
}

test("health is read-only, needs a key, and turns stale scans into a non-2xx", async t => {
  const denied = await handler(new Request("https://edge.invalid", { method: "POST", body: JSON.stringify({ action: "health" }) }));
  assert.equal(denied.status, 401);
  const dispatch = await handler(new Request("https://edge.invalid", {
    method: "POST", headers: { apikey: "test" }, body: JSON.stringify({ action: "dispatch", workflow: "negative-watch.yml" }),
  }));
  assert.equal(dispatch.status, 401);
  assert.equal((await health(t, "2026-12-14T10:07:00", { scanAt: "2026-12-14T10:01:30+09:00" })).status, 200);
  t.mock.restoreAll();
  const stale = await health(t, "2026-12-14T10:27:00", { scanAt: "2026-12-14T10:01:30+09:00" });
  assert.equal(stale.status, 503);
  assert.deepEqual((await stale.json()).problems, ["negative_scan_stale"]);
  t.mock.restoreAll();
  assert.equal((await health(t, "2026-12-14T10:07:00", { down: true })).status, 500);
});

test("after the handover, a failed or missing tick is unhealthy even while scans continue", async t => {
  const scanAt = "2026-12-14T10:06:00+09:00";
  const ok = { status: "success", expected_at: "2026-12-14T01:00:00.000Z" };
  assert.equal((await health(t, "2026-12-14T10:07:00", { scanAt, owner: "success", tick: ok })).status, 200);
  for (const [tick, problem] of [
    [{ ...ok, status: "failed" }, "scheduler_tick_failed"],
    [{ ...ok, status: "started" }, "scheduler_tick_unfinished"],
    [{ ...ok, expected_at: "2026-12-14T00:40:00.000Z" }, "scheduler_tick_missing"],
    [null, "scheduler_tick_missing"],
  ]) {
    t.mock.restoreAll();
    const res = await health(t, "2026-12-14T10:07:00", { scanAt, owner: "success", tick });
    assert.equal(res.status, 503);
    assert.deepEqual((await res.json()).problems, [problem]);
  }
  t.mock.restoreAll();
  // Before the handover (or after switching back) ticks are only observed, not required.
  assert.equal((await health(t, "2026-12-14T10:07:00", { scanAt, owner: "cancelled" })).status, 200);
});

test("a missing scan is recovered once at +5 even with simultaneous checks, not at +4", async t => {
  const job = simulate(t, "2026-12-10T03:04:00", { scan: "2026-12-10T02:59:59+09:00" });
  await job.check();
  assert.equal(job.requests.length, 0);
  job.advance(1);
  await Promise.all([job.check(), job.check()]);
  assert.deepEqual(job.requests, [{
    workflow: "negative-watch.yml", ref: "main", inputs: { recover_slot: "2026-12-09T18:00:00.000Z" },
  }]);
  assert.equal([...job.claims.values()][0].status, "watchdog_dispatched");
  job.advance(10);
  await job.check();
  assert.equal(job.requests.length, 2);
});

for (const field of ["scan", "started"]) {
  test(field + " in this slot prevents a duplicate", async t => {
    const job = simulate(t, "2026-12-10T04:25:00", { [field]: "2026-12-10T04:20:58+09:00" });
    assert.equal((await job.check()).ok, true);
    assert.equal(job.requests.length, 0);
  });
}

test("dispatch rejection is not logged as success and cannot create a dispatch loop", async t => {
  const job = simulate(t, "2026-12-10T02:55:00", { githubStatus: 401 });
  assert.equal((await job.check()).ok, false);
  assert.equal([...job.claims.values()][0].status, "failed");
  await job.check();
  assert.equal(job.requests.length, 1);
});

for (const [day, slot, period] of [
  ["2026-12-10", "08", "none"], ["2026-12-10", "13", "none"], ["2026-12-10", "18", "none"],
  ["2026-12-14", "07", "weekly"], ["2027-01-01", "07", "monthly"], ["2027-02-01", "07", "both"],
]) {
  test(day + " " + slot + " KST: a single preparation, no force-send", async t => {
    const hour = String(Number(slot) - 1).padStart(2, "0");
    const job = simulate(t, day + "T" + hour + ":45:00", { failCheckpoint: true });
    await job.check();
    job.advance(10);
    await job.check();
    assert.deepEqual(job.requests, [{
      workflow: "news-briefing.yml", ref: "main",
      inputs: { period_reports: period, send_slack: "true", prepare_for: day, report_slot: slot, backfill_only: "false" },
    }]);
  });
}

test("an ordinary morning does not create a weekly or monthly report", async t => {
  const job = simulate(t, "2026-12-10T06:45:00", { scan: "2026-12-10T06:40:02+09:00" });
  await job.check();
  assert.equal(job.requests.length, 0);
});

test("missing regular dispatch is backed up at +5, without re-sending completed slots", async t => {
  const job = simulate(t, "2026-12-10T13:04:00", { missing: "13", scan: "2026-12-10T13:01:00+09:00" });
  await job.check();
  assert.equal(job.requests.length, 0);
  job.advance(1);
  await job.check();
  assert.equal(job.requests.length, 1);
  assert.equal(job.requests[0].workflow, "news-briefing.yml");
  assert.equal(job.requests[0].inputs.report_slot, "13");
  assert.equal(job.requests[0].inputs.prepare_for, undefined);
});

test("ongoing prebuild or finalization prevents an extra report at +5", async t => {
  const job = simulate(t, "2026-12-10T18:05:00", {
    missing: "18", scan: "2026-12-10T18:02:00+09:00", reportStart: "2026-12-10T17:46:00+09:00",
  });
  await job.check();
  assert.equal(job.requests.length, 0);
});

test("a report not delivered 20 minutes after its slot makes health fail until it is delivered", async t => {
  const scanAt = "2026-12-14T18:17:00+09:00";
  assert.equal((await health(t, "2026-12-14T18:19:00", { scanAt, undelivered: ["18"] })).status, 200);
  t.mock.restoreAll();
  const late = await health(t, "2026-12-14T18:21:00", { scanAt, undelivered: ["18"] });
  assert.equal(late.status, 503);
  const body = await late.json();
  assert.deepEqual(body.problems, ["report_undelivered:18"]);
  assert.deepEqual(body.undelivered_reports, ["18"]);
  t.mock.restoreAll();
  assert.equal((await health(t, "2026-12-14T18:21:00", { scanAt })).status, 200);
  t.mock.restoreAll();
  // Monday: the weekly edition is checked as well.
  const monday = await health(t, "2026-12-14T07:21:00", { scanAt: "2026-12-14T07:17:00+09:00", undelivered: ["weekly"] });
  assert.deepEqual((await monday.json()).problems, ["report_undelivered:weekly"]);
});

test("the +5 recovery does not keep requesting a slot whose delivery is held for an operator", async t => {
  const job = simulate(t, "2026-12-10T18:05:00", { missing: "18", scan: "2026-12-10T18:02:00+09:00", held: "18" });
  const result = await job.check();
  assert.equal(job.requests.length, 0);
  assert.ok(result.skipped.some(item => item.reason === "delivery_held_for_operator"));
});

const GOOGLE_ONLY = "수집 오류: Google. 마지막 정상 시점부터 재조회 예정";
const NAVER_ONLY = "수집 오류: Naver. 마지막 정상 시점부터 재조회 예정";

test("a scan that only lost Google is left to the next regular scan instead of a +5 rerun", async t => {
  const job = simulate(t, "2026-12-15T08:35:00", { scan: "2026-12-15T08:30:54+09:00", scanStatus: "partial", scanMessage: GOOGLE_ONLY });
  const result = await job.check();
  assert.equal(job.requests.length, 0);
  assert.ok(result.skipped.some(item => item.reason === "google_only_partial"));
});

for (const message of [NAVER_ONLY, "수집 오류: Google, Naver. 마지막 정상 시점부터 재조회 예정", "unexpected"]) {
  test("a partial scan that lost more than Google is still rerun at +5: " + message.slice(0, 18), async t => {
    const job = simulate(t, "2026-12-15T08:35:00", { scan: "2026-12-15T08:30:54+09:00", scanStatus: "partial", scanMessage: message });
    await job.check();
    assert.deepEqual(job.requests.map(r => r.workflow), ["negative-watch.yml"]);
  });
}

function scansFrom(statuses) {
  // Newest first, ten minutes apart, ending 2 minutes before 10:07 KST.
  return statuses.map(([status, message = ""], index) => ({
    scanned_at: new Date(Date.parse("2026-12-14T10:05:00+09:00") - index * 600000).toISOString(), status, message,
  }));
}

test("a source that keeps failing makes health fail even though partial scans keep arriving", async t => {
  const naver3 = await health(t, "2026-12-14T10:07:00", { scans: scansFrom([["partial", NAVER_ONLY], ["partial", NAVER_ONLY], ["partial", NAVER_ONLY], ["success"]]) });
  assert.equal(naver3.status, 503);
  const body = await naver3.json();
  assert.deepEqual(body.problems, ["source_failing:Naver"]);
  assert.equal(body.source_failures.Naver, 3);
  t.mock.restoreAll();
  // Two Naver failures, or Google interleaved with a success, stay below the line.
  assert.equal((await health(t, "2026-12-14T10:07:00", { scans: scansFrom([["partial", NAVER_ONLY], ["partial", NAVER_ONLY], ["success"]]) })).status, 200);
  t.mock.restoreAll();
  const google = scansFrom([["partial", GOOGLE_ONLY], ["partial", GOOGLE_ONLY], ["success"], ["partial", GOOGLE_ONLY], ["partial", GOOGLE_ONLY], ["partial", GOOGLE_ONLY], ["partial", GOOGLE_ONLY]]);
  assert.equal((await health(t, "2026-12-14T10:07:00", { scans: google })).status, 200);
  t.mock.restoreAll();
  const google6 = await health(t, "2026-12-14T10:07:00", { scans: scansFrom(Array(6).fill(["partial", GOOGLE_ONLY])) });
  assert.deepEqual((await google6.json()).problems, ["source_failing:Google"]);
  t.mock.restoreAll();
  const failed = await health(t, "2026-12-14T10:07:00", { scans: scansFrom([["failed", "boom"], ["failed", "boom"]]) });
  assert.deepEqual((await failed.json()).problems, ["source_failing:전체"]);
});

function ops(t, { telegramOk = true, dbDown = false, editMissing = false } = {}) {
  // Health calls with an operator chat configured. Alert and status-board state each live in one job_runs row.
  Object.assign(envVars, { TELEGRAM_BOT_TOKEN: "123:secret", TELEGRAM_OPS_CHAT_ID: "-100ops" });
  t.after(() => { delete envVars.TELEGRAM_BOT_TOKEN; delete envVars.TELEGRAM_OPS_CHAT_ID; });
  const sent = [];
  const board = [];
  const states = new Map();
  let scans = [];
  let sends = [];
  let now = 0;
  let nextId = 100;
  t.mock.method(Date, "now", () => now);
  t.mock.method(globalThis, "fetch", async (url, init) => {
    const { hostname, pathname, searchParams } = new URL(url);
    if (hostname === "api.telegram.org") {
      const method = pathname.split("/").at(-1);
      assert.doesNotMatch(init.body, /secret/);
      const body = JSON.parse(init.body);
      assert.equal(body.chat_id, "-100ops");
      if (!telegramOk) return Response.json({ ok: false, description: "Bad Gateway" }, { status: 502 });
      if (method === "editMessageText") {
        if (editMissing) return Response.json({ ok: false, description: "Bad Request: message to edit not found" }, { status: 400 });
        board.push({ method, ...body });
        return Response.json({ ok: true, result: { message_id: body.message_id } });
      }
      if (method === "pinChatMessage") {
        board.push({ method, ...body });
        return Response.json({ ok: false, description: "Bad Request: not enough rights" }, { status: 400 });
      }
      assert.equal(method, "sendMessage");
      const id = nextId++;
      if (body.text.includes("운영현황")) board.push({ method, id, ...body });
      else sent.push(body.text);
      return Response.json({ ok: true, result: { message_id: id } });
    }
    if (dbDown) return new Response(null, { status: 503 });
    const table = pathname.split("/").at(-1);
    if (table === "negative_watch_runs") return Response.json(scans);
    if (table === "notification_sends") {
      return Response.json(searchParams.has("created_at") ? sends : [{ id: 1 }]);
    }
    if (table === "job_runs" && init.method === "POST") {
      const [row] = JSON.parse(init.body);
      assert.ok(["ops_alert:state", "ops_status:board", "ops_health:seen"].includes(row.run_key));
      assert.doesNotMatch(JSON.stringify(row), /-100ops/);
      states.set(row.run_key, row);
      return new Response(null, { status: 201 });
    }
    const key = (searchParams.get("run_key") || "").slice(3);
    if (states.has(key)) return Response.json([{ details: states.get(key).details }]);
    return Response.json([]);
  });
  async function call(kst, statuses, todaySends = []) {
    now = Date.parse(kst + "+09:00");
    sends = todaySends;
    scans = statuses.map(([status, message = ""], index) => ({
      scanned_at: new Date(now - 120000 - index * 600000).toISOString(), status, message,
    }));
    const res = await handler(new Request("https://edge.invalid", {
      method: "POST", headers: { apikey: "test" }, body: JSON.stringify({ action: "health" }),
    }));
    return { status: res.status, body: await res.json() };
  }
  return { call, sent, board, database: (down) => { dbDown = down; }, state: () => states.get("ops_alert:state") || null, boardState: () => states.get("ops_status:board") || null };
}

test("operators get one Telegram alert per new problem, a reminder while it lasts, and one recovery", async t => {
  const o = ops(t);
  const naverDown = Array(3).fill(["partial", NAVER_ONLY]);
  assert.equal((await o.call("2026-12-14T10:07:00", [["success"]])).status, 200);
  assert.equal(o.sent.length, 0);
  assert.equal(o.state(), null);
  const first = await o.call("2026-12-14T10:17:00", naverDown);
  assert.equal(first.status, 503);
  assert.equal(first.body.ops_alert.sent, true);
  assert.equal(o.sent.length, 1);
  assert.match(o.sent[0], /시스템 경보\] 12-14 10:17\n- 네이버 수집 3회 연속 실패/);
  assert.doesNotMatch(o.sent[0], /secret/);
  await o.call("2026-12-14T10:27:00", Array(4).fill(["partial", NAVER_ONLY]));
  assert.equal(o.sent.length, 1);
  // The checks keep running every ten minutes until the reminder is due.
  for (let at = Date.parse("2026-12-14T10:37:00Z"); at < Date.parse("2026-12-14T13:15:00Z"); at += 600000) {
    await o.call(new Date(at).toISOString().slice(0, 19), Array(4).fill(["partial", NAVER_ONLY]));
  }
  assert.equal(o.sent.length, 1);
  await o.call("2026-12-14T13:18:00", Array(5).fill(["partial", NAVER_ONLY]));
  assert.equal(o.sent.length, 2);
  assert.match(o.sent[1], /경보 계속/);
  await o.call("2026-12-14T13:27:00", [["success"]]);
  assert.equal(o.sent.length, 3);
  assert.match(o.sent[2], /정상화/);
  await o.call("2026-12-14T13:37:00", [["success"]]);
  assert.equal(o.sent.length, 3);
});

test("a refused Telegram send leaves the alert state unchanged, so the next health call retries", async t => {
  const o = ops(t, { telegramOk: false });
  const res = await o.call("2026-12-14T10:17:00", Array(3).fill(["partial", NAVER_ONLY]));
  assert.equal(res.status, 503);
  assert.equal(res.body.ops_alert.sent, false);
  assert.equal(o.state(), null);
});

test("with the database unreachable the operator is told at most once an hour", async t => {
  const o = ops(t, { dbDown: true });
  const early = await o.call("2026-12-14T10:07:00", []);
  assert.equal(early.status, 500);
  assert.equal(early.body.ops_alert.sent, true);
  assert.match(o.sent[0], /Supabase DB 응답 없음/);
  await o.call("2026-12-14T10:17:00", []);
  assert.equal(o.sent.length, 1);
});

test("a database outage alert is followed by one recovery message", async t => {
  const o = ops(t);
  await o.call("2026-12-31T01:57:00", [["success"]]);
  o.database(true);
  await o.call("2026-12-31T02:07:00", []);
  assert.equal(o.sent.length, 1);
  o.database(false);
  await o.call("2026-12-31T02:17:00", [["success"]]);
  assert.equal(o.sent.length, 2);
  assert.match(o.sent[1], /정상화\] 12-31 02:17\n상태 점검과 Supabase DB 응답이 정상입니다/);
  await o.call("2026-12-31T02:27:00", [["success"]]);
  assert.equal(o.sent.length, 2);
});

test("an outage that never alerted, or ended after several hours, is reported correctly", async t => {
  const o = ops(t);
  await o.call("2026-12-31T01:47:00", [["success"]]);
  o.database(true);
  await o.call("2026-12-31T01:57:00", []);
  o.database(false);
  await o.call("2026-12-31T02:07:00", [["success"]]);
  assert.equal(o.sent.length, 0);
  o.database(true);
  await o.call("2026-12-31T03:07:00", []);
  await o.call("2026-12-31T04:07:00", []);
  o.database(false);
  await o.call("2026-12-31T04:27:00", [["success"]]);
  assert.equal(o.sent.length, 3);
  assert.match(o.sent[2], /정상화/);
});

test("without an operator chat, health behaves exactly as before", async t => {
  const res = await health(t, "2026-12-14T10:27:00", { scanAt: "2026-12-14T10:01:30+09:00" });
  assert.equal(res.status, 503);
  assert.equal((await res.json()).ops_alert.reason, "ops_chat_not_configured");
});

test("one silent status message is posted once, then edited in place on every health check", async t => {
  const o = ops(t);
  const reports = [
    { title: "언론 동향 2026-12-15 08", message_type: "daily_report", status: "success", sent_at: "2026-12-14T23:02:09Z" },
    { title: "x", message_type: "negative_alert", status: "success", sent_at: "2026-12-15T00:10:00Z" },
  ];
  const first = await o.call("2026-12-15T10:37:00", [["success"], ["partial", GOOGLE_ONLY]], reports);
  assert.equal(first.status, 200);
  assert.equal(first.body.ops_board.created, true);
  assert.equal(first.body.ops_board.pinned, false);
  const [post, pin] = o.board;
  assert.equal(post.method, "sendMessage");
  assert.equal(post.disable_notification, true);
  assert.equal(pin.method, "pinChatMessage");
  assert.match(post.text, /^🟢 <b>뉴스모니터 운영현황<\/b>\n12-15 10:37 갱신\n/);
  assert.equal(post.parse_mode, "HTML");
  assert.match(post.text, /\n08시  ✅ 08:02\n13시  ⏳ 대기\n18시  ⏳ 대기\n/);
  assert.match(post.text, /마지막 확인 10:35 \(2분 전\)\n네이버 ✅ 정상\n구글 ⚠️ 간헐 실패 \(24시간 2회 중 1회\)\n/);
  assert.match(post.text, /당사 부정 경보<\/b> · 오늘 1건/);
  assert.match(post.text, /시스템 경보<\/b> · 없음/);
  assert.doesNotMatch(post.text, /\n {2}/);
  assert.equal(o.sent.length, 0);
  await o.call("2026-12-15T10:47:00", [["partial", NAVER_ONLY], ["partial", NAVER_ONLY], ["partial", NAVER_ONLY]], reports);
  const edit = o.board.at(-1);
  assert.equal(edit.method, "editMessageText");
  assert.equal(edit.message_id, post.id);
  assert.match(edit.text, /^🔴 /);
  assert.match(edit.text, /\n- 네이버 수집 3회 연속 실패/);
  assert.match(edit.text, /\n네이버 ❌ 연속 실패 3회\n구글 ✅ 정상\n/);
  assert.equal(edit.parse_mode, "HTML");
  assert.equal(o.board.filter(item => item.method === "sendMessage").length, 1);
  assert.equal(o.sent.length, 1);
});

test("a deleted status message is replaced, and the board never decides the health answer", async t => {
  const o = ops(t, { editMissing: true });
  await o.call("2026-12-15T10:37:00", [["success"]]);
  const firstId = o.boardState().details.message_id;
  await o.call("2026-12-15T10:47:00", [["success"]]);
  assert.notEqual(o.boardState().details.message_id, firstId);
  t.mock.restoreAll();
  const down = ops(t, { telegramOk: false });
  const res = await down.call("2026-12-15T10:37:00", [["success"]]);
  assert.equal(res.status, 200);
  assert.equal(res.body.ops_board.updated, false);
});

test("a late daily report shows as missing on the board after 20 minutes", async t => {
  const o = ops(t);
  await o.call("2026-12-15T13:25:00", [["success"]], [
    { title: "언론 동향 2026-12-15 08", message_type: "daily_report", status: "success", sent_at: "2026-12-14T23:02:09Z" },
  ]);
  assert.match(o.board[0].text, /13시  ❌ 미발송/);
});
