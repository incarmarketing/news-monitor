"""Conservative, network-free identity matching for portal and publisher copies."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlsplit

import publisher_identity
from article_quality import is_non_article_result

MIN_PREFIX_LENGTH = 24
LATE_PREFIX_LENGTH = 30
LATE_WINDOW = timedelta(hours=6)
EDITION_MARKER = re.compile(r"[①-⑳]|\[\s*(?:속보|종합|단독)\s*\]")
MONTHLY_TABLE = re.compile(r"^\[\d{1,2}월 [^\]]{0,40}m\s*/\s*s\]", re.I)
TITLE_QUOTES = str.maketrans("‘’“”", "''\"\"")
TRUNCATED = re.compile(r"(?:\.{3}|…)\s*$")
KST = timezone(timedelta(hours=9))
HTTPS_ARTICLE_HOSTS = {"www.fins.co.kr"}


def indexed_article_url(link: str | None) -> str:
    """Match only a publisher's numbered article, never a homepage or a section."""
    if not isinstance(link, str) or "/news/articleView.html?idxno=" not in link:
        return ""
    try:
        url = urlsplit(link)
    except ValueError:
        return ""
    if (url.scheme not in ("http", "https") or not re.fullmatch(r"[a-zA-Z0-9.-]+", url.netloc)
            or url.path != "/news/articleView.html" or not re.fullmatch(r"idxno=[0-9]+", url.query)):
        return ""
    return url._replace(scheme="https", netloc=url.netloc.lower(), fragment="").geturl()


def publisher_story_id(link: str | None) -> str:
    """Use a stable publisher ID, without rewriting a working article URL."""
    if not link:
        return ""
    try:
        url = urlsplit(link)
        if url.scheme not in ("http", "https") or not re.fullmatch(r"[a-zA-Z0-9.-]+", url.netloc):
            return ""
        host = re.sub(r"^(?:www|m)\.", "", url.hostname or "")
        fields = [(k, v) for k, v in parse_qsl(url.query, keep_blank_values=True, max_num_fields=32)
                  if not k.startswith("utm_") and k not in {"ref", "fbclid", "gclid"}]
    except ValueError:
        return ""
    if url.path in {"/news/articleView.html", "/news/articleViewAmp.html"} and len(fields) == 1:
        key, value = fields[0]
        if key == "idxno" and re.fullmatch(r"[0-9]+", value):
            return f"{host}:idxno:{value}"
    if host == "newstong.co.kr" and url.path.lower() in {"/newsview.aspx", "/mobile/newsview.aspx"}:
        ids = [v for k, v in fields if k == "seq"]
        if len(ids) == 1 and re.fullmatch(r"[0-9]+", ids[0]):
            return f"{host}:seq:{ids[0]}"
    if host == "mt.co.kr" and not fields:
        match = re.fullmatch(r"/[a-z-]+/\d{4}/\d{2}/\d{2}/(\d{17,22})/?", url.path)
        if match:
            return f"{host}:article:{match[1]}"
    if host == "hani.co.kr" and not fields:
        match = re.fullmatch(r"/arti/(?:[\w-]+/)+(\d+)\.html", url.path)
        if match:
            return f"{host}:article:{match[1]}"
    if host == "thevaluenews.co.kr":
        # Naver carries view.php?idx=N, the publisher's own page is /news/N.
        if url.path == "/news/view.php" and len(fields) == 1 and fields[0][0] == "idx":
            number = fields[0][1]
        else:
            number = url.path.removeprefix("/news/").rstrip("/") if not fields else ""
        if re.fullmatch(r"[0-9]{4,}", number):
            return f"{host}:article:{number}"
    if host == "nocutnews.co.kr" and not fields:
        match = re.fullmatch(r"/news/(\d{5,})/?", url.path)
        if match:
            return f"{host}:article:{match[1]}"
    if host == "fntimes.com" and url.path == "/html/view.php" and len(fields) == 1:
        key, value = fields[0]
        if key == "ud" and re.fullmatch(r"[a-zA-Z0-9_]{14,60}", value):
            return f"{host}:ud:{value}"
    return ""


def canonical_article_link(link: str) -> str:
    # Only upgrade a standalone URL on a publisher known to serve this exact path via HTTPS.
    key = indexed_article_url(link)
    return key if key and urlsplit(key).hostname in HTTPS_ARTICLE_HOSTS else link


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


def _add_alias(aliases: list[dict], link: str, key: str = "") -> None:
    item = {"articleHash": key or hashlib.sha256(link.encode()).hexdigest(), "link": link}
    if item not in aliases:
        aliases.append(item)


def canonicalize_collected_article(row: dict) -> dict:
    link = row.get("link") or ""
    canonical = canonical_article_link(link)
    if canonical == link:
        return row
    aliases = [alias for alias in article_link_aliases(row) if alias["link"] != canonical]
    _add_alias(aliases, link)
    updated = {**row, "link": canonical, "articleAliases": aliases}
    if "article_hash" in row:
        updated["article_hash"] = hashlib.sha256(canonical.encode()).hexdigest()
    return updated


def has_story_text(item: dict) -> bool:
    """A search copy often carries only its headline, so it cannot support a tone."""
    raw = item.get("raw") or {}
    compact = lambda value: "".join(c for c in str(value or "").casefold() if c.isalnum())
    evidence = compact(item.get("classification_evidence") or raw.get("classification_evidence"))
    if evidence and evidence not in compact(item.get("title")):
        return True
    text = compact(item.get("description") or raw.get("description") or item.get("summary"))
    return len(text) > len(compact(item.get("title"))) + 20


def _publisher_priority(item: dict) -> tuple:
    raw = item.get("raw") or {}
    reviewed = item.get("_feedback_applied") or item.get("stored_feedback") or raw.get("_feedback_applied")
    tone = item.get("_tone") or item.get("tone")
    return (bool(reviewed), tone == "negative", not publisher_identity.is_portal(item["link"]),
            has_story_text(item), item["link"].startswith("https://"))


def collapse_publisher_copies(rows: list[dict]) -> list[dict]:
    # Resolve scheme variants first: a portal story must see one unambiguous original.
    by_url, result = {}, []
    for row in rows:
        key = publisher_story_id(row.get("link")) or publisher_story_id(row.get("_original_url"))
        if not key or key not in by_url:
            if key:
                by_url[key] = len(result)
            result.append(row)
            continue
        index = by_url[key]
        current = result[index]
        first, second = sorted((current, row), key=_publisher_priority, reverse=True)
        aliases = article_link_aliases(first)
        for alias in article_link_aliases(second):
            if alias not in aliases:
                aliases.append(alias)
        if second["link"] != first["link"]:
            _add_alias(aliases, second["link"], second.get("article_hash") or second.get("articleHash"))
        result[index] = {**first, "articleAliases": [a for a in aliases if a["link"] != first["link"]]}
    return result


class _HeadlineMetadata(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.titles = []
        self.tag = ""
        self.parts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and (attrs.get("property") == "og:title" or attrs.get("name") == "twitter:title"):
            self.titles.append(attrs.get("content") or "")
        if tag in {"title", "h1"}:
            self.tag, self.parts = tag, []

    def handle_data(self, data):
        if self.tag:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == self.tag:
            self.titles.append(" ".join(self.parts))
            self.tag, self.parts = "", []


def matches_publisher_headline(row: dict, document: str) -> bool:
    def compact(value):
        return "".join(c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum())

    title = publisher_identity.display_headline(row)
    needle = compact(title)
    if len(needle) < 12:
        return False
    page = _HeadlineMetadata()
    page.feed(document[:1_000_000])
    for candidate in page.titles:
        actual = compact(publisher_identity.display_headline({**row, "title": candidate}))
        if actual == needle or (len(needle) >= MIN_PREFIX_LENGTH and needle in actual):
            return True
    return False


def verified_full_headline(row: dict, document: str, source_url: str) -> str:
    current = publisher_identity.display_headline(row)
    if not TRUNCATED.search(current) or publisher_identity.is_portal(source_url):
        return ""
    expected = publisher_identity.resolve_publisher(row)["name"]
    if publisher_identity.domain_name(source_url) != expected:
        return ""
    prefix = "".join(character for character in unicodedata.normalize("NFKC", TRUNCATED.sub("", current)).lower() if character.isalnum())
    if len(prefix) < MIN_PREFIX_LENGTH:
        return ""
    page = _HeadlineMetadata()
    page.feed(document[:2_000_000])
    counts = defaultdict(int)
    candidates = {}
    for value in page.titles:
        title = publisher_identity.display_headline({**row, "title": value})
        title = re.sub(r"^\s*\[" + re.escape(expected) + r"\]\s*", "", title)
        normalized = " ".join(unicodedata.normalize("NFKC", title).split())
        compact = "".join(character for character in normalized.lower() if character.isalnum())
        if not TRUNCATED.search(title) and compact.startswith(prefix) and len(normalized) <= 500:
            counts[normalized] += 1
            candidates[normalized] = title
    verified = [candidates[key] for key, count in counts.items() if count >= 2]
    return verified[0] if len(verified) == 1 else ""


def cached_full_headline(article: dict, cached: dict) -> str:
    """Recover only an exact extension from the same stored publisher URL."""
    current = publisher_identity.display_headline(article)
    full = publisher_identity.display_headline(cached)
    link = str(article.get("link") or "")
    if not link or link != cached.get("link") or publisher_identity.is_portal(link):
        return ""
    if not TRUNCATED.search(current) or TRUNCATED.search(full) or len(full) > 500:
        return ""
    compact = lambda text: "".join(c for c in unicodedata.normalize("NFKC", text).lower() if c.isalnum())
    prefix = compact(TRUNCATED.sub("", current))
    return full if len(prefix) >= MIN_PREFIX_LENGTH and compact(full).startswith(prefix) else ""


def publication_timestamp(row: dict) -> datetime | None:
    value = str(row.get("_original_pub_date") or row.get("source_published_at")
                or row.get("pubDate") or row.get("pub_date") or "").strip()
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


def alias_lookup_bounds(row: dict, stamp: datetime) -> tuple[datetime, datetime]:
    # Only publisher timestamps can move later. Keep the normal window for
    # series, short headlines and monthly tables, which have stricter rules.
    title = publisher_identity.display_headline(row)
    margin = timedelta(hours=3)
    start, end = stamp - margin, stamp + margin
    if not EDITION_MARKER.search(title) and not MONTHLY_TABLE.match(title) and sum(c.isalnum() for c in title) >= LATE_PREFIX_LENGTH:
        if publisher_identity.is_portal(row["link"]):
            end = stamp + LATE_WINDOW
        else:
            start = stamp - LATE_WINDOW
    return start, end


def _same_edition(a: dict, b: dict) -> bool:
    if a["stamp"] is None or b["stamp"] is None:
        return len(a["normalized"]) >= 20
    seconds = abs((a["stamp"] - b["stamp"]).total_seconds())
    if len(a["normalized"]) < 20:
        return seconds <= 5 and len(a["prefix"]) >= 8
    # Series and updates with the same headline can be separate editions.
    if EDITION_MARKER.search(a["title"] + b["title"]):
        return seconds < 1800
    # Some publishers timestamp an edit after the first portal appearance.
    # A later portal publication is weaker evidence except for a dated M/S table.
    monthly = MONTHLY_TABLE.match(a["normalized"])
    if a["stamp"] < b["stamp"] and not monthly and len(a["prefix"]) >= LATE_PREFIX_LENGTH:
        return b["stamp"] - a["stamp"] < LATE_WINDOW
    return seconds < (10800 if a["stamp"] < b["stamp"] or monthly else 1800)


def _late_extension(portal: dict, original: dict) -> bool:
    # A publisher feed may use the edit time. Require a literal near-complete
    # headline including numbers and punctuation, not just a common topic.
    if not (portal["stamp"] < original["stamp"] < portal["stamp"] + LATE_WINDOW):
        return False
    if EDITION_MARKER.search(portal["title"]) or MONTHLY_TABLE.match(portal["normalized"]):
        return False
    stem = TRUNCATED.sub("", original["normalized"]).rstrip()
    return portal["normalized"].startswith(stem) and bool(
        re.fullmatch(r"""[가-힣]{1,3}['"]?""", portal["normalized"][len(stem):]))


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
    normalized = " ".join(unicodedata.normalize("NFKC", title).lower().split()).translate(TITLE_QUOTES)
    normalized = re.sub(r"\s*·\s*", "·", normalized)
    if len(normalized) < 8:
        return None
    prefix = "".join(character for character in unicodedata.normalize("NFKC", TRUNCATED.sub("", title)).lower() if character.isalnum())
    return {"index": index, "source": source, "day": day, "title": title, "normalized": normalized, "prefix": prefix,
            "truncated": bool(TRUNCATED.search(title)), "minute": stamp, "stamp": publication_timestamp(row), "link": link}


def portal_duplicate_key(row: dict) -> tuple | None:
    entry = _entry(row, 0)
    if not entry or len(entry["normalized"]) < 20 or entry["truncated"] or entry["minute"] is None or not publisher_identity.is_portal(entry["link"]):
        return None
    return entry["source"], entry["minute"], entry["normalized"]


def replay_headline(row: dict) -> tuple[str, str] | None:
    """Across dates require the entire distinctive headline, never a prefix or topic."""
    entry = _entry(row, 0)
    if (not entry or not entry["stamp"] or entry["truncated"] or len(entry["prefix"]) < MIN_PREFIX_LENGTH
            or EDITION_MARKER.search(entry["title"]) or MONTHLY_TABLE.match(entry["title"])):
        return None
    return entry["source"], entry["normalized"]


def portal_alias_targets(rows: list[dict], *, stored_count: int = 0) -> dict[int, int]:
    # Explicit URL associations survive headline edits, publication-date corrections
    # and archived rows with no usable timestamp. Never choose between two originals.
    registered = defaultdict(dict)
    for index, row in enumerate(rows):
        link = row.get("link")
        if not link or publisher_identity.is_portal(link):
            continue
        for alias in article_link_aliases(row):
            if alias["link"] and publisher_identity.is_portal(alias["link"]):
                registered[alias["link"]][link] = index
    targets = {}
    groups = defaultdict(list)
    for index, row in enumerate(rows):
        known = registered.get(row.get("link"))
        if known:
            if len(known) == 1:
                targets[index] = next(iter(known.values()))
            continue
        entry = _entry(row, index)
        if entry:
            groups[(entry["day"], entry["source"])].append(entry)
    for entries in groups.values():
        # A DB row and a newly collected copy of the same original URL are one candidate.
        originals = {entry["link"]: entry for entry in entries if not publisher_identity.is_portal(entry["link"])}
        portals_in_feed = [entry for entry in entries if publisher_identity.is_portal(entry["link"])]
        if not portals_in_feed:
            continue
        exact, timed, quoted = defaultdict(set), defaultdict(set), defaultdict(set)
        delayed = defaultdict(set)
        for link, entry in originals.items():
            if not entry["truncated"]:
                exact[entry["normalized"]].add(link)
            if entry["stamp"] and len(entry["prefix"]) >= 16:
                quoted[entry["stamp"], entry["normalized"]].add(link)
            if entry["minute"] is not None and len(entry["prefix"]) >= MIN_PREFIX_LENGTH:
                timed[(entry["minute"], entry["truncated"], entry["prefix"][:MIN_PREFIX_LENGTH])].add(link)
                if entry["truncated"] and len(entry["prefix"]) >= LATE_PREFIX_LENGTH:
                    delayed[entry["prefix"][:LATE_PREFIX_LENGTH]].add(link)
        matches = defaultdict(list)
        for portal in portals_in_feed:
            complete = set() if portal["truncated"] else exact[portal["normalized"]]
            if len(complete) > 1:
                continue
            candidates = {link for link in complete if _same_edition(portal, originals[link])}
            # Some publisher feeds end exactly at an apostrophe in an HTML attribute.
            # Only accept a literal prefix up to that quote, with identical timestamps.
            if not portal["truncated"] and portal["stamp"]:
                for link in delayed.get(portal["prefix"][:LATE_PREFIX_LENGTH], ()):
                    if _late_extension(portal, originals[link]):
                        candidates.add(link)
                for quote in re.finditer(r"""['"]""", portal["normalized"]):
                    short = portal["normalized"][:quote.start()].rstrip()
                    candidates.update(quoted.get((portal["stamp"], short), ()))
            if portal["minute"] is not None and len(portal["prefix"]) >= MIN_PREFIX_LENGTH:
                for delta in (-1, 0, 1):
                    for link in timed[(portal["minute"] + timedelta(minutes=delta), not portal["truncated"], portal["prefix"][:MIN_PREFIX_LENGTH])]:
                        original = originals[link]
                        shorter, longer = (portal, original) if portal["truncated"] else (original, portal)
                        if abs((portal["stamp"] - original["stamp"]).total_seconds()) < 60 and longer["prefix"].startswith(shorter["prefix"]):
                            candidates.add(link)
                        if len(candidates) > 1:
                            break
                    if len(candidates) > 1:
                        break
            if len(candidates) == 1:
                matches[next(iter(candidates))].append(portal)
        for link, portals in matches.items():
            original = originals[link]
            full_titles = {portal["normalized"] for portal in portals if not portal["truncated"]}
            if len(full_titles) > 1 or (original["truncated"] and not full_titles):
                continue
            targets.update({portal["index"]: original["index"] for portal in portals})
        # Unmatched desktop/mobile feed URLs remain aliases even on a day
        # with unrelated publisher articles. Prefer an already stored ID.
        variants = defaultdict(list)
        for entry in portals_in_feed:
            if (entry["index"] not in targets and not entry["truncated"]
                    and entry["minute"] is not None and len(entry["normalized"]) >= 20):
                variants[entry["minute"], entry["normalized"]].append(entry)
        for group in variants.values():
            canonical = min(group, key=lambda item: (item["index"] >= stored_count, item["link"]))
            targets.update({item["index"]: canonical["index"] for item in group if item["link"] != canonical["link"]})
    return targets


def collapse_portal_article_aliases(rows: list[dict]) -> list[dict]:
    rows = collapse_publisher_copies(rows)
    targets = portal_alias_targets(rows)
    replacements = {}
    for portal_index, original_index in targets.items():
        original, portal = rows[original_index], rows[portal_index]
        row = replacements.setdefault(original_index, dict(original))
        aliases = article_link_aliases(row)
        for alias in article_link_aliases(portal):
            if alias not in aliases:
                aliases.append(alias)
        _add_alias(aliases, portal["link"], portal.get("article_hash") or portal.get("articleHash"))
        row["articleAliases"] = aliases
        current, full = publisher_identity.display_headline(row), publisher_identity.display_headline(portal)
        if TRUNCATED.search(current) and full.startswith(TRUNCATED.sub("", current).rstrip()) and not TRUNCATED.search(full):
            row["title"] = full
    return [replacements.get(index, row) for index, row in enumerate(rows) if index not in targets]


REPOST_KEY_LENGTH = 20
REPOST_LOOKBACK = timedelta(days=120)
REPOST_MIN_GAP = timedelta(hours=24)
_UNKNOWN_SOURCE = {"", "언론사 확인 필요", "google", "naver", "daum", "rss"}


def _repost_key(row: dict) -> str:
    title = re.sub(r"\s+[-–—|]\s+[^-–—|]{1,20}$", "", publisher_identity.display_headline(row))
    return "".join(char for char in title.casefold() if char.isalnum())


def mark_reposts(rows: list[dict], *, now: datetime | None = None, load=None) -> list[dict]:
    """Link a company story to the ones other outlets already carried under its headline a day or more ago.

    A label only: the story is still collected, counted and alerted. A cut headline ("…") may match the
    start of the full one. If the history cannot be read, the stories simply carry no label.
    """
    current = now or datetime.now(timezone.utc)
    targets = [(row, key) for row in rows if (row.get("_category") or row.get("category")) == "own"
               and len(key := _repost_key(row)) >= REPOST_KEY_LENGTH]
    if not targets:
        return rows
    try:
        if load is None:
            from supabase_store import load_own_headlines as load
        known = [(stamp, key, str(old.get("source") or "").strip(), old) for old in load(current - REPOST_LOOKBACK)
                 if (stamp := publication_timestamp(old)) and len(key := _repost_key(old)) >= REPOST_KEY_LENGTH]
    except Exception as exc:
        print(f"::warning::Repost label unavailable ({type(exc).__name__}); stories are shown without it.")
        return rows
    for row, key in targets:
        row.pop("_repost_of", None)
        source, stamp = str(row.get("source") or "").strip(), publication_timestamp(row) or current
        earlier = [item for item in known if item[0] <= stamp - REPOST_MIN_GAP and item[2] != source
                   and (item[1].startswith(key) or key.startswith(item[1]))]
        listed: dict[str, dict] = {}
        for when, _, name, old in sorted(earlier, key=lambda item: item[0]):
            link = str(old.get("link") or "")
            name = "" if name.lower() in _UNKNOWN_SOURCE else name
            if re.match(r"^https?://[^/\s]+", link):
                listed.setdefault(name or link, {"title": str(old.get("title") or ""), "link": link, "source": name,
                                                 "date": f"{when.astimezone(KST):%m.%d}"})
        if listed:
            row["_repost_of"] = list(listed.values())[:5]
    return rows
