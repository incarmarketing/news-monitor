import assert from "node:assert/strict";
import { test } from "node:test";

// Exercise the Edge request handler with a fixed clock and no network.
let handler;
globalThis.Deno = {
  env: { get: key => ({
    SUPABASE_URL: "https://db.invalid", SUPABASE_SERVICE_ROLE_KEY: "stub",
    SUPABASE_ANON_KEY: "test", GITHUB_DISPATCH_TOKEN: "stub",
  })[key] },
  serve: fn => { handler = fn; },
};
await import("../supabase/functions/trigger-news-collection/index.ts");

function simulate(t, kst, { scan, started, githubStatus = 204, failCheckpoint = false, failClaims = false, missing, reportStart, ticketMode, held } = {}) {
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
      assert.equal(searchParams.get("status"), checkpoint ? "in.(success,alert_sent)" : "eq.started");
      const lower = searchParams.get(checkpoint ? "scanned_at" : "started_at");
      const actual = checkpoint ? scan : started;
      return Response.json(actual && Date.parse(actual) >= Date.parse(lower.slice(4)) ? [{}] : []);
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

function health(t, kst, { scanAt, owner, tick, down = false, undelivered = [] } = {}) {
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
      return Response.json(scanAt ? [{ scanned_at: scanAt }] : []);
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
