-- A publisher arriving after its RSS copy owns the identity. Never delete the
-- original feed record: historic links, feedback and receipts still point to it.
create or replace function private.reconcile_google_article_aliases()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
  if new.raw->>'_duplicate_of' is not null
     or new.link ~* '^https?://news\.google\.'
     or new.tone = 'exclude' then
    return new;
  end if;

  update public.news_articles as g
     set category = new.category,
         tone = new.tone,
         negative_target = new.negative_target,
         alert_eligible = false,
         raw = coalesce(g.raw, '{}'::jsonb) || jsonb_build_object(
           '_duplicate_of', new.article_hash,
           '_canonical_article_hash', new.article_hash,
           '_prior_portal_classification', jsonb_build_object(
             'category', g.category, 'tone', g.tone,
             'negative_target', g.negative_target, 'alert_eligible', g.alert_eligible),
           '_category', new.category, 'category', new.category,
           '_tone', new.tone, 'tone', new.tone, 'alert_eligible', false,
           '_ai_context', coalesce(nullif(g.raw->'_ai_context', 'null'::jsonb), '{}'::jsonb)
             || jsonb_build_object('category', new.category, 'tone', new.tone,
                                   'negative_target', new.negative_target, 'alert_eligible', false))
    from jsonb_array_elements(new.raw->'articleAliases') as a(item)
   where g.article_hash = a.item->>'articleHash'
     and g.link = a.item->>'link'
     and g.article_hash = encode(sha256(convert_to(g.link, 'UTF8')), 'hex')
     and g.link ~ '^https://news\.google\.com/(rss/)?articles/'
     and g.article_hash <> new.article_hash
     and g.source = new.source
     and g.raw->>'_duplicate_of' is null
     and g.raw->>'_feedback_applied' is distinct from 'true'
     and g.tone <> 'exclude'
     and (not coalesce(g.alert_eligible, false) or new.alert_eligible is true)
     and (g.tone <> 'negative' or new.tone = 'negative')
     and not exists (select 1 from public.classification_feedback f where f.article_hash = g.article_hash);
  return new;
end;
$$;

revoke all on function private.reconcile_google_article_aliases() from public, anon, authenticated;
create trigger reconcile_google_article_aliases
after insert or update of raw on public.news_articles
for each row
when (jsonb_typeof(new.raw->'articleAliases') = 'array' and new.raw->'articleAliases' <> '[]'::jsonb)
execute function private.reconcile_google_article_aliases();
