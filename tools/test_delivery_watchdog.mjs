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

function simulate(t, kst, { scan, started, githubStatus = 204, failCheckpoint = false, missing, reportStart } = {}) {
  const claims = new Map();
  const requests = [];
  let now = Date.parse(kst + "+09:00");
  t.mock.method(Date, "now", () => now);
  t.mock.method(globalThis, "fetch", async (url, init) => {
    const { hostname, pathname, searchParams } = new URL(url);
    if (hostname === "api.github.com") {
      requests.push({ workflow: pathname.split("/").at(-2), ...JSON.parse(init.body) });
      return new Response(null, { status: githubStatus });
    }
    assert.equal(hostname, "db.invalid");
    const table = pathname.split("/").at(-1);
    if (init.method === "POST") {
      assert.equal(table, "job_runs");
      const [row] = JSON.parse(init.body);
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
      const currentHour = new Date(now + 9 * 3600000).getUTCHours();
      return Response.json(title && title.slice(-2) !== missing && Number(title.slice(-2)) <= currentHour ? [{ id: 1 }] : []);
    }
    if (reportStart && table === "job_runs" && searchParams.get("run_key")?.startsWith("eq.daily_report:")) {
      return Response.json([{ status: "started", last_seen_at: reportStart }]);
    }
    return Response.json(table === "report_runs" ? [{ run_key: "earlier" }] : []);
  });
  async function check() {
    const res = await handler(new Request("https://edge.invalid", {
      method: "POST", headers: { apikey: "test" },
      body: JSON.stringify({ action: "watchdog", workflow: "ignored", inputs: { force_slack_send: "true" } }),
    }));
    assert.equal(res.status, 200);
    return res.json();
  }
  return { check, claims, requests, advance: minutes => { now += minutes * 60000; } };
}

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
