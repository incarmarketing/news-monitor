-- One-off operational audit. Seed the frozen set separately, never in git.
create table private.google_redirect_audit (
  article_id bigint primary key,
  google_url text not null check (google_url like 'https://news.google.com/rss/articles/%'),
  prior boolean not null default false,
  state text not null default 'pending' check (state in ('pending', 'resolved', 'manual')),
  destination text,
  kind text check (kind in ('other', 'feed', 'media', 'review')),
  revision integer not null default 0,
  attempts integer not null default 0,
  limits integer not null default 0,
  last_result text,
  checked_at timestamptz,
  available_at timestamptz not null default now(),
  pause_until timestamptz,
  check ((state = 'resolved') = (destination is not null)),
  check ((state = 'resolved') = (kind is not null)),
  check (not prior or state = 'resolved'),
  check (destination is null or destination ~ '^https?://[^[:space:]]+$')
);

alter table private.google_redirect_audit enable row level security;
revoke all on private.google_redirect_audit from public, anon, authenticated, service_role;
grant select, update (state, destination, kind, revision, attempts, limits,
  last_result, checked_at, available_at, pause_until)
  on private.google_redirect_audit to service_role;
create policy only_service on private.google_redirect_audit for all to service_role
  using (true) with check (true);

-- Only the trusted job may call this. Replaying a partially saved batch is safe:
-- both the expected revision and the pending state must still match.
create function public.google_redirect_audit_batch(p_results jsonb default '[]'::jsonb)
returns jsonb language plpgsql security invoker set search_path = ''
as $$
declare
  pause_at timestamptz;
  ready jsonb := '[]'::jsonb;
  stats jsonb;
begin
  if jsonb_typeof(p_results) is distinct from 'array' or jsonb_array_length(p_results) > 20 then
    raise exception 'invalid batch size';
  end if;
  if jsonb_array_length(p_results) > 0 then
    update private.google_redirect_audit a
    set revision = a.revision + 1,
        checked_at = now(),
        last_result = e.outcome,
        state = case when e.outcome = 'resolved' then 'resolved'
                     when e.outcome = 'limit' then 'pending'
                     when a.attempts >= 2 then 'manual' else 'pending' end,
        attempts = a.attempts + case when e.outcome = 'limit' then 0 else 1 end,
        limits = case when e.outcome = 'limit' then a.limits + 1 else 0 end,
        destination = e.target,
        kind = e.kind,
        available_at = case when e.outcome in ('resolved','limit') then now()
                       when a.attempts = 0 then now() + interval '1 hour'
                       else now() + interval '6 hours' end,
        pause_until = case when e.outcome = 'limit' then greatest(
          e.retry_after,
          now() + least(interval '6 hours',
            (case when e.code = 429 then interval '15 minutes' else interval '1 hour' end)
              * power(2, least(a.limits, 5))::double precision))
          when e.stop_batch then now() + interval '30 minutes'
          else now() + interval '7 minutes' end
    from jsonb_to_recordset(p_results) as e(
      id bigint, revision integer, outcome text, target text, kind text,
      code integer, retry_after timestamptz, stop_batch boolean)
    where a.article_id = e.id and a.revision = e.revision
      and a.state = 'pending' and not a.prior
      and (e.outcome in ('limit','resolved','timeout','unavailable') or e.outcome ~ '^http[45][0-9]{2}$');
  end if;

  select max(pause_until), jsonb_build_object(
    'total', count(*), 'prior', count(*) filter (where prior),
    'resolved', count(*) filter (where state = 'resolved'),
    'pending', count(*) filter (where state = 'pending'),
    'manual', count(*) filter (where state = 'manual'),
    'feed', count(*) filter (where not prior and kind = 'feed'),
    'media', count(*) filter (where not prior and kind = 'media'),
    'review', count(*) filter (where not prior and kind = 'review'),
    'limits', coalesce(max(limits),0)
  ) into pause_at, stats from private.google_redirect_audit;

  if pause_at is null or pause_at <= now() then
    select coalesce(jsonb_agg(to_jsonb(b) order by b.attempts desc, b.id desc), '[]'::jsonb)
    into ready from (
      select article_id as id, google_url as url, revision, attempts
      from private.google_redirect_audit
      where state = 'pending' and available_at <= now()
      order by attempts desc, article_id desc limit 20
    ) b;
  end if;
  return jsonb_build_object('stats', stats, 'batch', ready);
end;
$$;

revoke all on function public.google_redirect_audit_batch(jsonb) from public, anon, authenticated;
grant execute on function public.google_redirect_audit_batch(jsonb) to service_role;
notify pgrst, 'reload schema';
