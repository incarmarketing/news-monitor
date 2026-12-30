const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type, x-scheduler-secret",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

type RequestBody = {
  action?: "dispatch" | "watchdog" | "health";
  workflow?: string;
  inputs?: Record<string, string | boolean>;
  source?: string;
};

const owner = Deno.env.get("GITHUB_OWNER") || "incarmarketing";
const repo = Deno.env.get("GITHUB_REPO") || "news-monitor";
const ref = Deno.env.get("GITHUB_REF") || "main";
const githubApiVersion = "2022-11-28";
const githubRequestTimeoutMs = 10000;
const supabaseRequestTimeoutMs = 8000;
const githubDispatchAttempts = 2;
const kstOffsetMs = 9 * 60 * 60 * 1000;
const periodReports = {
  weekly: {
    messageType: "weekly_report",
    title: "\uC8FC\uAC04 \uC5B8\uB860 \uB3D9\uD5A5",
  },
  monthly: {
    messageType: "monthly_report",
    title: "\uC6D4\uAC04 \uC5B8\uB860 \uB3D9\uD5A5",
  },
} as const;
type PeriodReportKind = keyof typeof periodReports;

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") {
    return new Response("ok", { headers: corsHeaders });
  }
  if (req.method !== "POST") {
    return jsonResponse({ error: "method_not_allowed" }, 405);
  }

  const body = await safeJson<RequestBody>(req);
  const action = body.action || "dispatch";
  if (!isAllowedRequest(req, action)) {
    return jsonResponse({ error: "unauthorized" }, 401);
  }

  try {
    if (action === "watchdog") {
      return jsonResponse(await runWatchdog(body.source === "supabase_cron" ? "supabase_cron" : "supabase_watchdog"));
    }
    if (action === "health") {
      let health;
      try {
        health = await schedulerHealth();
      } catch (error) {
        // The database cannot be read, so there is no alert state to dedupe against: at most hourly.
        const opsAlert = await notifyOpsUnreachable().catch(() => ({ sent: false, reason: "send_failed" }));
        return jsonResponse({ error: "trigger_failed", detail: boundedError(error), ops_alert: opsAlert }, 500);
      }
      const opsRecovery = await noteDatabaseReachable().catch((error) => ({ sent: false, reason: boundedError(error) }));
      const opsAlert = await notifyOps(health).catch((error) => ({ sent: false, reason: boundedError(error) }));
      // The pinned status message is a convenience: its failure never changes the health answer.
      const opsBoard = await updateOpsBoard(health).catch((error) => ({ updated: false, reason: boundedError(error) }));
      return jsonResponse({ ...health, ops_alert: opsAlert, ops_recovery: opsRecovery, ops_board: opsBoard }, health.ok ? 200 : 503);
    }
    const workflow = sanitizeWorkflow(body.workflow || Deno.env.get("GITHUB_WORKFLOW_FILE") || "news-briefing.yml");
    const inputs = sanitizeWorkflowInputs(workflow, body.inputs);
    const result = await dispatchWorkflow(workflow, inputs);
    return jsonResponse({
      ok: true,
      message: "news workflow dispatched",
      workflow,
      ref,
      inputs,
      requested_at: new Date().toISOString(),
      dispatch: result,
    });
  } catch (error) {
    return jsonResponse({ error: "trigger_failed", detail: boundedError(error) }, 500);
  }
});

async function runWatchdog(source: string) {
  const now = Date.now();
  if (source === "supabase_cron" && now % 600_000 < 120_000) {
    return runPrimaryTick(new Date(Math.floor(now / 600_000) * 600_000).toISOString());
  }
  const dispatched: unknown[] = [];
  const skipped: unknown[] = [];
  const errors: unknown[] = [];

  for (const check of [ensureNegativeWatch, ensureReportPreparation]) {
    try {
      const result = await check();
      (result.dispatched ? dispatched : skipped).push(result);
    } catch (error) {
      errors.push({ job: check === ensureNegativeWatch ? "negative_watch" : "report_preparation", error: boundedError(error) });
    }
  }

  for (const period of duePeriodReports()) {
    try {
      const result = await ensurePeriodReport(period, source);
      (result.dispatched ? dispatched : skipped).push(result);
    } catch (error) {
      errors.push({ job: "period_report", period, error: boundedError(error) });
    }
  }

  for (const slot of dueDailySlots()) {
    try {
      const result = await ensureDailyReport(slot, source);
      (result.dispatched ? dispatched : skipped).push(result);
    } catch (error) {
      errors.push({ job: "daily_report", slot, error: boundedError(error) });
    }
  }

  return {
    ok: errors.length === 0,
    source,
    checked_at: new Date().toISOString(),
    dispatched,
    skipped,
    errors,
  };
}

async function ensureDailyReport(slot: string, source: string) {
  const date = kstDate();
  const runKey = `daily_report:${date}:${slot}`;
  const dispatchKey = `watchdog:daily_report:${date}:${slot}`;
  const dispatchCooldownMinutes = reportDispatchCooldownMinutes();
  if (await dailyReportSucceeded(date, slot)) {
    return { job: "daily_report", slot, date, dispatched: false, reason: "already_success" };
  }
  if (await dailyDeliveryHeld(date, slot)) {
    // An unconfirmed send waits for an operator; another run would only be skipped and look successful.
    return { job: "daily_report", slot, date, dispatched: false, reason: "delivery_held_for_operator" };
  }
  if (await hasFreshDispatch(runKey, dispatchCooldownMinutes)) {
    return { job: "daily_report", slot, date, dispatched: false, reason: "report_run_in_flight" };
  }
  if (await hasFreshWatchdogDispatch(dispatchKey, dispatchCooldownMinutes)) {
    return { job: "daily_report", slot, date, dispatched: false, reason: "watchdog_dispatch_in_flight" };
  }

  await recordJobRun({
    run_key: dispatchKey,
    job_type: "watchdog",
    report_date: date,
    report_slot: slot,
    expected_at: expectedAtIso(slot),
    status: "started",
    started_at: new Date().toISOString(),
    finished_at: null,
    last_seen_at: new Date().toISOString(),
    triggered_by: "supabase_watchdog",
    provider: source,
    workflow: "news-briefing.yml",
    details: { reason: "missing_daily_report_or_send", target_run_key: runKey, source },
  });
  try {
    const dispatch = await dispatchWorkflow("news-briefing.yml", {
      period_reports: "none",
      send_slack: "true",
      report_slot: slot,
      backfill_only: "false",
    });
    await recordJobRun({
      run_key: dispatchKey,
      job_type: "watchdog",
      report_date: date,
      report_slot: slot,
      expected_at: expectedAtIso(slot),
      status: "watchdog_dispatched",
      finished_at: null,
      last_seen_at: new Date().toISOString(),
      triggered_by: "supabase_watchdog",
      provider: source,
      workflow: "news-briefing.yml",
      error: "",
      details: { reason: "missing_daily_report_or_send", target_run_key: runKey, source, dispatch },
    });
  } catch (error) {
    await recordJobRun({
      run_key: dispatchKey,
      job_type: "watchdog",
      report_date: date,
      report_slot: slot,
      expected_at: expectedAtIso(slot),
      status: "failed",
      finished_at: new Date().toISOString(),
      last_seen_at: new Date().toISOString(),
      triggered_by: "supabase_watchdog",
      provider: source,
      workflow: "news-briefing.yml",
      error: boundedError(error),
      details: { reason: "missing_daily_report_or_send", target_run_key: runKey, source },
    });
    throw error;
  }
  return { job: "daily_report", slot, date, dispatched: true, reason: "missing_daily_report_or_send" };
}

async function ensurePeriodReport(period: PeriodReportKind, source: string) {
  const date = kstDate();
  const runKey = `period_report:${period}:${date}:07`;
  const legacyRunKey = `period_report:${date}:07`;
  const dispatchKey = `watchdog:period_report:${period}:${date}:07`;
  const dispatchCooldownMinutes = reportDispatchCooldownMinutes();
  if (await periodReportSucceeded(period)) {
    return { job: "period_report", period, date, dispatched: false, reason: "already_success" };
  }
  if (await periodDeliveryHeld(period)) {
    return { job: "period_report", period, date, dispatched: false, reason: "delivery_held_for_operator" };
  }
  if (
    await hasFreshDispatch(runKey, dispatchCooldownMinutes) ||
    await hasFreshDispatch(legacyRunKey, dispatchCooldownMinutes)
  ) {
    return { job: "period_report", period, date, dispatched: false, reason: "report_run_in_flight" };
  }
  if (await hasFreshWatchdogDispatch(dispatchKey, dispatchCooldownMinutes)) {
    return { job: "period_report", period, date, dispatched: false, reason: "watchdog_dispatch_in_flight" };
  }

  await recordJobRun({
    run_key: dispatchKey,
    job_type: "watchdog",
    report_date: date,
    report_slot: "07",
    expected_at: expectedAtIso("07"),
    status: "started",
    started_at: new Date().toISOString(),
    finished_at: null,
    last_seen_at: new Date().toISOString(),
    triggered_by: "supabase_watchdog",
    provider: source,
    workflow: "news-briefing.yml",
    details: { reason: "missing_period_report_or_send", period, target_run_key: runKey, source },
  });
  try {
    const dispatch = await dispatchWorkflow("news-briefing.yml", {
      period_reports: period,
      send_slack: "true",
      report_slot: "07",
      backfill_only: "false",
    });
    await recordJobRun({
      run_key: dispatchKey,
      job_type: "watchdog",
      report_date: date,
      report_slot: "07",
      expected_at: expectedAtIso("07"),
      status: "watchdog_dispatched",
      finished_at: null,
      last_seen_at: new Date().toISOString(),
      triggered_by: "supabase_watchdog",
      provider: source,
      workflow: "news-briefing.yml",
      error: "",
      details: { reason: "missing_period_report_or_send", period, target_run_key: runKey, source, dispatch },
    });
  } catch (error) {
    await recordJobRun({
      run_key: dispatchKey,
      job_type: "watchdog",
      report_date: date,
      report_slot: "07",
      expected_at: expectedAtIso("07"),
      status: "failed",
      finished_at: new Date().toISOString(),
      last_seen_at: new Date().toISOString(),
      triggered_by: "supabase_watchdog",
      provider: source,
      workflow: "news-briefing.yml",
      error: boundedError(error),
      details: { reason: "missing_period_report_or_send", period, target_run_key: runKey, source },
    });
    throw error;
  }
  return { job: "period_report", period, date, dispatched: true, reason: "missing_period_report_or_send" };
}

async function ensureNegativeWatch(primarySlot?: string) {
  const now = Date.now();
  const slotMs = Math.floor(now / 600_000) * 600_000;
  // Separate claims: accepting a dispatch at :00 is not evidence of a scan at :05.
  const job = primarySlot ? "scheduled_negative_watch" : "negative_watch";
  if (!primarySlot && (now - slotMs < 5 * 60_000 || now - slotMs >= 9 * 60_000)) {
    return { job, dispatched: false, reason: "outside_recovery_window" };
  }
  const slot = primarySlot || new Date(slotMs).toISOString();
  try {
    const completed = await selectRows(
      "negative_watch_runs",
      `select=scanned_at,status,message&status=in.(success,alert_sent,partial)&scanned_at=gte.${encodeURIComponent(slot)}&order=scanned_at.desc&limit=5`,
    );
    if (completed.some((row) => row.status === "success" || row.status === "alert_sent")) {
      return { job, dispatched: false, reason: "scan_confirmed", slot };
    }
    // Only Google failed: Naver already ran for this slot, and the next regular scan widens its
    // window from the last full success, so a whole extra scan would only add Google requests.
    if (completed.some((row) => row.status === "partial" && onlyGoogleFailed(row.message))) {
      return { job, dispatched: false, reason: "google_only_partial", slot };
    }

    const running = await selectRows(
      "job_runs",
      `select=started_at&job_type=eq.negative_watch&provider=eq.github_actions&status=eq.started&started_at=gte.${encodeURIComponent(slot)}&limit=1`,
    );
    if (running.length) return { job, dispatched: false, reason: "primary_running", slot };
  } catch (error) {
    // The external scheduler never read the ledger before its on-time request.
    // A ledger hiccup must not cancel the scheduled scan; recover_slot still dedupes in GitHub.
    if (!primarySlot) throw error;
  }

  return dispatchOnce(job, slot, "negative-watch.yml", { recover_slot: slot }, Boolean(primarySlot));
}

async function scheduledReport(job: string, slot: string, inputs: Record<string, string>, done: () => Promise<boolean>) {
  // Same request the external scheduler sends on the hour. It deliberately does not wait for an
  // in-flight preparation run: news-briefing.yml queues it, and schedule_guard.py skips it once the
  // slot is delivered or starts it at once when the preparation failed. Its claim key is separate
  // from the +5 recovery, so accepting this request never suppresses that fallback.
  try {
    if (await done()) return { job, slot, dispatched: false, reason: "already_success" };
  } catch {
    // Unknown delivery state: request anyway, as the external scheduler did.
  }
  return dispatchOnce(job, slot, "news-briefing.yml", inputs, true);
}

async function runPrimaryTick(slot: string) {
  // Neither a public key nor a client-supplied source grants dispatch authority.
  // Only pg_cron can have left a fresh ticket for this exact UTC slot.
  const path = "job_runs?run_key=eq." + encodeURIComponent("scheduler:tick:" + slot)
    + "&job_type=eq.watchdog&provider=eq.supabase_cron&triggered_by=eq.pg_cron";
  const patch = (status: string, fields: Record<string, unknown>, claim = false) =>
    supabaseFetch(path + "&status=eq." + status + "&select=details", {
      method: "PATCH", body: JSON.stringify({ ...fields, last_seen_at: new Date().toISOString() }),
      prefer: claim ? "return=representation" : "return=minimal",
    });
  const tickets = await patch("started", { status: "dispatched" }, true);
  if (!Array.isArray(tickets) || tickets.length !== 1) return { ok: true, skipped: "no_pending_tick" };
  const mode = tickets[0].details?.mode;
  const errors: string[] = [];
  const dispatched: string[] = [];
  if (!Deno.env.get("GITHUB_DISPATCH_TOKEN")) errors.push("missing_github_dispatch_token");
  if (mode !== "primary" && mode !== "observe") errors.push("invalid_scheduler_mode");
  if (!errors.length && mode === "primary") {
    const due = new Date(Date.parse(slot) + kstOffsetMs);
    const hour = String(due.getUTCHours()).padStart(2, "0");
    const jobs: Array<() => Promise<{ job: string; dispatched: boolean }>> = [() => ensureNegativeWatch(slot)];
    if (due.getUTCMinutes() === 0) {
      // Inputs mirror setup_cronjob_org.specs() exactly (test_on_time_requests_match_the_supabase_primary_tick).
      const date = due.toISOString().slice(0, 10);
      if (["08", "13", "18"].includes(hour)) {
        jobs.push(() => scheduledReport("scheduled_daily_report", slot,
          { period_reports: "none", send_slack: "true", report_slot: hour },
          () => dailyReportSucceeded(date, hour)));
      }
      for (const period of ["weekly", "monthly"] as const) {
        if (hour !== "07" || (period === "weekly" ? due.getUTCDay() !== 1 : due.getUTCDate() !== 1)) continue;
        jobs.push(() => scheduledReport("scheduled_" + period + "_report", slot,
          { period_reports: period, send_slack: "true", report_slot: "07" },
          () => periodReportSucceeded(period)));
      }
    }
    // A slow publisher scan or failed dispatch must not block the other jobs.
    const outcomes = await Promise.allSettled(jobs.map(job => job()));
    for (const result of outcomes) {
      if (result.status === "rejected") errors.push(boundedError(result.reason));
      else if (result.value.dispatched) dispatched.push(result.value.job);
    }
  }
  await patch("dispatched", {
    status: errors.length ? "failed" : "success", finished_at: new Date().toISOString(),
    details: { mode, dispatched }, error: errors.join("; ").slice(0, 500),
  });
  return { ok: !errors.length, mode, slot, dispatched, errors };
}

async function ensureReportPreparation() {
  const { hour, minute, weekday, day } = kstNowParts();
  const slot = String(hour + 1).padStart(2, "0");
  const job = "report_preparation";
  const weekly = slot === "07" && weekday === 1;
  const monthly = slot === "07" && day === 1;
  if ((!weekly && !monthly && !["08", "13", "18"].includes(slot)) || minute < 45 || minute >= 57) {
    return { job, dispatched: false, reason: "outside_preparation_window" };
  }
  const date = kstDate();
  const done = slot === "07"
    ? (!weekly || await periodReportSucceeded("weekly")) && (!monthly || await periodReportSucceeded("monthly"))
    : await dailyReportSucceeded(date, slot);
  if (done) return { job, dispatched: false, reason: "already_success", slot };
  const period = weekly && monthly ? "both" : weekly ? "weekly" : monthly ? "monthly" : "none";
  return dispatchOnce(job, expectedAtIso(slot), "news-briefing.yml", {
    report_slot: slot, prepare_for: date, period_reports: period, send_slack: "true", backfill_only: "false",
  });
}

async function dispatchOnce(job: string, slot: string, workflow: string, inputs: Record<string, string>, scheduled = false) {
  // Claim the slot atomically. A successful dispatch is not a completed scan or a sent report.
  // scheduled: the on-time request of a single-use pg_cron ticket. Like the external scheduler it
  // replaces, it still goes out when the ledger cannot be written; GitHub-side guards dedupe it.
  const now = new Date().toISOString();
  const row = {
    run_key: `watchdog:${job}:${slot}`, job_type: "watchdog", expected_at: slot,
    status: "started", started_at: now, last_seen_at: now, finished_at: null,
    triggered_by: scheduled ? "pg_cron" : "supabase_watchdog", provider: scheduled ? "supabase_cron" : "supabase_watchdog",
    workflow, details: { job, slot },
  };
  let claimed: unknown;
  try {
    claimed = await supabaseFetch("job_runs?on_conflict=run_key&select=run_key", {
      method: "POST", body: JSON.stringify([row]), prefer: "resolution=ignore-duplicates,return=representation",
    });
  } catch (error) {
    if (!scheduled) throw error;
    await dispatchWorkflow(workflow, inputs);
    return { job, slot, dispatched: true, reason: "ledger_unavailable" };
  }
  if (!Array.isArray(claimed) || !claimed.length) {
    return { job, slot, dispatched: false, reason: "already_claimed" };
  }
  try {
    await dispatchWorkflow(workflow, inputs);
  } catch (error) {
    const ended = new Date().toISOString();
    try {
      await recordJobRun({ ...row, status: "failed", finished_at: ended, last_seen_at: ended, error: boundedError(error) });
    } catch {
      // Keep the dispatch error; it is the one the operator needs.
    }
    throw error;
  }
  try {
    await recordJobRun({ ...row, status: "watchdog_dispatched", last_seen_at: new Date().toISOString() });
  } catch (error) {
    if (!scheduled) throw error;
  }
  return { job, slot, dispatched: true };
}

async function schedulerHealth() {
  // Read-only liveness for an independent monitor (cron-job.org emails on a non-2xx answer).
  // It exists so that pausing the external dispatchers does not also remove failure alerts.
  const now = Date.now();
  const maxScanAge = configuredMinutes("HEALTH_SCAN_MAX_AGE_MINUTES", 20, 15);
  const problems: string[] = [];
  const scans = await selectRows(
    "negative_watch_runs",
    "select=scanned_at,status,message&status=in.(success,alert_sent,partial,failed)&order=scanned_at.desc&limit=12",
  );
  const lastScan = scans[0]?.scanned_at ? Date.parse(String(scans[0].scanned_at)) : NaN;
  const scanAge = Number.isFinite(lastScan) ? Math.round((now - lastScan) / 60_000) : null;
  if (scanAge === null || scanAge > maxScanAge) problems.push("negative_scan_stale");
  // A partial scan still counts as a scan above, so a source that keeps failing needs its own check.
  const sourceFailures = sourceFailureStreaks(scans);
  for (const [source, limit] of sourceFailureLimits()) {
    if ((sourceFailures[source] || 0) >= limit) problems.push("source_failing:" + source);
  }

  const handover = await selectRows("job_runs", "select=status&run_key=eq.scheduler%3Aexternal-paused&limit=1");
  const primary = handover[0]?.status === "success";
  let tick: Record<string, unknown> | null = null;
  if (primary) {
    const ticks = await selectRows(
      "job_runs",
      "select=status,expected_at&provider=eq.supabase_cron&triggered_by=eq.pg_cron&run_key=like.scheduler%3Atick%3A*&order=expected_at.desc&limit=1",
    );
    tick = ticks[0] || null;
    const expected = tick?.expected_at ? Date.parse(String(tick.expected_at)) : NaN;
    if (!Number.isFinite(expected) || now - expected > 20 * 60_000) problems.push("scheduler_tick_missing");
    else if (tick?.status === "failed") problems.push("scheduler_tick_failed");
    else if (tick?.status !== "success" && now - expected > 5 * 60_000) problems.push("scheduler_tick_unfinished");
  }
  // A report not confirmed by 20 minutes after its slot is an incident, whatever the scheduler did.
  const deliveryGrace = configuredMinutes("HEALTH_REPORT_GRACE_MINUTES", 20, 10) * 60_000;
  const today = kstDate();
  const { weekday, day } = kstNowParts();
  const undelivered: string[] = [];
  for (const slot of ["08", "13", "18"]) {
    if (now < Date.parse(expectedAtIso(slot)) + deliveryGrace) continue;
    if (!(await dailyNotificationSucceeded(today, slot))) undelivered.push(slot);
  }
  if (now >= Date.parse(expectedAtIso("07")) + deliveryGrace) {
    if (weekday === 1 && !(await periodReportSucceeded("weekly"))) undelivered.push("weekly");
    if (day === 1 && !(await periodReportSucceeded("monthly"))) undelivered.push("monthly");
  }
  if (undelivered.length) problems.push("report_undelivered:" + undelivered.join(","));
  return {
    ok: problems.length === 0,
    owner: primary ? "supabase" : "external",
    undelivered_reports: undelivered,
    last_scan_at: Number.isFinite(lastScan) ? new Date(lastScan).toISOString() : null,
    scan_age_minutes: scanAge,
    source_failures: sourceFailures,
    last_tick: tick ? { expected_at: tick.expected_at, status: tick.status } : null,
    problems,
    checked_at: new Date(now).toISOString(),
  };
}

const ALL_SOURCES = "전체";

function failedSources(message: unknown) {
  // negative_watch.py WatchCoverage.result(): "수집 오류: Naver, Google. 마지막 정상 시점부터 재조회 예정"
  const match = /수집 오류:\s*([^.]+)\./.exec(String(message || ""));
  return match ? match[1].split(",").map((item) => item.trim()).filter(Boolean) : [];
}

function onlyGoogleFailed(message: unknown) {
  const sources = failedSources(message);
  return sources.length === 1 && sources[0] === "Google";
}

function sourceFailureStreaks(scans: Record<string, unknown>[]) {
  // Consecutive failures per source, newest scan first; a full success ends every streak.
  const streaks: Record<string, number> = {};
  const open = new Set(["Naver", "Google", ALL_SOURCES]);
  for (const scan of scans) {
    if (scan.status !== "partial" && scan.status !== "failed") break;
    let sources = failedSources(scan.message);
    if (scan.status === "failed" && !sources.length) sources = [ALL_SOURCES];
    for (const source of [...open]) {
      if (sources.includes(source)) streaks[source] = (streaks[source] || 0) + 1;
      else open.delete(source);
    }
    if (!open.size) break;
  }
  return streaks;
}

function sourceFailureLimits(): [string, number][] {
  return [
    ["Naver", configuredMinutes("HEALTH_NAVER_FAIL_STREAK", 3, 2)],
    ["Google", configuredMinutes("HEALTH_GOOGLE_FAIL_STREAK", 6, 3)],
    [ALL_SOURCES, configuredMinutes("HEALTH_SCAN_FAIL_STREAK", 2, 2)],
  ];
}

const OPS_STATE_KEY = "ops_alert:state";
const ACTIONS_URL = "https://github.com/incarmarketing/news-monitor/actions";

function opsChat() {
  const token = Deno.env.get("TELEGRAM_BOT_TOKEN") || "";
  const chatId = Deno.env.get("TELEGRAM_OPS_CHAT_ID") || "";
  return token && chatId ? { token, chatId } : null;
}

function opsProblemKeys(problems: string[]) {
  // One key per undelivered edition, so a second missing slot is announced as new.
  return problems.flatMap((problem) => {
    const [kind, value] = problem.split(":");
    return kind === "report_undelivered" && value ? value.split(",").map((slot) => kind + ":" + slot) : [problem];
  }).sort();
}

type OpsHealth = { problems: string[]; scan_age_minutes: number | null; source_failures: Record<string, number> };

function describeOpsProblem(key: string, health: OpsHealth) {
  const [kind, value] = key.split(":");
  const failures = health.source_failures || {};
  if (kind === "negative_scan_stale") {
    return health.scan_age_minutes === null ? "부정기사 감시 실행 기록 없음" : `부정기사 감시 ${health.scan_age_minutes}분째 멈춤`;
  }
  if (kind === "source_failing") {
    const label = value === "Naver" ? "네이버" : value === "Google" ? "구글" : "전체";
    return `${label} 수집 ${failures[value] || "여러"}회 연속 실패`;
  }
  if (kind === "report_undelivered") {
    const label = value === "weekly" ? "주간 보고서" : value === "monthly" ? "월간 보고서" : `${value}시 정기보고서`;
    return `${label} 미발송(정시+20분 경과). 보류 건이면 미수신 확인 후 Telegram Daily Report를 confirmed_missing으로 1회 실행`;
  }
  if (kind === "scheduler_tick_missing") return "Supabase 정시 예약 티켓 누락";
  if (kind === "scheduler_tick_failed") return "Supabase 정시 예약 실행 실패";
  if (kind === "scheduler_tick_unfinished") return "Supabase 정시 예약 미완료";
  return key;
}

function kstStamp(ms: number) {
  const date = new Date(ms + 9 * 3600_000);
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())} ${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())}`;
}

type TelegramReply = { ok: boolean; status: number; description: string; messageId: number };

async function telegramCall(chat: { token: string; chatId: string }, method: string, params: Record<string, unknown>): Promise<TelegramReply> {
  const response = await fetchWithTimeout(`https://api.telegram.org/bot${chat.token}/${method}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ chat_id: chat.chatId, ...params }),
  }, 10_000);
  const body = await response.json().catch(() => null);
  // Never echo the URL: it carries the bot token.
  return {
    ok: response.ok && body?.ok === true,
    status: response.status,
    description: String(body?.description || ""),
    messageId: Number(body?.result?.message_id) || 0,
  };
}

async function sendOpsTelegram(chat: { token: string; chatId: string }, text: string) {
  const reply = await telegramCall(chat, "sendMessage", { text, disable_web_page_preview: true });
  if (!reply.ok) throw new Error(`telegram_${reply.status}`);
}

const OPS_BOARD_KEY = "ops_status:board";
type OpsBoardHealth = OpsHealth & { last_scan_at: string | null };

async function chatTag(chatId: string) {
  // Remember which chat the pinned message lives in without storing the chat ID itself.
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(chatId));
  return [...new Uint8Array(digest)].slice(0, 6).map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

function kstClock(iso: unknown) {
  const ms = Date.parse(String(iso || ""));
  return Number.isFinite(ms) ? kstStamp(ms).slice(6) : "";
}

async function buildOpsBoard(health: OpsBoardHealth) {
  // Everything here is read from execution and delivery records, never from accepted requests.
  const now = Date.now();
  const since = new Date(now - 24 * 3600_000).toISOString();
  const runs = await selectRows("negative_watch_runs", `select=status,message&scanned_at=gte.${encodeURIComponent(since)}&limit=1000`);
  // A scan that failed without naming a source lost every source.
  const failedIn = (row: Record<string, unknown>) => {
    if (row.status !== "partial" && row.status !== "failed") return [];
    const named = failedSources(row.message);
    return row.status === "failed" && !named.length ? ["Naver", "Google"] : named;
  };
  const bounds = kstDayBoundsIso();
  const sends = await selectRows(
    "notification_sends",
    `select=title,message_type,status,sent_at&channel=eq.telegram&created_at=gte.${encodeURIComponent(bounds.start)}&created_at=lt.${encodeURIComponent(bounds.end)}&limit=500`,
  );
  const today = kstDate();
  const slotLabel = (slot: string, types: string[], title?: string) => {
    const rows = sends.filter((row) => types.includes(String(row.message_type)) && (!title || row.title === title));
    const done = rows.find((row) => row.status === "success");
    if (done) return `✅ ${kstClock(done.sent_at)}`;
    if (rows.some((row) => row.status === "unknown" || row.status === "pending")) return "⚠️ 발송 확인 필요";
    const due = Date.parse(expectedAtIso(slot));
    if (now < due) return "⏳ 대기";
    return now < due + 20 * 60_000 ? "🔄 진행 중" : "❌ 미발송";
  };
  const daily = ["08", "13", "18"].map((slot) =>
    `${slot}시  ${slotLabel(slot, ["daily_report", "daily_report_manual"], dailyNotificationTitle(today, slot))}`
  );
  const { weekday, day } = kstNowParts();
  const period: string[] = [];
  if (weekday === 1) period.push(`주간  ${slotLabel("07", ["weekly_report", "weekly_report_manual"])}`);
  if (day === 1) period.push(`월간  ${slotLabel("07", ["monthly_report", "monthly_report_manual"])}`);
  const alerts = sends.filter((row) => row.message_type === "negative_alert" && row.status === "success").length;
  const failures = health.source_failures || {};
  const lastScan = health.last_scan_at
    ? `마지막 확인 ${kstClock(health.last_scan_at)} (${health.scan_age_minutes}분 전)`
    : "실행 기록 없음";
  const limits = Object.fromEntries(sourceFailureLimits());
  const sourceLine = (source: string, label: string) => {
    const streak = (failures[source] || 0) + (failures[ALL_SOURCES] || 0);
    const total = runs.filter((row) => failedIn(row).includes(source)).length;
    if (streak >= limits[source]) return `${label} ❌ 연속 실패 ${streak}회`;
    if (total) return `${label} ⚠️ 간헐 실패 (24시간 ${runs.length}회 중 ${total}회)`;
    return `${label} ✅ 정상`;
  };
  const degraded = (failures.Naver || 0) + (failures.Google || 0) + (failures[ALL_SOURCES] || 0) > 0;
  const icon = health.problems.length ? "🔴" : degraded ? "🟡" : "🟢";
  const problems = opsProblemKeys(health.problems);
  // Telegram renders in a proportional font, so the layout uses one fact per line and
  // bold section titles instead of space-padded columns.
  const html = (value: string) => value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const watchState = health.problems.includes("negative_scan_stale") ? "멈춤" : "정상";
  return [
    `${icon} <b>뉴스모니터 운영현황</b>`,
    `${kstStamp(now)} 갱신`,
    "",
    `<b>🛰 부정기사 감시 · ${watchState}</b>`,
    lastScan,
    sourceLine("Naver", "네이버"),
    sourceLine("Google", "구글"),
    "",
    "<b>📰 정기보고서 (오늘)</b>",
    ...daily,
    ...period,
    "",
    `<b>🚨 당사 부정 경보</b> · 오늘 ${alerts}건`,
    `<b>⚙️ 시스템 경보</b> · ${problems.length ? "" : "없음"}`,
    ...problems.map((key) => "- " + html(describeOpsProblem(key, health))),
  ].join("\n");
}

async function updateOpsBoard(health: OpsBoardHealth) {
  // One status message in the operator chat, rewritten on every health check. Edits are silent;
  // only the first message (or a replacement for a deleted one) is posted, also silently.
  const chat = opsChat();
  if (!chat) return { updated: false, reason: "ops_chat_not_configured" };
  const text = await buildOpsBoard(health);
  const tag = await chatTag(chat.chatId);
  const rows = await selectRows("job_runs", `select=details&run_key=eq.${encodeURIComponent(OPS_BOARD_KEY)}&limit=1`);
  const state = (rows[0]?.details || {}) as Record<string, unknown>;
  const previous = state.chat === tag ? Number(state.message_id) || 0 : 0;
  if (previous) {
    const edit = await telegramCall(chat, "editMessageText", { message_id: previous, text, parse_mode: "HTML", disable_web_page_preview: true });
    if (edit.ok || /not modified/i.test(edit.description)) return { updated: true, message_id: previous };
    if (!/not found|can't be edited|MESSAGE_ID_INVALID/i.test(edit.description)) throw new Error(`telegram_${edit.status}`);
  }
  const sent = await telegramCall(chat, "sendMessage", { text, parse_mode: "HTML", disable_notification: true, disable_web_page_preview: true });
  if (!sent.ok || !sent.messageId) throw new Error(`telegram_${sent.status}`);
  // Pinning needs the bot to be an admin with pin rights; without it the operator pins once by hand.
  const pin = await telegramCall(chat, "pinChatMessage", { message_id: sent.messageId, disable_notification: true })
    .catch(() => ({ ok: false } as TelegramReply));
  const iso = new Date().toISOString();
  await recordJobRun({
    run_key: OPS_BOARD_KEY,
    job_type: "watchdog",
    provider: "supabase_health",
    triggered_by: "health",
    status: "success",
    last_seen_at: iso,
    details: { message_id: sent.messageId, chat: tag, created_at: iso, pinned: pin.ok },
  });
  return { updated: true, created: true, message_id: sent.messageId, pinned: pin.ok };
}

async function notifyOps(health: OpsHealth) {
  // System alerts go to a separate operator chat: once per new problem, a reminder while it
  // lasts, and once on recovery. The state only advances after Telegram accepted the message.
  const chat = opsChat();
  if (!chat) return { sent: false, reason: "ops_chat_not_configured" };
  const now = Date.now();
  const current = opsProblemKeys(health.problems);
  const rows = await selectRows("job_runs", `select=details&run_key=eq.${encodeURIComponent(OPS_STATE_KEY)}&limit=1`);
  const state = (rows[0]?.details || {}) as Record<string, unknown>;
  const previous = Array.isArray(state.problems) ? state.problems.map(String) : [];
  const added = current.filter((key) => !previous.includes(key));
  const lastSent = Date.parse(String(state.sent_at || ""));
  const reminderMs = configuredMinutes("OPS_ALERT_REMINDER_MINUTES", 180, 60) * 60_000;
  const remind = current.length > 0 && !added.length && (!Number.isFinite(lastSent) || now - lastSent >= reminderMs);

  let text = "";
  if (added.length || remind) {
    const title = added.length ? "🚨 [뉴스모니터 시스템 경보]" : "⏳ [뉴스모니터 시스템 경보 계속]";
    text = [`${title} ${kstStamp(now)}`, ...current.map((key) => "- " + describeOpsProblem(key, health)), "", ACTIONS_URL].join("\n");
  } else if (!current.length && previous.length) {
    text = `✅ [뉴스모니터 시스템 정상화] ${kstStamp(now)}\n이전 경보가 모두 해소됐습니다.`;
  }
  const changed = current.join("|") !== previous.join("|");
  if (!text && !changed) return { sent: false, reason: current.length ? "already_alerted" : "healthy" };
  if (text) await sendOpsTelegram(chat, text);
  const iso = new Date(now).toISOString();
  await recordJobRun({
    run_key: OPS_STATE_KEY,
    job_type: "watchdog",
    provider: "supabase_health",
    triggered_by: "health",
    status: "success",
    last_seen_at: iso,
    details: { problems: current, sent_at: text ? iso : state.sent_at || null },
  });
  return { sent: Boolean(text), problems: current };
}

async function notifyOpsUnreachable() {
  const chat = opsChat();
  if (!chat) return { sent: false, reason: "ops_chat_not_configured" };
  if (new Date(Date.now()).getUTCMinutes() >= 10) return { sent: false, reason: "hourly_throttle" };
  await sendOpsTelegram(chat, `🚨 [뉴스모니터 시스템 경보] ${kstStamp(Date.now())}\n- Supabase DB 응답 없음: 감시·보고서 상태 확인 불가 (매시 1회 알림)\n\n${ACTIONS_URL}`);
  return { sent: true, problems: ["database_unreachable"] };
}

const OPS_SEEN_KEY = "ops_health:seen";

async function noteDatabaseReachable() {
  // An outage alert cannot be recorded in the database it is about. Each good check leaves its time
  // instead: if the check that sends the hourly alert (minute 0-9) is missing since then, the alert
  // went out and is now over. The time only advances after Telegram accepted the recovery message.
  const chat = opsChat();
  if (!chat) return { sent: false, reason: "ops_chat_not_configured" };
  const now = Date.now();
  const rows = await selectRows("job_runs", `select=details&run_key=eq.${encodeURIComponent(OPS_SEEN_KEY)}&limit=1`);
  const seen = Date.parse(String((rows[0]?.details as Record<string, unknown> | undefined)?.at || ""));
  const margin = 8 * 60_000;
  const from = seen + margin;
  const until = now - margin;
  const hour = 3600_000;
  // Does the silent span touch the first ten minutes of any hour?
  const missed = Number.isFinite(seen) && from <= until && (from % hour < 10 * 60_000 || Math.ceil(from / hour) * hour <= until);
  if (missed) {
    await sendOpsTelegram(chat, `✅ [뉴스모니터 시스템 정상화] ${kstStamp(now)}\n상태 점검과 Supabase DB 응답이 정상입니다. (직전 정상 확인 ${kstStamp(seen)})`);
  }
  const iso = new Date(now).toISOString();
  await recordJobRun({
    run_key: OPS_SEEN_KEY,
    job_type: "watchdog",
    provider: "supabase_health",
    triggered_by: "health",
    status: "success",
    last_seen_at: iso,
    details: { at: iso },
  });
  return { sent: missed };
}

function dueDailySlots() {
  const now = kstNowParts();
  const grace = configuredMinutes("WATCHDOG_DAILY_GRACE_MINUTES", 5, 5);
  return ["08", "13", "18"].filter((slot) => {
    const due = new Date(Date.UTC(now.year, now.month - 1, now.day, Number(slot) - 9, grace, 0));
    return Date.now() >= due.getTime();
  });
}

function duePeriodReports(): PeriodReportKind[] {
  const now = kstNowParts();
  const grace = configuredMinutes("WATCHDOG_REPORT_GRACE_MINUTES", 40, 30);
  const due = new Date(Date.UTC(now.year, now.month - 1, now.day, 7 - 9, grace, 0));
  if (Date.now() < due.getTime()) return [];

  const result: PeriodReportKind[] = [];
  if (now.weekday === 1) result.push("weekly");
  if (now.day === 1) result.push("monthly");
  return result;
}

async function dailyNotificationSucceeded(date: string, slot: string) {
  const rows = await selectRows(
    "notification_sends",
    `select=id&channel=eq.telegram&message_type=in.(daily_report,daily_report_manual)&title=eq.${encodeURIComponent(dailyNotificationTitle(date, slot))}&status=eq.success&limit=1`,
  );
  return rows.length > 0;
}

async function dailyReportSucceeded(date: string, slot: string) {
  const reportRows = await selectRows(
    "report_runs",
    `select=run_key&report_date=eq.${encodeURIComponent(date)}&report_slot=eq.${encodeURIComponent(slot)}&limit=1`,
  );
  const jobRows = await selectRows(
    "job_runs",
    `select=run_key&run_key=in.(${encodeURIComponent(`daily_report:${date}:${slot}`)},${encodeURIComponent(`daily_report:${date}:${slot}:generated`)})&status=eq.success&limit=1`,
  );
  const notificationRows = await selectRows(
    "notification_sends",
    `select=id&channel=eq.telegram&message_type=in.(daily_report,daily_report_manual)&title=eq.${encodeURIComponent(dailyNotificationTitle(date, slot))}&status=eq.success&limit=1`,
  );
  return (reportRows.length > 0 || jobRows.length > 0) && notificationRows.length > 0;
}

async function periodReportSucceeded(period: PeriodReportKind) {
  const config = periodReports[period];
  const bounds = kstDayBoundsIso();
  const sendRows = await selectRows(
    "notification_sends",
    `select=id&channel=eq.telegram&message_type=in.(${config.messageType},${config.messageType}_manual)&status=eq.success&sent_at=gte.${encodeURIComponent(bounds.start)}&sent_at=lt.${encodeURIComponent(bounds.end)}&limit=1`,
  );
  return sendRows.length > 0;
}

function isHeldDelivery(rows: Record<string, unknown>[]) {
  // Unconfirmed, or reserved by a run that never finished: Telegram may already have shown it.
  const stale = Date.now() - 10 * 60_000;
  return rows.some((row) => row.status === "unknown"
    || (row.status === "pending" && Date.parse(String(row.sent_at || "")) < stale));
}

async function dailyDeliveryHeld(date: string, slot: string) {
  return isHeldDelivery(await selectRows(
    "notification_sends",
    `select=status,sent_at&channel=eq.telegram&message_type=in.(daily_report,daily_report_manual)&title=eq.${encodeURIComponent(dailyNotificationTitle(date, slot))}&status=in.(unknown,pending)&limit=5`,
  ));
}

async function periodDeliveryHeld(period: PeriodReportKind) {
  const config = periodReports[period];
  const bounds = kstDayBoundsIso();
  return isHeldDelivery(await selectRows(
    "notification_sends",
    `select=status,sent_at&channel=eq.telegram&message_type=in.(${config.messageType},${config.messageType}_manual)&status=in.(unknown,pending)&sent_at=gte.${encodeURIComponent(bounds.start)}&sent_at=lt.${encodeURIComponent(bounds.end)}&limit=5`,
  ));
}

function dailyNotificationTitle(reportDate: string, slot: string) {
  return `언론 동향 ${reportDate} ${slot}`;
}

async function hasFreshDispatch(runKey: string, maxAgeMinutes = configuredMinutes("WATCHDOG_INFLIGHT_MINUTES", 30, 10)) {
  const rows = await selectRows(
    "job_runs",
    `select=run_key,status,last_seen_at&run_key=eq.${encodeURIComponent(runKey)}&limit=1`,
  );
  const row = rows[0];
  if (!row) return false;
  if (!["started", "dispatched", "watchdog_dispatched", "success"].includes(String(row.status))) return false;
  const seenAt = row.last_seen_at ? new Date(String(row.last_seen_at)) : null;
  return Boolean(seenAt && Date.now() - seenAt.getTime() < maxAgeMinutes * 60 * 1000);
}

async function hasFreshWatchdogDispatch(runKey: string, maxAgeMinutes: number) {
  return hasFreshDispatch(runKey, maxAgeMinutes);
}

function reportDispatchCooldownMinutes() {
  return configuredMinutes("WATCHDOG_REPORT_RETRY_MINUTES", 30, 20);
}

function configuredMinutes(name: string, fallback: number, minimum: number) {
  const raw = Number(Deno.env.get(name) || String(fallback));
  return Number.isFinite(raw) ? Math.max(minimum, raw) : fallback;
}

async function dispatchWorkflow(workflow: string, inputs?: Record<string, string>) {
  const token = Deno.env.get("GITHUB_DISPATCH_TOKEN");
  if (!token) {
    throw new Error("missing_github_dispatch_token");
  }
  const payload: Record<string, unknown> = { ref };
  if (inputs && Object.keys(inputs).length) payload.inputs = inputs;

  const url = `https://api.github.com/repos/${owner}/${repo}/actions/workflows/${workflow}/dispatches`;
  let lastError = "github_dispatch_failed";
  for (let attempt = 1; attempt <= githubDispatchAttempts; attempt += 1) {
    try {
      const response = await fetchWithTimeout(url, {
        method: "POST",
        headers: {
          Accept: "application/vnd.github+json",
          Authorization: `Bearer ${token}`,
          "X-GitHub-Api-Version": githubApiVersion,
          "Content-Type": "application/json",
        },
        body: JSON.stringify(payload),
      }, githubRequestTimeoutMs);
      if (response.ok) return { status: response.status, workflow };

      const detail = (await response.text()).slice(0, 500);
      lastError = `github_dispatch_failed_${response.status}: ${detail}`;
      if (!isTransientStatus(response.status) || attempt === githubDispatchAttempts) break;
    } catch (error) {
      lastError = boundedError(error);
      if (attempt === githubDispatchAttempts) break;
    }
    await delay(1500);
  }
  throw new Error(lastError);
}

async function selectRows(table: string, query: string) {
  const result = await supabaseFetch(`${table}?${query}`, { method: "GET" });
  return Array.isArray(result) ? result : [];
}

async function recordJobRun(row: Record<string, unknown>) {
  await supabaseFetch("job_runs?on_conflict=run_key", {
    method: "POST",
    body: JSON.stringify([row]),
    prefer: "resolution=merge-duplicates,return=minimal",
  });
}

async function supabaseFetch(path: string, options: { method: string; body?: string; prefer?: string }) {
  const url = Deno.env.get("SUPABASE_URL")?.replace(/\/$/, "");
  const serviceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
  if (!url || !serviceKey) {
    throw new Error("missing_supabase_service_config");
  }
  const response = await fetchWithTimeout(`${url}/rest/v1/${path}`, {
    method: options.method,
    cache: "no-store",
    headers: {
      apikey: serviceKey,
      Authorization: `Bearer ${serviceKey}`,
      "Content-Type": "application/json",
      Prefer: options.prefer || "",
    },
    body: options.body,
  }, supabaseRequestTimeoutMs);
  const text = await response.text();
  if (!response.ok) {
    throw new Error(`supabase_rest_${response.status}: ${text}`);
  }
  return text ? JSON.parse(text) : true;
}

async function safeJson<T>(req: Request): Promise<T> {
  try {
    return await req.json();
  } catch {
    return {} as T;
  }
}

function jsonResponse(payload: unknown, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      ...corsHeaders,
      "Content-Type": "application/json; charset=utf-8",
    },
  });
}

function isAllowedRequest(req: Request, action: string) {
  const schedulerSecret = Deno.env.get("SCHEDULER_SECRET");
  if (schedulerSecret && req.headers.get("x-scheduler-secret") === schedulerSecret) return true;
  if (action !== "watchdog" && action !== "health") return false;
  if (isAllowedApiKey(req.headers.get("apikey"))) return true;
  const authorization = req.headers.get("authorization") || "";
  if (authorization.toLowerCase().startsWith("bearer ") && isAllowedApiKey(authorization.slice(7))) return true;
  return false;
}

async function fetchWithTimeout(url: string, init: RequestInit, timeoutMs: number) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new Error(`request_timeout_${timeoutMs}`);
    }
    throw error;
  } finally {
    clearTimeout(timeoutId);
  }
}

function isTransientStatus(status: number) {
  return status === 429 || status >= 500;
}

function boundedError(error: unknown) {
  return String(error instanceof Error ? error.message : error).slice(0, 500);
}

function delay(milliseconds: number) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

function isAllowedApiKey(apiKey: string | null) {
  if (!apiKey) return false;
  const allowed = new Set<string>();
  const anonKey = Deno.env.get("SUPABASE_ANON_KEY");
  if (anonKey) allowed.add(anonKey);
  const publicAnonKey = Deno.env.get("PUBLIC_SUPABASE_ANON_KEY");
  if (publicAnonKey) allowed.add(publicAnonKey);
  const publishableKey = Deno.env.get("SUPABASE_PUBLISHABLE_KEY");
  if (publishableKey) allowed.add(publishableKey);
  const publicPublishableKey = Deno.env.get("PUBLIC_SUPABASE_PUBLISHABLE_KEY");
  if (publicPublishableKey) allowed.add(publicPublishableKey);
  const publishableKeys = Deno.env.get("SUPABASE_PUBLISHABLE_KEYS");
  if (publishableKeys) {
    try {
      const parsed = JSON.parse(publishableKeys);
      if (typeof parsed === "string") allowed.add(parsed);
      else if (parsed && typeof parsed === "object") {
        Object.values(parsed).forEach((value) => {
          if (typeof value === "string") allowed.add(value);
        });
      }
    } catch {
      allowed.add(publishableKeys);
    }
  }
  return allowed.has(apiKey);
}

function sanitizeWorkflow(value: string) {
  return ["news-briefing.yml", "negative-watch.yml", "regulator-releases.yml"].includes(value) ? value : "news-briefing.yml";
}

function sanitizeWorkflowInputs(workflow: string, inputs?: Record<string, string | boolean>) {
  if (workflow === "negative-watch.yml" || workflow === "regulator-releases.yml") return {};
  return sanitizeInputs(inputs || {
    period_reports: "none",
    send_slack: "false",
    report_slot: "auto",
    backfill_only: "false",
  });
}

function sanitizeInputs(inputs: Record<string, string | boolean>) {
  const result: Record<string, string> = {};
  const period = String(inputs.period_reports || "none");
  result.period_reports = ["none", "weekly", "monthly", "both"].includes(period) ? period : "none";
  const sendSlack = String(inputs.send_slack || "false") === "true";
  result.send_slack = sendSlack ? "true" : "false";
  const slot = String(inputs.report_slot || "auto");
  result.report_slot = ["auto", "07", "08", "13", "18"].includes(slot) ? slot : "auto";
  result.force_slack_send = String(inputs.force_slack_send || "false") === "true" ? "true" : "false";
  result.dashboard_send = String(inputs.dashboard_send || "false") === "true" ? "true" : "false";
  result.backfill_only = String(inputs.backfill_only || "false") === "true" ? "true" : "false";
  const reportMonth = String(inputs.report_month || "").trim();
  if (/^20\d{2}-(0[1-9]|1[0-2])$/.test(reportMonth)) {
    result.report_month = reportMonth;
  }
  return result;
}

function kstNowParts() {
  const shifted = new Date(Date.now() + kstOffsetMs);
  return {
    year: shifted.getUTCFullYear(),
    month: shifted.getUTCMonth() + 1,
    day: shifted.getUTCDate(),
    hour: shifted.getUTCHours(),
    minute: shifted.getUTCMinutes(),
    weekday: shifted.getUTCDay(),
  };
}

function kstDate() {
  const p = kstNowParts();
  return `${p.year}-${String(p.month).padStart(2, "0")}-${String(p.day).padStart(2, "0")}`;
}

function kstDayBoundsIso() {
  const p = kstNowParts();
  const start = new Date(Date.UTC(p.year, p.month - 1, p.day, -9, 0, 0));
  const end = new Date(start.getTime() + 24 * 60 * 60 * 1000);
  return { start: start.toISOString(), end: end.toISOString() };
}

function expectedAtIso(slot: string) {
  const p = kstNowParts();
  return new Date(Date.UTC(p.year, p.month - 1, p.day, Number(slot) - 9, 0, 0)).toISOString();
}
