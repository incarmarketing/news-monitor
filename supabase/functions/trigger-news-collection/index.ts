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
      const health = await schedulerHealth();
      return jsonResponse(health, health.ok ? 200 : 503);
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
      `select=scanned_at&status=in.(success,alert_sent)&scanned_at=gte.${encodeURIComponent(slot)}&limit=1`,
    );
    if (completed.length) return { job, dispatched: false, reason: "scan_confirmed", slot };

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
    "select=scanned_at,status&status=in.(success,alert_sent,partial,failed)&order=scanned_at.desc&limit=1",
  );
  const lastScan = scans[0]?.scanned_at ? Date.parse(String(scans[0].scanned_at)) : NaN;
  const scanAge = Number.isFinite(lastScan) ? Math.round((now - lastScan) / 60_000) : null;
  if (scanAge === null || scanAge > maxScanAge) problems.push("negative_scan_stale");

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
    last_tick: tick ? { expected_at: tick.expected_at, status: tick.status } : null,
    problems,
    checked_at: new Date(now).toISOString(),
  };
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
