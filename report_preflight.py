"""Last gate between ranking and saving/sending a daily edition."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import os
import time

import requests

import archiver
from article_aliases import (article_link_aliases, collapse_portal_article_aliases,
                             matches_publisher_headline, publication_timestamp, publisher_story_id)
from article_quality import is_feed_url, is_kuki_portal, is_media_url, is_non_article_result
import publisher_identity
import report_window
import supabase_store


def previous_publications(window: dict) -> set:
    end = window["end"].astimezone(archiver.KST)
    cutoff = end - timedelta(days=30)
    keys = set()
    # Read the stable edition files once. Do not include unranked collection_keys,
    # today's own rerun, live previews or a later edition during a backfill.
    for days in range(31):
        for slot in report_window.DAILY_SLOTS:
            stamp = (end - timedelta(days=days)).replace(hour=int(slot), minute=0, second=0, microsecond=0)
            if not cutoff <= stamp < end:
                continue
            path = archiver.archive_path(stamp.date(), slot)
            if not path.is_file():
                continue
            payload = archiver.load_archive(path) or {}
            for row in payload.get("articles", []):
                keys.update(archiver.published_link_keys(row))
    return keys


def inspect_original(row: dict, target: str, deadline: float) -> dict | None:
    from news_collector import publisher_first_date
    from tools.sync_media_registry import fetch_document

    if is_feed_url(target) or is_media_url(target):
        return None
    if not target or publisher_identity.is_portal(target) or time.monotonic() >= deadline:
        return row
    try:
        document, final = fetch_document(target, deadline=deadline)
        if is_feed_url(final) or is_media_url(final):
            return None
        if publisher_identity.is_portal(final):
            return row
        if not matches_publisher_headline(row, document):
            # A publisher may replace the headline after syndication. Record the
            # verified identity only, never take a date from an unrelated page.
            identity = publisher_story_id(target)
            outlet = publisher_identity.resolve_publisher(row)["name"]
            if (identity and identity == publisher_story_id(final)
                    and publisher_identity.is_portal(row["link"])
                    and outlet != publisher_identity.UNKNOWN
                    and publisher_identity.domain_name(final) == outlet):
                return {**row, "_original_url": final}
            return row
        checked = {**row, "_original_url": final}
        if publisher_identity.is_portal(row["link"]):
            aliases = [a for a in article_link_aliases(row) if a["link"] != final]
            aliases.append({"articleHash": supabase_store.article_hash(row), "link": row["link"]})
            checked.update(link=final, articleAliases=aliases, _portal_link=row["link"])
            if "article_hash" in checked:
                checked["article_hash"] = supabase_store.article_hash(checked)
        if published := publisher_first_date(document):
            checked.update(pub_date=published.isoformat(), _original_pub_date=published.isoformat(),
                           source_published_at=published.isoformat())
        return checked
    except ValueError as exc:
        if str(exc) in {"media_asset", "publisher_feed"}:
            return None
    except (OSError, requests.RequestException):
        pass
    # Timeout, denial and ambiguous redirects are not proof of an invalid article.
    return row


def verify_destinations(rows: list[dict], budget: float = 18) -> list[dict]:
    from tools.resolve_news_original import resolve_google_original

    deadline = time.monotonic() + budget
    results = list(rows)
    google, direct = [], {}
    for index, row in enumerate(rows):
        target = row.get("_original_url") or row.get("link") or ""
        host = publisher_identity.host_of(target)
        if host == "news.google.com":
            google.append((index, target))
        elif host and not publisher_identity.is_portal(target):
            direct.setdefault(host, []).append((index, target))

    def check_host(batch, resolve=False):
        for index, target in batch:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if resolve:
                target = resolve_google_original(target, timeout=min(remaining, 5))
                if not target:
                    break  # Stop on the first failed Google lookup; never retry a rate limit.
            results[index] = inspect_original(rows[index], target, deadline)

    # Prioritize known feed publishers without changing display order or budget.
    google.sort(key=lambda item: not is_kuki_portal(rows[item[0]]))
    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = [pool.submit(check_host, google, True)] if google else []
        jobs.extend(pool.submit(check_host, batch) for batch in direct.values())
        for job in jobs:
            job.result()
    return [row for row in results if row is not None]


def check_daily_edition(rows: list[dict], window: dict) -> list[dict]:
    if window["slot"] not in report_window.DAILY_SLOTS or not rows:
        return rows
    seen = previous_publications(window)
    eligible = [row for row in rows if not is_non_article_result(row)
                and not (archiver.published_link_keys(row) & seen)]
    if os.getenv("VERIFY_DAILY_ORIGINALS") == "1":
        eligible = verify_destinations(eligible)
    result = []
    for row in collapse_portal_article_aliases(eligible):
        keys = archiver.published_link_keys(row)
        if keys & seen or is_non_article_result(row):
            continue
        if row.get("_original_pub_date") or row.get("source_published_at"):
            stamp = publication_timestamp(row)
            if stamp and not window["end"] - timedelta(hours=24) <= stamp < window["end"]:
                continue
            if stamp and stamp < window["start"]:
                row = {**row, "_late_publication": stamp.astimezone(archiver.KST).strftime("%m.%d %H:%M")}
        result.append(row)
        seen.update(keys)
    print(f"Daily preflight {window['slot']}: {len(rows)} ranked, {len(result)} publishable.")
    return result
