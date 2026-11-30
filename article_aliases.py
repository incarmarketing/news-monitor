"""Conservative, network-free identity matching for portal and publisher copies."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import publisher_identity
from article_quality import is_non_article_result

MIN_PREFIX_LENGTH = 24
TRUNCATED = re.compile(r"(?:\.{3}|…)\s*$")
KST = timezone(timedelta(hours=9))


def article_link_aliases(row: dict) -> list[dict]:
    raw = row.get("raw") if isinstance(row.get("raw"), dict) else {}
    aliases = []
    for values in (row.get("articleAliases"), row.get("_article_aliases"), row.get("stored_aliases"), raw.get("articleAliases"), raw.get("_article_aliases")):
        if not isinstance(values, list):
            continue
        for value in values:
            if not isinstance(value, dict) or not (value.get("articleHash") or value.get("link")):
                continue
            alias = {"articleHash": str(value.get("articleHash") or ""), "link": str(value.get("link") or "")}
            if alias not in aliases:
                aliases.append(alias)
    return aliases


def publication_timestamp(row: dict) -> datetime | None:
    value = str(row.get("pubDate") or row.get("pub_date") or "").strip()
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            stamp = parsedate_to_datetime(value)
        except (ValueError, TypeError):
            return None
    if stamp.tzinfo is None:
        return None
    return stamp.astimezone(timezone.utc)


def publication_minute(row: dict) -> datetime | None:
    stamp = publication_timestamp(row)
    return stamp.replace(second=0, microsecond=0) if stamp else None


def _nearby_time(a: dict, b: dict) -> bool:
    return a["stamp"] is None or b["stamp"] is None or abs((a["stamp"] - b["stamp"]).total_seconds()) < 60


def _entry(row: dict, index: int) -> dict | None:
    if is_non_article_result(row):
        return None
    source = publisher_identity.resolve_publisher(row)["name"]
    link = str(row.get("link") or "")
    stamp = publication_minute(row)
    day = stamp.astimezone(KST).date().isoformat() if stamp else row.get("date") or row.get("report_date")
    if source == publisher_identity.UNKNOWN or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(day or "")) or not re.match(r"https?://", link):
        return None
    title = publisher_identity.display_headline(row)
    normalized = " ".join(unicodedata.normalize("NFKC", title).lower().split())
    if len(normalized) < 20:
        return None
    prefix = "".join(character for character in unicodedata.normalize("NFKC", TRUNCATED.sub("", title)).lower() if character.isalnum())
    return {"index": index, "source": source, "day": day, "title": title, "normalized": normalized, "prefix": prefix,
            "truncated": bool(TRUNCATED.search(title)), "minute": stamp, "stamp": publication_timestamp(row), "link": link}


def portal_duplicate_key(row: dict) -> tuple | None:
    entry = _entry(row, 0)
    if not entry or entry["truncated"] or entry["minute"] is None or not publisher_identity.is_portal(entry["link"]):
        return None
    return entry["source"], entry["minute"], entry["normalized"]


def portal_alias_targets(rows: list[dict]) -> dict[int, int]:
    groups = defaultdict(list)
    for index, row in enumerate(rows):
        entry = _entry(row, index)
        if entry:
            groups[(entry["day"], entry["source"])].append(entry)
    targets = {}
    for entries in groups.values():
        # A DB row and a newly collected copy of the same original URL are one candidate.
        originals = {entry["link"]: entry for entry in entries if not publisher_identity.is_portal(entry["link"])}
        exact, timed = defaultdict(set), defaultdict(set)
        for link, entry in originals.items():
            if not entry["truncated"]:
                exact[entry["normalized"]].add(link)
            if entry["minute"] is not None and len(entry["prefix"]) >= MIN_PREFIX_LENGTH:
                timed[(entry["minute"], entry["truncated"], entry["prefix"][:MIN_PREFIX_LENGTH])].add(link)
        matches = defaultdict(list)
        for portal in (entry for entry in entries if publisher_identity.is_portal(entry["link"])):
            candidates = set() if portal["truncated"] else {link for link in exact[portal["normalized"]]
                if _nearby_time(portal, originals[link])}
            if portal["minute"] is not None and len(portal["prefix"]) >= MIN_PREFIX_LENGTH:
                for delta in (-1, 0, 1):
                    for link in timed[(portal["minute"] + timedelta(minutes=delta), not portal["truncated"], portal["prefix"][:MIN_PREFIX_LENGTH])]:
                        original = originals[link]
                        shorter, longer = (portal, original) if portal["truncated"] else (original, portal)
                        if _nearby_time(portal, original) and longer["prefix"].startswith(shorter["prefix"]):
                            candidates.add(link)
                        if len(candidates) > 1:
                            break
                    if len(candidates) > 1:
                        break
            if len(candidates) == 1:
                matches[next(iter(candidates))].append(portal)
        for link, portals in matches.items():
            original = originals[link]
            if original["truncated"] and len({portal["normalized"] for portal in portals if not portal["truncated"]}) != 1:
                continue
            targets.update({portal["index"]: original["index"] for portal in portals})
    return targets


def collapse_portal_article_aliases(rows: list[dict]) -> list[dict]:
    targets = portal_alias_targets(rows)
    replacements = {}
    for portal_index, original_index in targets.items():
        original, portal = rows[original_index], rows[portal_index]
        row = replacements.setdefault(original_index, dict(original))
        aliases = article_link_aliases(row)
        for alias in article_link_aliases(portal):
            if alias not in aliases:
                aliases.append(alias)
        alias = {"articleHash": portal.get("article_hash") or portal.get("articleHash") or hashlib.sha256(portal["link"].encode()).hexdigest(), "link": portal["link"]}
        if alias not in aliases:
            aliases.append(alias)
        row["articleAliases"] = aliases
        if TRUNCATED.search(publisher_identity.display_headline(row)):
            row["title"] = publisher_identity.display_headline(portal)
    return [replacements.get(index, row) for index, row in enumerate(rows) if index not in targets]
