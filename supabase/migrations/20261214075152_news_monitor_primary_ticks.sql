-- Observation only until the external scheduler has acknowledged a handover.
-- pg_net posts after commit, so the Edge worker can claim the ticket atomically.
create or replace function private.news_monitor_primary_tick()
returns void
language plpgsql
security invoker
set search_path = ''
as $$
declare
  t timestamptz := statement_timestamp();
  slot timestamptz := date_bin(interval '10 minutes', t, timestamptz '2000-01-01 00:00:00+00');
  live boolean;
begin
  if t >= slot + interval '2 minutes' then return; end if;
  select exists (
    select 1 from public.job_runs
    where run_key = 'scheduler:external-paused' and provider = 'cron_job_org'
      and job_type = 'watchdog' and status = 'success'
  ) into live;
  insert into public.job_runs
    (run_key, job_type, expected_at, started_at, triggered_by, provider, status, details)
  values (
    'scheduler:tick:' || to_char(slot at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS".000Z"'),
    'watchdog', slot, t, 'pg_cron', 'supabase_cron', 'started',
    jsonb_build_object('mode', case when live then 'primary' else 'observe' end)
  ) on conflict (run_key) do nothing;
  if not found then return; end if;
  if private.news_monitor_supabase_watchdog() is null then
    raise exception 'Missing news-monitor watchdog configuration';
  end if;
end;
$$;

revoke all on function private.news_monitor_primary_tick() from public, anon, authenticated;
select cron.schedule('news-monitor-primary', '*/10 * * * *', 'select private.news_monitor_primary_tick();');
