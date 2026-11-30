-- Recollection must not resurrect a reviewed duplicate or discard saved link aliases.
create or replace function public.preserve_news_article_alias_registry()
returns trigger
language plpgsql
set search_path = public
as $$
declare
  aliases jsonb;
begin
  if jsonb_typeof(old.raw->'articleAliases') = 'array' then
    select jsonb_agg(item order by item->>'articleHash', item->>'link') into aliases
    from (
      select distinct item
      from jsonb_array_elements(
        old.raw->'articleAliases' ||
        case when jsonb_typeof(new.raw->'articleAliases') = 'array' then new.raw->'articleAliases' else '[]'::jsonb end
      ) as entries(item)
      where jsonb_typeof(item) = 'object'
        and coalesce(nullif(item->>'articleHash', ''), nullif(item->>'link', '')) is not null
    ) as unique_aliases;
    new.raw := coalesce(new.raw, '{}'::jsonb) || jsonb_build_object('articleAliases', coalesce(aliases, '[]'::jsonb));
  end if;
  if old.raw->>'_duplicate_of' is not null then
    new.raw := coalesce(new.raw, '{}'::jsonb) || jsonb_build_object(
      '_duplicate_of', old.raw->>'_duplicate_of',
      '_canonical_article_hash', old.raw->>'_duplicate_of'
    );
  end if;
  return new;
end;
$$;

revoke all on function public.preserve_news_article_alias_registry() from public, anon, authenticated;
create trigger preserve_news_article_alias_registry
before update of raw on public.news_articles
for each row execute function public.preserve_news_article_alias_registry();
