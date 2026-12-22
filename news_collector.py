"""Collect Naver and Google news, then keep only recent and relevant articles."""

from __future__ import annotations

import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime, parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlparse

import feedparser
import requests
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn
from rich.table import Table

import config
import analyzer
import archiver
import report_window
import supabase_store
import publisher_identity
import article_body
from article_quality import is_feed_post, is_feed_url, is_non_article_result, is_media_url, is_fragment_title
from article_aliases import (canonical_article_link, canonicalize_collected_article,
                             collapse_portal_article_aliases, portal_duplicate_key, publication_timestamp,
                             matches_publisher_headline, replay_headline, verified_full_headline)

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

load_dotenv()
console = Console()
KST = timezone(timedelta(hours=9))
COLLECTOR_USER_AGENT = os.getenv(
    "NEWS_COLLECTOR_USER_AGENT",
    "NewsRSSReader/1.0",
).strip()
RSS_REQUEST_HEADERS = {
    "User-Agent": COLLECTOR_USER_AGENT,
    "Accept": "application/rss+xml, application/xml;q=0.9, text/xml;q=0.8, */*;q=0.1",
}

PRESS_ALIAS_MAP = {}

PORTAL_HOSTS = {
    "news.naver.com",
    "n.news.naver.com",
    "m.news.naver.com",
    "m.naver.com",
    "sports.naver.com",
    "game.naver.com",
    "help.naver.com",
    "m.sports.naver.com",
    "sports.news.naver.com",
    "entertain.naver.com",
    "m.entertain.naver.com",
    "blog.naver.com",
    "v.daum.net",
    "news.daum.net",
    "news.google.com",
    "news.google.co.kr",
}

STATIC_HOSTS = {
    "ssl.pstatic.net",
    "static.naver.net",
    "static.news.naver.net",
    "www.gstatic.com",
    "fonts.gstatic.com",
    "fonts.googleapis.com",
    "lh3.googleusercontent.com",
    "angular.dev",
    "w3.org",
}

EXCLUDED_PRESS_HOSTS = {
    "mhnse.com",
    "mhns.co.kr",
    "mhnsports.com",
}

EXCLUDED_PRESS_NAMES = {
    "MHN스포츠",
    "MHN포토",
    "엠에이치앤포토",
    "mhn포토",
}

DOMAIN_PRESS_MAP = publisher_identity.DOMAIN_NAMES

KEYWORD_CATEGORIES = {"own", "regulation", "competitor", "industry", "other"}
MANDATORY_OWN_COLLECTION_KEYWORDS = ["인카금융서비스", "인카금융"]
BROAD_REPUTATION_KEYWORDS = {"브랜드평판", "브랜드 평판", "평판"}
CONTEXTUAL_REPUTATION_QUERIES = [
    "보험대리점 브랜드평판",
    "GA 브랜드평판",
    "인카금융서비스 브랜드평판",
]
CONTEXTUAL_COMPETITOR_QUERIES = {
    "메가": ["메가금융서비스"],
    "글로벌금융": ["글로벌금융판매"],
}
ENABLE_TRADE_PRESS_SOURCES = os.getenv("ENABLE_TRADE_PRESS_SOURCES", "true").lower() not in {"0", "false", "no", "n"}
TRADE_PRESS_ARTICLES_PER_SOURCE = int(os.getenv("TRADE_PRESS_ARTICLES_PER_SOURCE", "30"))
OWN_SEARCH_ARTICLES_PER_KEYWORD = int(os.getenv("OWN_SEARCH_ARTICLES_PER_KEYWORD", "100"))
TRADE_PRESS_SOURCES = [
    {
        "name": "뉴스포트",
        "base_url": "https://www.newsport.co.kr/",
        "rss_urls": [
            "https://cdn.newsport.co.kr/rss/gn_rss_allArticle.xml",
        ],
        "list_urls": [
            "https://www.newsport.co.kr/",
            "https://www.newsport.co.kr/news/articleList.html?view_type=sm",
        ],
        "article_url_patterns": [
            r'https?://(?:www\.)?newsport\.co\.kr/news/articleView\.html\?idxno=\d+',
            r'["\'](/news/articleView\.html\?idxno=\d+)["\']',
        ],
        "rss_transient_content": True,
        "storage_policy": "metadata_only",
    },
    {
        "name": "보험저널",
        "base_url": "https://www.insjournal.co.kr/",
        "rss_urls": [
            "https://cdn.insjournal.co.kr/rss/gn_rss_allArticle.xml",
        ],
        "list_urls": [
            "https://www.insjournal.co.kr/",
            "https://www.insjournal.co.kr/news/articleList.html?view_type=sm",
        ],
        "article_url_patterns": [
            r'https?://(?:www\.)?insjournal\.co\.kr/news/articleView\.html\?idxno=\d+',
            r'["\'](/news/articleView\.html\?idxno=\d+)["\']',
        ],
    },
    {
        "name": "보험매일",
        "base_url": "https://www.fins.co.kr/",
        "list_urls": [
            "https://www.fins.co.kr/",
            "https://www.fins.co.kr/news/articleList.html?view_type=sm",
        ],
        "article_url_patterns": [
            r'https?://(?:www\.)?fins\.co\.kr/news/articleView\.html\?idxno=\d+',
            r'["\'](/news/articleView\.html\?idxno=\d+)["\']',
        ],
    },
    {
        "name": "한국보험신문",
        "base_url": "https://www.insnews.co.kr/",
        "rss_urls": [
            "https://cdn.insnews.co.kr/rss/gn_rss_allArticle.xml",
        ],
        "list_urls": [
            "https://www.insnews.co.kr/",
            "https://www.insnews.co.kr/news/articleList.html?sc_section_code=S1N1&view_type=sm",
        ],
        "article_url_patterns": [
            r'https?://(?:www\.)?insnews\.co\.kr/news/articleView\.html\?idxno=\d+',
            r'["\'](/news/articleView\.html\?idxno=\d+)["\']',
        ],
    },
    {
        "name": "보험신보",
        "base_url": "https://www.insweek.co.kr/",
        "rss_urls": [
            "https://cdn.insweek.co.kr/rss/gn_rss_allArticle.xml",
        ],
        "list_urls": [
            "https://www.insweek.co.kr/",
            "https://www.insweek.co.kr/news/articleList.html?sc_section_code=S1N1&view_type=sm",
        ],
        "article_url_patterns": [
            r'https?://(?:www\.)?insweek\.co\.kr/news/articleView\.html\?idxno=\d+',
            r'["\'](/news/articleView\.html\?idxno=\d+)["\']',
        ],
    },
]
OWN_PRESS_SEARCH_SOURCES = [
    {
        "name": "뉴스포트",
        "base_url": "https://www.newsport.co.kr/",
        "search_url_templates": [
            "https://www.newsport.co.kr/news/articleList.html?sc_area=A&view_type=sm&sc_word={query}",
        ],
        "article_url_patterns": [
            r'https?://(?:www\.)?newsport\.co\.kr/news/articleView\.html\?idxno=\d+',
            r'["\'](/news/articleView\.html\?idxno=\d+)["\']',
        ],
        "storage_policy": "metadata_only",
    },
    {
        "name": "보험저널",
        "base_url": "https://www.insjournal.co.kr/",
        "search_url_templates": [
            "https://www.insjournal.co.kr/news/articleList.html?sc_area=A&view_type=sm&sc_word={query}",
        ],
        "article_url_patterns": [
            r'https?://(?:www\.)?insjournal\.co\.kr/news/articleView\.html\?idxno=\d+',
            r'["\'](/news/articleView\.html\?idxno=\d+)["\']',
        ],
    },
    {
        "name": "보험매일",
        "base_url": "https://www.fins.co.kr/",
        "search_url_templates": [
            "https://www.fins.co.kr/news/articleList.html?sc_area=A&view_type=sm&sc_word={query}",
        ],
        "article_url_patterns": [
            r'https?://(?:www\.)?fins\.co\.kr/news/articleView\.html\?idxno=\d+',
            r'["\'](/news/articleView\.html\?idxno=\d+)["\']',
        ],
    },
    {
        "name": "한국보험신문",
        "base_url": "https://www.insnews.co.kr/",
        "search_url_templates": [
            "https://www.insnews.co.kr/news/articleList.html?sc_area=A&view_type=sm&sc_word={query}",
        ],
        "article_url_patterns": [
            r'https?://(?:www\.)?insnews\.co\.kr/news/articleView\.html\?idxno=\d+',
            r'["\'](/news/articleView\.html\?idxno=\d+)["\']',
        ],
    },
    {
        "name": "보험신보",
        "base_url": "https://www.insweek.co.kr/",
        "search_url_templates": [
            "https://www.insweek.co.kr/news/articleList.html?sc_area=A&view_type=sm&sc_word={query}",
        ],
        "article_url_patterns": [
            r'https?://(?:www\.)?insweek\.co\.kr/news/articleView\.html\?idxno=\d+',
            r'["\'](/news/articleView\.html\?idxno=\d+)["\']',
        ],
    },
    {
        "name": "대한금융신문",
        "base_url": "https://www.kbanker.co.kr/",
        "search_url_templates": [
            "https://www.kbanker.co.kr/news/articleList.html?sc_area=A&view_type=sm&sc_word={query}",
        ],
        "article_url_patterns": [
            r'https?://(?:www\.)?kbanker\.co\.kr/news/articleView\.html\?idxno=\d+',
            r'["\'](/news/articleView\.html\?idxno=\d+)["\']',
        ],
    },
]

COLLECTION_CONTEXT_WORDS = [
    "인카금융", "인카금융서비스",
    "보험", "보험사", "생명보험", "손해보험", "보험대리점", "법인보험대리점",
    "보험설계사", "설계사", "전속설계사", "전속 설계사", "GA설계사",
    "GA 설계사", "보험모집인", "보험 모집인", "모집인", "보험GA",
    "보험 GA", "GA 보험", "GA업계", "대형 GA", "GA채널", "금융서비스",
    "금감원", "금융감독원", "금융위", "금융위원회", "보험업법",
    "수수료", "1200%", "정착지원금", "불완전판매", "내부통제",
    "손보", "생보",
]

NAVER_OFFICE_ID_MAP = {
    "001": "연합뉴스",
    "005": "국민일보",
    "009": "매일경제",
    "015": "한국경제",
    "016": "헤럴드경제",
    "018": "이데일리",
    "057": "MBN",
    "079": "노컷뉴스",
    "396": "스포츠월드",
    "425": "마이데일리",
    "436": "풋볼리스트",
    "469": "한국일보",
}

NAVER_CLIENT_ID = os.getenv("NAVER_CLIENT_ID")
NAVER_CLIENT_SECRET = os.getenv("NAVER_CLIENT_SECRET")


def _fetch_keyword(row: dict) -> tuple[list[dict], list[dict]]:
    args = (row["query"], row["keyword"], row["category"], row.get("strict_query", False),
            row.get("display_count") or config.ARTICLES_PER_KEYWORD)
    return fetch_naver_news(*args), fetch_google_news(*args)


def prepare_press_cache(window: dict) -> dict:
    """Keep only successful prior-window articles in memory for this one scheduled run."""
    cache = {}
    stop = window["end"] - timedelta(seconds=15)

    def warm(source, url):
        if datetime.now(KST) >= stop:
            raise TimeoutError("Publisher prefetch reached cutoff")
        article = fetch_trade_press_article(source, url)
        if article:
            published = parse_pub_date(article.get("pub_date", ""))
            if published and published < window["start"]:
                cache[(source["name"], url)] = article.copy()
        return article

    for fetch in (fetch_own_press_search_news, fetch_trade_press_news):
        try:
            fetch(reader=warm)
        except Exception as error:
            print(f"Publisher prefetch stopped ({type(error).__name__}); final collection remains enabled.")
        if datetime.now(KST) >= stop:
            break
    return cache


def _read_press(cache: dict) -> tuple[list[dict], list[dict]]:
    current = dict(cache)

    def read(source, url):
        key = (source["name"], url)
        if key not in current:
            article = fetch_trade_press_article(source, url)
            if not article:
                return None
            current[key] = article
        return current[key].copy()

    # One sequential stream per publisher. Merge by configured order, never arrival order.
    trade = {source["name"]: source for source in TRADE_PRESS_SOURCES}
    search = {source["name"]: source for source in OWN_PRESS_SEARCH_SOURCES}

    def publisher(name):
        articles = fetch_trade_press_news(reader=read, sources=[trade[name]]) if name in trade else []
        own = fetch_own_press_search_news(reader=read, sources=[search[name]]) if name in search else []
        return articles, own

    names = list(dict.fromkeys([*trade, *search]))
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = dict(zip(names, pool.map(publisher, names)))
    return ([article for name in trade for article in results[name][0]],
            [article for name in search for article in results[name][1]])


def collect_news(*, press_cache: dict | None = None) -> list[dict]:
    window = report_window.current_window()
    configure_context_rules_from_supabase()
    console.print(Panel.fit(
        f"[bold cyan]뉴스 수집 시작[/]  [dim]{datetime.now(KST).strftime('%Y-%m-%d %H:%M')} · {window['label']}[/]",
        border_style="cyan",
    ))

    all_articles: list[dict] = []
    stats = []
    GOOGLE_FAILURES.clear()

    scheduled = press_cache is not None
    reconcile = (os.getenv("REPORT_SLOT") in report_window.DAILY_SLOTS
                 and os.getenv("REPORT_BACKFILL_ONLY", "").lower() not in {"1", "true", "yes", "y"})
    with ThreadPoolExecutor(max_workers=4 if scheduled else 1) as pool, Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        console=console,
    ) as progress:
        press = pool.submit(_read_press, press_cache) if scheduled else None
        observations = pool.submit(_daily_observations, window) if reconcile else None
        keyword_rows = load_collection_keywords()
        task = progress.add_task("[cyan]키워드 수집", total=len(keyword_rows))
        # Collect concurrently but preserve configured priority for deduplication.
        results = pool.map(_fetch_keyword, keyword_rows) if scheduled else map(_fetch_keyword, keyword_rows)
        for row, (naver, google) in zip(keyword_rows, results):
            label = row["keyword"]
            progress.update(task, description=f"[cyan]'{label}' 수집 중")
            apply_keyword_rule_metadata(naver, row)
            apply_keyword_rule_metadata(google, row)
            all_articles.extend(naver + google)
            stats.append((f"{label} · {category_label(row['category'])}", len(naver), len(google)))
            progress.advance(task)
        if press:
            trade_articles, own_press_articles = press.result()
        else:
            trade_articles, own_press_articles = fetch_trade_press_news(), fetch_own_press_search_news()
    if GOOGLE_FAILURES:
        codes = ", ".join(sorted({str(code) for _, code in GOOGLE_FAILURES}))
        print(f"::warning::Google RSS 수집 실패 {len(GOOGLE_FAILURES)}/{len(keyword_rows)}개 검색어 (HTTP {codes}). 이번 보고서에서 구글 기사 일부가 빠졌을 수 있습니다.")
    if trade_articles:
        all_articles.extend(trade_articles)
        stats.append(("보험전문지 원문", len(trade_articles), 0))
    if own_press_articles:
        all_articles.extend(own_press_articles)
        stats.append(("당사 원문 검색 보강", len(own_press_articles), 0))

    observed = observations.result() if observations else []
    before = len(all_articles)
    articles = deduplicate(all_articles)
    after_dedup = len(articles)
    articles = apply_relevance_filter(articles)
    after_relevance = len(articles)
    articles = apply_exclude_filter(articles)
    after_exclude = len(articles)
    if reconcile:
        articles = reconcile_daily_articles(articles, window, observed)
    else:
        articles = apply_collection_window_filter(articles, window)
        articles = resolve_collected_articles(articles, not_before=window["start"])
    enrich_sensitive_article_bodies(articles)
    articles = [row for row in articles if not is_feed_post(row)]
    after_window = len(articles)

    print_collection_stats(stats, before, after_dedup, after_relevance, after_exclude, after_window, window["label"])
    return articles


def load_collection_keywords() -> list[dict]:
    try:
        rows = supabase_store.load_monitor_keyword_rows()
        if rows:
            return normalize_collection_keywords(rows)
    except Exception as exc:
        console.print(f"[yellow]Supabase keyword config skipped:[/] {exc}")
    return normalize_collection_keywords(config.KEYWORDS)


def normalize_collection_keywords(keywords: list[str | dict]) -> list[dict]:
    normalized: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    for item in keywords:
        if isinstance(item, dict):
            if item.get("is_search_keyword") is False:
                continue
            keyword = str(item.get("keyword") or "").strip()
            category = normalize_keyword_category(item.get("category"))
            match_mode = normalize_keyword_match_mode(item.get("match_mode"))
            context_terms = normalize_term_list(item.get("context_terms") or item.get("required_terms"))
            exclude_terms = normalize_term_list(item.get("exclude_terms"))
            priority = item.get("priority") or 100
        else:
            keyword = str(item).strip()
            category = infer_keyword_category(keyword)
            match_mode = "keyword"
            context_terms = []
            exclude_terms = []
            priority = 100
        if not keyword:
            continue
        expanded = expand_keyword_queries(keyword, category)
        for query in expanded:
            query = str(query).strip()
            if not query:
                continue
            key = (keyword.lower(), query.lower(), category)
            if key in seen:
                continue
            normalized.append(
                {
                    "keyword": keyword,
                    "query": query,
                    "category": category,
                    "strict_query": query != keyword and category != "other",
                    "display_count": collection_display_count(keyword, category),
                    "match_mode": match_mode,
                    "context_terms": context_terms,
                    "exclude_terms": exclude_terms,
                    "priority": priority,
                }
            )
            seen.add(key)
    for keyword in MANDATORY_OWN_COLLECTION_KEYWORDS:
        category = "own"
        key = (keyword.lower(), keyword.lower(), category)
        if key in seen:
            continue
        normalized.append(
            {
                "keyword": keyword,
                "query": keyword,
                "category": category,
                "strict_query": False,
                "display_count": OWN_SEARCH_ARTICLES_PER_KEYWORD,
                "match_mode": "keyword",
                "context_terms": [],
                "exclude_terms": [],
                "priority": 1,
            }
        )
        seen.add(key)
    return normalized


def collection_display_count(keyword: str, category: str) -> int:
    if category == "own" or any(name in str(keyword or "") for name in analyzer.OWN_NAMES):
        return OWN_SEARCH_ARTICLES_PER_KEYWORD
    return config.ARTICLES_PER_KEYWORD


def apply_keyword_rule_metadata(articles: list[dict], row: dict) -> None:
    for article in articles:
        article["keyword_match_mode"] = row.get("match_mode") or "keyword"
        article["keyword_context_terms"] = row.get("context_terms") or []
        article["keyword_exclude_terms"] = row.get("exclude_terms") or []
        article["keyword_priority"] = row.get("priority") or 100


def normalize_term_list(value: object) -> list[str]:
    if isinstance(value, list):
        terms = value
    elif isinstance(value, str):
        terms = re.split(r"[,|\n]", value)
    else:
        terms = []
    return [str(term).strip() for term in terms if str(term).strip()]


def normalize_keyword_match_mode(value: object) -> str:
    mode = str(value or "keyword").strip()
    return mode if mode in {"keyword", "context", "strict", "exact"} else "keyword"


def normalize_keyword_category(value: object) -> str:
    category = str(value or "other").strip()
    return category if category in KEYWORD_CATEGORIES else "other"


def infer_keyword_category(keyword: str) -> str:
    text = keyword.strip()
    if any(name in text for name in analyzer.OWN_NAMES):
        return "own"
    if is_broad_reputation_keyword(text) or any(word in text for word in ("GA", "보험", "설계사", "대리점")):
        return "industry"
    if any(word in text for word in ("금감원", "금융위", "감독", "규제", "법안")):
        return "regulation"
    return "other"


def expand_keyword_queries(keyword: str, category: str) -> list[str]:
    normalized = compact_keyword(keyword)
    if category in {"industry", "competitor"} and normalized in CONTEXTUAL_COMPETITOR_QUERIES:
        return CONTEXTUAL_COMPETITOR_QUERIES[normalized]
    if category != "other" and is_broad_reputation_keyword(keyword):
        return CONTEXTUAL_REPUTATION_QUERIES
    return [keyword]


def category_label(category: str) -> str:
    return {
        "own": "당사",
        "industry": "GA",
        "competitor": "보험사",
        "regulation": "정책",
        "other": "기타",
    }.get(category, "기타")


def fetch_naver_news(
    query: str,
    keyword: str | None = None,
    keyword_category: str = "other",
    strict_query: bool = False,
    display_count: int | None = None,
    *,
    raise_on_error: bool = False,
) -> list[dict]:
    if not NAVER_CLIENT_ID or not NAVER_CLIENT_SECRET:
        if raise_on_error:
            raise RuntimeError("Naver credentials unavailable")
        return []

    keyword = keyword or query
    url = "https://openapi.naver.com/v1/search/news.json"
    headers = {
        "X-Naver-Client-Id": NAVER_CLIENT_ID,
        "X-Naver-Client-Secret": NAVER_CLIENT_SECRET,
    }
    display_count = max(1, min(int(display_count or config.ARTICLES_PER_KEYWORD), 100))
    params = {"query": query, "display": display_count, "sort": "date"}

    try:
        response = requests.get(url, headers=headers, params=params, timeout=10)
        response.raise_for_status()
        items = response.json().get("items")
        if not isinstance(items, list):
            raise ValueError("Invalid Naver search response")
        return [
            {
                "title": clean_html(item.get("title", "")),
                "link": item.get("originallink") or item.get("link", ""),
                "description": clean_html(item.get("description", "")),
                "pub_date": item.get("pubDate", ""),
                "source_raw": publisher_identity.host_of(item.get("originallink") or item.get("link", "")),
                "source": infer_press_name(
                    clean_html(item.get("title", "")),
                    item.get("originallink") or item.get("link", ""),
                    "naver",
                ),
                "keyword": keyword,
                "keyword_query": query,
                "keyword_category": normalize_keyword_category(keyword_category),
                "keyword_strict_query": strict_query,
                "portal": "naver",
            }
            for item in items
        ]
    except Exception as exc:
        if raise_on_error:
            raise
        console.print(f"[red]Naver '{query}' 오류:[/] {exc}")
        return []


GOOGLE_RETRY_WAIT_SECONDS = float(os.getenv("GOOGLE_RETRY_WAIT_SECONDS", "20"))
GOOGLE_FAILURES: list[tuple[str, int]] = []


def _http_status(feed) -> int:
    try:
        return int(getattr(feed, "status", 200) or 200)
    except (TypeError, ValueError):
        return 200


def fetch_google_news(
    query: str,
    keyword: str | None = None,
    keyword_category: str = "other",
    strict_query: bool = False,
    display_count: int | None = None,
    *,
    raise_on_error: bool = False,
) -> list[dict]:
    keyword = keyword or query
    encoded = requests.utils.quote(query)
    url = f"https://news.google.com/rss/search?q={encoded}&hl=ko&gl=KR&ceid=KR:ko"

    try:
        if raise_on_error:
            # feedparser's URL reader has no per-request timeout.
            for attempt in range(2):
                response = requests.get(url, headers=RSS_REQUEST_HEADERS, timeout=10)
                if response.status_code == 429 and not attempt:
                    # Google refuses bursts from shared runner addresses; a short pause usually clears it.
                    time.sleep(GOOGLE_RETRY_WAIT_SECONDS)
                    continue
                break
            response.raise_for_status()
            feed = feedparser.parse(response.content)
            if not feed.entries and (feed.get("bozo") or not feed.get("version")):
                raise ValueError("Invalid Google News RSS response")
        else:
            feed = feedparser.parse(url, request_headers=RSS_REQUEST_HEADERS)
            if _http_status(feed) == 429:
                time.sleep(GOOGLE_RETRY_WAIT_SECONDS)
                feed = feedparser.parse(url, request_headers=RSS_REQUEST_HEADERS)
            status = _http_status(feed)
            if status >= 400:
                # feedparser reports HTTP errors as an empty feed; record them instead of losing them quietly.
                GOOGLE_FAILURES.append((query, status))
                console.print(f"[red]Google '{query}' 오류:[/] HTTP {status}")
                return []
        return [
            {
                "title": entry.get("title", ""),
                "link": entry.get("link", ""),
                "description": clean_html(entry.get("summary", "")),
                "pub_date": entry.get("published", ""),
                "source": publisher_identity.resolve_publisher({
                    "title": entry.get("title", ""),
                    "link": entry.get("link", ""),
                    "rss_source_name": (entry.get("source") or {}).get("title", ""),
                    "source_url": (entry.get("source") or {}).get("href", ""),
                })["name"],
                "rss_source_name": (entry.get("source") or {}).get("title", ""),
                "source_raw": (entry.get("source") or {}).get("title", "") or "google",
                "source_url": (entry.get("source") or {}).get("href", ""),
                "keyword": keyword,
                "keyword_query": query,
                "keyword_category": normalize_keyword_category(keyword_category),
                "keyword_strict_query": strict_query,
                "portal": "google",
            }
            for entry in feed.entries[: max(1, int(display_count or config.ARTICLES_PER_KEYWORD))]
        ]
    except Exception as exc:
        if raise_on_error:
            raise
        console.print(f"[red]Google '{query}' 오류:[/] {exc}")
        return []


def fetch_trade_press_news(limit_per_source: int | None = None, *, reader=None, sources=None) -> list[dict]:
    """Collect original articles from insurance trade media that may not surface in portals."""
    if not ENABLE_TRADE_PRESS_SOURCES:
        return []
    limit = limit_per_source or TRADE_PRESS_ARTICLES_PER_SOURCE
    articles: list[dict] = []
    seen_links: set[str] = set()
    for source in (TRADE_PRESS_SOURCES if sources is None else sources):
        source_count = 0
        if source.get("rss_transient_content"):
            for article in fetch_trade_press_rss_articles(source, limit):
                normalized = normalize_url_for_tracking(article.get("link", ""))
                if not normalized or normalized in seen_links:
                    continue
                seen_links.add(normalized)
                articles.append(article)
                source_count += 1
                if source_count >= limit:
                    break

        if source_count >= limit:
            continue
        urls = collect_trade_press_article_urls(
            source,
            limit - source_count,
            include_rss=not bool(source.get("rss_transient_content")),
        )
        for url in urls[: max(0, limit - source_count)]:
            normalized = normalize_url_for_tracking(url)
            if not normalized or normalized in seen_links:
                continue
            seen_links.add(normalized)
            article = (reader or fetch_trade_press_article)(source, url)
            if article:
                articles.append(article)
                source_count += 1
                if source_count >= limit:
                    break
    return articles


def fetch_trade_press_rss_articles(source: dict, limit: int) -> list[dict]:
    """Read an official RSS body for analysis without treating it as stored content."""
    articles: list[dict] = []
    seen_links: set[str] = set()
    for rss_url in source.get("rss_urls", []):
        try:
            feed = feedparser.parse(rss_url, request_headers=RSS_REQUEST_HEADERS)
        except Exception:
            continue
        for entry in getattr(feed, "entries", [])[:limit]:
            link = str(entry.get("link") or "").strip()
            normalized = normalize_url_for_tracking(link)
            if not link or normalized in seen_links:
                continue
            title = clean_html(entry.get("title", ""))
            if not title:
                continue
            description = clean_html(entry.get("summary") or entry.get("description") or "")
            body = extract_rss_entry_content(entry)
            published_raw = str(entry.get("published") or entry.get("updated") or "").strip()
            published = parse_pub_date(published_raw)
            text = f"{title} {description} {body}"
            articles.append(
                {
                    "title": title,
                    "link": link,
                    "description": description[:600],
                    "body": body[:5000],
                    "content": body[:5000],
                    "_body_scope": article_body.body_scope(body[:5000], "official_rss", link),
                    "author": clean_html(entry.get("author") or entry.get("dc_creator") or ""),
                    "pub_date": format_pub_date(published) if published else published_raw,
                    "source": source.get("name", "보험전문지"),
                    "keyword": "보험",
                    "keyword_query": "보험",
                    "keyword_category": infer_trade_press_category(text),
                    "keyword_strict_query": False,
                    "portal": "trade_press_rss",
                    "collection_method": "official_rss",
                    "storage_policy": source.get("storage_policy", "standard"),
                }
            )
            seen_links.add(normalized)
            if len(articles) >= limit:
                return articles
    return articles


def extract_rss_entry_content(entry: dict) -> str:
    values = entry.get("content") or []
    if isinstance(values, list):
        for item in values:
            if isinstance(item, dict) and item.get("value"):
                return article_body.sanitize_rss_body(item.get("value", ""))
            value = getattr(item, "value", "")
            if value:
                return article_body.sanitize_rss_body(value)
    return ""


def fetch_own_press_search_news(limit_per_source: int | None = None, *, reader=None, sources=None,
                                unavailable: list[str] | None = None) -> list[dict]:
    """Collect own-company articles from publisher search pages.

    Portal APIs can miss publisher articles when many broad insurance results
    are returned first. This source-level fallback is intentionally limited to
    exact own-company terms and known publisher search pages.
    """
    if not ENABLE_TRADE_PRESS_SOURCES:
        return []
    limit = limit_per_source or OWN_SEARCH_ARTICLES_PER_KEYWORD
    articles: list[dict] = []
    seen_links: set[str] = set()
    for source in (OWN_PRESS_SEARCH_SOURCES if sources is None else sources):
        source_count = 0
        reachable = []
        for query in MANDATORY_OWN_COLLECTION_KEYWORDS:
            for url in collect_source_search_article_urls(source, query, limit, reachable=reachable):
                normalized = normalize_url_for_tracking(url)
                if normalized in seen_links:
                    continue
                seen_links.add(normalized)
                article = (reader or fetch_trade_press_article)(source, url)
                if article and analyzer.is_own_article(article):
                    article["keyword"] = query
                    article["keyword_query"] = query
                    article["keyword_category"] = "own"
                    article["portal"] = "source_search"
                    articles.append(article)
                    source_count += 1
                if source_count >= limit:
                    break
            if source_count >= limit:
                break
        if unavailable is not None and not reachable:
            unavailable.append(source["name"])
    return articles


def collect_source_search_article_urls(source: dict, query: str, limit: int, *, reachable=None) -> list[str]:
    seen: set[str] = set()
    urls: list[str] = []
    for template in source.get("search_url_templates", []):
        search_url = template.format(query=quote(query))
        html, final_url = fetch_article_html(search_url, timeout=8)
        if not html:
            continue
        if reachable is not None:
            reachable.append(True)
        base_url = final_url or search_url or source.get("base_url", "")
        for pattern in source.get("article_url_patterns", []):
            for match in re.finditer(pattern, html, re.I):
                raw = match.group(1) if match.groups() else match.group(0)
                url = urljoin(base_url, raw)
                normalized = normalize_url_for_tracking(url)
                if normalized in seen:
                    continue
                seen.add(normalized)
                urls.append(url)
                if len(urls) >= limit:
                    return urls
    return urls


def collect_trade_press_article_urls(source: dict, limit: int, *, include_rss: bool = True) -> list[str]:
    seen: set[str] = set()
    urls: list[str] = []
    if include_rss:
        for url in collect_trade_press_rss_article_urls(source, limit):
            normalized = normalize_url_for_tracking(url)
            if normalized in seen:
                continue
            seen.add(normalized)
            urls.append(url)
            if len(urls) >= limit:
                return urls
    for list_url in source.get("list_urls", []):
        html, final_url = fetch_article_html(list_url, timeout=8)
        if not html:
            continue
        base_url = final_url or list_url or source.get("base_url", "")
        for pattern in source.get("article_url_patterns", []):
            for match in re.finditer(pattern, html, re.I):
                raw = match.group(1) if match.groups() else match.group(0)
                url = urljoin(base_url, raw)
                normalized = normalize_url_for_tracking(url)
                if normalized in seen:
                    continue
                seen.add(normalized)
                urls.append(url)
                if len(urls) >= limit:
                    return urls
    return urls


def collect_trade_press_rss_article_urls(source: dict, limit: int) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for rss_url in source.get("rss_urls", []):
        try:
            feed = feedparser.parse(rss_url, request_headers=RSS_REQUEST_HEADERS)
        except Exception:
            continue
        for entry in getattr(feed, "entries", [])[:limit]:
            link = entry.get("link", "")
            if not link:
                continue
            normalized = normalize_url_for_tracking(link)
            if normalized in seen:
                continue
            seen.add(normalized)
            urls.append(link)
            if len(urls) >= limit:
                return urls
    return urls


def normalize_url_for_tracking(url: str) -> str:
    parsed = urlparse(url or "")
    if not parsed.netloc:
        return url
    query_parts = []
    for part in parsed.query.split("&"):
        if not part:
            continue
        key = part.split("=", 1)[0].lower()
        if key.startswith("utm_") or key in {"fbclid", "gclid", "from", "output"}:
            continue
        query_parts.append(part)
    query = "&".join(query_parts)
    host = parsed.netloc.lower()
    path = parsed.path.rstrip("/")
    return canonical_article_link(f"{parsed.scheme.lower()}://{host}{path}" + (f"?{query}" if query else ""))


def fetch_trade_press_article(source: dict, url: str) -> dict | None:
    html, final_url = fetch_article_html(url, timeout=8)
    if not html:
        return None
    link = final_url or url
    title = extract_article_title_from_html(html)
    description = extract_article_description_from_html(html)
    extraction = article_body.extract_article_body(html)
    body = extraction["body"]
    published = publisher_first_date(html) or parse_korean_datetime_from_html(html)
    if not title:
        return None
    text = f"{title} {description} {body}"
    category = infer_trade_press_category(text)
    return {
        "title": title,
        "link": link,
        "description": description,
        "body": body[:5000],
        "content": body[:5000],
        "_body_scope": article_body.body_scope(body[:5000], extraction["method"], final_url or url),
        "pub_date": format_pub_date(published) if published else "",
        "source": source.get("name", "보험전문지"),
        "keyword": "보험",
        "keyword_query": "보험",
        "keyword_category": category,
        "keyword_strict_query": False,
        "portal": "trade_press",
        "collection_method": "publisher_page",
        "storage_policy": source.get("storage_policy", "standard"),
    }


def extract_article_title_from_html(html: str) -> str:
    metadata = _ArticleMetadata()
    metadata.feed((html or "")[:2_000_000])
    candidates = [metadata.values.get(key, "") for key in ("og:title", "twitter:title")]
    for tag in ("h1", "title"):
        match = re.search(rf"<{tag}\b[^>]*>(.*?)</{tag}>", html, re.I | re.S)
        candidates.append(match.group(1) if match else "")
    fallback = ""
    for value in candidates:
        title = clean_html(value)
        title = re.sub(r"\s*[-|]\s*(보험저널|보험매일|한국보험신문|보험신보|뉴스포트)\s*$", "", title).strip()
        if is_fragment_title(title):
            continue
        if not fallback:
            if len(title) > 5 and not title.endswith((",", "，", "...", "…")):
                return title
            fallback = title
            continue
        # Some feeds stop at the first quoted phrase. Do not take an unrelated page heading.
        prefix = fallback.rstrip(".…").rstrip()
        if (prefix and len(title) > len(fallback) + 3 and title.startswith(prefix)
                and (prefix.endswith((",", "，")) or title[len(prefix)] in " ,，…'‘“\"(·:")):
            return title
    return fallback


def extract_article_description_from_html(html: str) -> str:
    description = extract_meta_content(html, ["og:description", "twitter:description", "description"])
    if not description:
        match = re.search(r"<p[^>]*>(.*?)</p>", html, re.I | re.S)
        description = match.group(1) if match else ""
    description = clean_html(description)
    description = re.sub(r"\s+", " ", description).strip()
    return description[:600]


class _ArticleMetadata(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.values = {}

    def handle_starttag(self, tag, attrs):
        if tag != "meta":
            return
        attrs = dict(attrs)
        name = str(attrs.get("property") or attrs.get("name") or "").strip().lower()
        content = clean_html(attrs.get("content") or "")
        if name and content:
            self.values.setdefault(name, content)


def extract_meta_content(html: str, names: list[str]) -> str:
    metadata = _ArticleMetadata()
    metadata.feed((html or "")[:2_000_000])
    return next((metadata.values[name.lower()] for name in names if metadata.values.get(name.lower())), "")


def parse_korean_datetime_from_html(html: str) -> datetime | None:
    text = clean_html(html)
    patterns = [
        r"(?:입력|승인|수정)\s*(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?",
        r"(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        year, month, day, hour, minute, second = match.groups(default="0")
        try:
            return datetime(
                int(year), int(month), int(day),
                int(hour), int(minute), int(second or 0),
                tzinfo=KST,
            ).astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def infer_trade_press_category(text: str) -> str:
    if any(name in text for name in analyzer.OWN_NAMES):
        return "own"
    if any(word in text for word in analyzer.REGULATION_WORDS):
        return "regulation"
    if analyzer.contains_competitor_word(text):
        return "competitor"
    return "industry"


def format_pub_date(value: datetime) -> str:
    return format_datetime(value.astimezone(timezone.utc), usegmt=True)


def fetch_article_html(link: str, timeout: int = 6) -> tuple[str, str]:
    if not link:
        return "", ""
    try:
        response = requests.get(
            link,
            timeout=timeout,
            headers=RSS_REQUEST_HEADERS,
            allow_redirects=True,
        )
        response.raise_for_status()
        if response.headers.get("Content-Type", "").lower().startswith(("image/", "video/", "application/pdf")):
            return "", ""
        return response.text or "", response.url
    except Exception:
        return "", ""


_ADVERSE_PRACTICE_PREVIEW = re.compile(
    r"국감|국정감사|질타|환수|채권\s*추심|불공정\s*계약|형사\s*사건|기소|구속|고발|명의\s*도용|정착\s*지원금")
_OWN_BODY_PRIORITY = re.compile(
    r"제재|과징금|과태료|내부\s*통제|허위\s*계약|횡령|배임|편취|유출|공모\s*자금|투자금|전환\s*사채|손상\s*차손")


def _body_review_priority(article: dict) -> int:
    if article.get("_body_revalidation_required"):
        return 0
    preview = f"{article.get('title') or ''} {article.get('description') or ''}"
    # A joined GA prefix is a reason to read the source, not evidence for an alert.
    company_hint = (analyzer.deterministic_risk.OWN_PATTERN.search(preview)
                    or re.search(r"(?<![A-Za-z])GA인카(?:금융(?:서비스)?)?(?![가-힣A-Za-z])", preview, re.I))
    if company_hint and (_ADVERSE_PRACTICE_PREVIEW.search(preview) or _OWN_BODY_PRIORITY.search(preview)):
        return 1
    return 2 if should_enrich_article_body(article) else 3


def enrich_sensitive_article_bodies(articles: list[dict]) -> None:
    """Fetch original article body only for decision-sensitive candidates.

    Portal snippets often omit late paragraphs where company names and
    supervisory actions appear. Pulling the body for every item would make the
    collector slow, so this only enriches GA/insurance-fraud/regulatory-risk
    candidates that can materially change own-risk classification.
    """
    limit = int(os.getenv("ARTICLE_BODY_ENRICH_LIMIT", "30"))
    if limit <= 0:
        return
    enriched = 0
    # Company mentions without a risk word are read too, but after every risk candidate and only
    # within a time budget, so a slow publisher cannot hold back an alert.
    own_budget = float(os.getenv("ARTICLE_BODY_OWN_BUDGET_SECONDS", "45"))
    own_started = None
    # Change only the limited fetch queue, never the feed/report order.
    queue = sorted(articles, key=_body_review_priority)
    for article in queue:
        if enriched >= limit:
            return
        revalidation = bool(article.get("_body_revalidation_required"))
        if (article.get("content") or article.get("body")) and (not revalidation or article_body.verified_body(article)):
            continue
        if not revalidation and not should_enrich_article_body(article):
            if not mentions_own_company(article) or is_feed_url(article.get("link", "")):
                continue
            own_started = own_started or time.monotonic()
            if time.monotonic() - own_started > own_budget:
                article["_body_status"] = "skipped_time_budget"
                continue
        # Replaced by "read" below once a verified body is stored.
        article["_body_status"] = "unavailable"
        if revalidation:
            article.pop("body", None)
            article.pop("content", None)

        enriched += 1
        html, final_url = fetch_article_html(article.get("link", ""), timeout=6)
        if is_feed_url(final_url):
            article["_original_url"] = final_url
            continue
        if not html:
            continue

        source_html = html
        source_url = final_url or article.get("link", "")
        publisher_identity.enrich_from_html(article, html, source_url)
        original_url = extract_original_article_url(html, final_url)
        if original_url and original_url != article.get("link"):
            if is_feed_url(original_url):
                article["_original_url"] = original_url
                continue
            original_html, original_final_url = fetch_article_html(original_url, timeout=6)
            if is_feed_url(original_final_url):
                article["_original_url"] = original_final_url
                continue
            if original_html:
                source_html = original_html
                article["_original_url"] = original_final_url or original_url
                source_url = article["_original_url"]

        publisher_identity.enrich_from_html(article, source_html, source_url)
        if not publisher_identity.is_portal(source_url) and matches_publisher_headline(article, source_html):
            if published := publisher_first_date(source_html):
                article["_original_pub_date"] = published.isoformat()
                article["pub_date"] = published.isoformat()
        full_headline = verified_full_headline(article, source_html, source_url)
        if full_headline:
            article["title"] = full_headline
        extraction = article_body.extract_article_body(source_html)
        body = extraction["body"]
        if not body:
            continue
        article["content"] = body[:5000]
        article["body"] = body[:5000]
        article["_body_scope"] = article_body.body_scope(body[:5000], extraction["method"], source_url)
        article.pop("_body_revalidation_required", None)
        article["_body_enriched"] = True
        article["_body_status"] = "read"


def mentions_own_company(article: dict) -> bool:
    """The company is named in the preview, or its own search query returned the story.

    A portal search hit for the company name means the name is in the article even when the
    preview does not show it, which is exactly when the body has to be read.
    """
    preview = f"{article.get('title') or ''} {article.get('description') or ''}"
    query = f"{article.get('keyword') or ''} {article.get('keyword_query') or ''}"
    return bool(analyzer.deterministic_risk.OWN_PATTERN.search(preview)
                or analyzer.deterministic_risk.OWN_PATTERN.search(query)
                or article.get("keyword_category") == "own")


def should_enrich_article_body(article: dict) -> bool:
    text = " ".join(
        str(value or "")
        for value in (
            article.get("title"),
            article.get("description"),
            article.get("keyword"),
            article.get("keyword_query"),
            article.get("source"),
            article.get("link"),
        )
    )
    own_or_ga_signal = re.search(
        "\uc778\uce74\uae08\uc735|\uc778\uce74|GA|\ubc95\uc778\ubcf4\ud5d8\ub300\ub9ac\uc810|"
        "\ubcf4\ud5d8\uc124\uacc4\uc0ac|\uc124\uacc4\uc0ac|\uae00\ub85c\ubc8c\uae08\uc735\ud310\ub9e4|"
        "\uba54\uac00|\uc601\uc9c4\uc5d0\uc14b",
        text,
        re.I,
    )
    risk_signal = re.search(
        "\ubcf4\ud5d8\uc0ac\uae30|\uace0\uc758\\s*\uad50\ud1b5\uc0ac\uace0|\ubcf4\ud5d8\uae08|"
        "\ud3b8\ucde8|\ud5c8\uc704\\s*\uc785\uc6d0|\uae08\uac10\uc6d0|\uae08\uc735\uac10\ub3c5\uc6d0|"
        "\uc81c\uc7ac|\ucc98\ubd84|\ub4f1\ub85d\\s*\ucde8\uc18c|\uc5c5\ubb34\\s*\uc815\uc9c0|"
        "\ub0b4\ubd80\ud1b5\uc81c|\uad00\ub9ac\\s*\uad6c\uba4d|\uacf5\ub8e1\\s*GA|유출|해킹|침해\\s*사고",
        text,
        re.I,
    )
    # These are body-review triggers, not grounds for a negative alert.
    # A market-related headline can still report actual misconduct in its body.
    adverse_practice_signal = _ADVERSE_PRACTICE_PREVIEW.search(text)
    security_signal = re.search(r"(?:보안|정보\s*보호|해킹).{0,40}(?:인력|투자|부족|위협|사각지대|취약)", text, re.I)
    financial_signal = re.search(
        r"행방\s*묘연|휴지\s*조각|전액\s*손상|손상\s*차손|회수\s*불능|"
        r"(?:공모\s*자금|조달\s*자금).{0,60}(?:사용처|사용\s*내역|용도|불명|불투명)|"
        r"(?:투자금|전환\s*사채|(?<![A-Za-z])CB(?![A-Za-z])).{0,60}(?:손상|손실|자본\s*잠식)",
        text, re.I,
    ) or analyzer.deterministic_risk.own_financial_context(article)
    return bool(own_or_ga_signal and (risk_signal or adverse_practice_signal or security_signal or financial_signal))


def extract_article_body_from_html(html: str) -> str:
    return article_body.extract_article_body(html)["body"]


def parse_article_date_from_html(html: str) -> datetime | None:
    if not html:
        return None
    patterns = [
        r'property=["\']article:published_time["\']\s+content=["\']([^"\']+)["\']',
        r'content=["\']([^"\']+)["\']\s+property=["\']article:published_time["\']',
        r'name=["\']pubdate["\']\s+content=["\']([^"\']+)["\']',
        r'itemprop=["\']datePublished["\'][^>]+content=["\']([^"\']+)["\']',
        r'"datePublished"\s*:\s*"([^"]+)"',
        r'"dateCreated"\s*:\s*"([^"]+)"',
        r'"publishedDate"\s*:\s*"([^"]+)"',
    ]
    for pattern in patterns:
        match = re.search(pattern, html, re.I | re.S)
        if match:
            parsed = parse_pub_date(match.group(1))
            if parsed:
                return parsed
    return None


def publisher_first_date(document: str) -> datetime | None:
    # Visible publication labels take precedence over CMS changes and portal refresh timestamps.
    visible = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", document, flags=re.I | re.S)
    visible = re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", visible))[:4500]
    match = re.search(r"(?:기사입력|입력|승인|최초\s*등록)\s*[:：]?\s*"
                      r"(\d{4})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})\.?\s+"
                      r"(\d{1,2}):(\d{2})(?::(\d{2}))?", visible)
    if match:
        try:
            return datetime(*map(int, match.groups("0")), tzinfo=KST).astimezone(timezone.utc)
        except ValueError:
            pass
    return parse_article_date_from_html(document)


def article_title_text(article: dict) -> str:
    return clean_html(f"{article.get('title', '')} {article.get('description', '')}")


def is_stale_google_reexposure(article: dict, rss_date: datetime, window: dict) -> bool:
    if article.get("portal") != "google":
        return False
    text = article_title_text(article)
    looks_like_series = "스캔들" in text or bool(re.search(r"[①②③④⑤⑥⑦⑧⑨⑩]|\[[^\]]{2,30}\]\s*\d+", text))
    if not looks_like_series:
        return False
    start = window["start"].astimezone(timezone.utc)
    if rss_date < start:
        return False
    current = datetime.now(timezone.utc)
    if current - rss_date > timedelta(days=1):
        return False
    return True


def original_date_allows_article(article: dict, parsed: datetime, window: dict) -> bool:
    html, final_url = fetch_article_html(article.get("link", ""))
    original_url = extract_original_article_url(html, final_url)
    if original_url:
        article["_original_url"] = original_url
        original_html, _ = fetch_article_html(original_url)
        original_date = publisher_first_date(original_html)
        if original_date:
            article["_original_pub_date"] = original_date.isoformat()
            start = window["start"].astimezone(timezone.utc)
            end = window["end"].astimezone(timezone.utc)
            return _within_window(original_date, start, end, window)
    return False


def clean_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    return (
        text.replace("&quot;", '"')
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .strip()
    )


def infer_press_name(title: str, link: str, fallback: str) -> str:
    resolved = publisher_identity.resolve_publisher({"title": title, "link": link, "source": fallback})
    if resolved["method"] != "unresolved":
        return resolved["name"]
    if publisher_identity.is_portal(link):
        return publisher_identity.valid_name(resolve_portal_press_from_page(link)) or publisher_identity.UNKNOWN
    return publisher_identity.UNKNOWN


def normalize_press_name(value: str) -> str:
    press = clean_html(value or "")
    press = re.sub(r"\s+", " ", press).strip()
    press = re.sub(r"\s+\|\s*(네이버|다음|구글|네이트).*$", "", press, flags=re.I)
    if not press:
        return ""
    aliased = PRESS_ALIAS_MAP.get(press, press)
    host = canonical_host(aliased)
    return publisher_identity.domain_name(host) or publisher_identity.valid_name(aliased)


def resolve_portal_press_from_page(link: str) -> str:
    """Best-effort publisher extraction for portal-hosted article pages."""
    try:
        response = requests.get(
            link,
            timeout=5,
            headers=RSS_REQUEST_HEADERS,
        )
        response.raise_for_status()
    except Exception:
        return ""

    html = response.text
    evidence = publisher_identity.publisher_from_html(html, response.url)
    if evidence:
        return evidence["name"]
    patterns = [
        r'class=["\'][^"\']*media_end_head_top_logo_img[^"\']*["\'][^>]+alt=["\']([^"\']+)["\']',
        r'alt=["\']([^"\']+)["\'][^>]+class=["\'][^"\']*media_end_head_top_logo_img[^"\']*["\']',
        r'class=["\'][^"\']*press_logo[^"\']*["\'][^>]+alt=["\']([^"\']+)["\']',
        r'alt=["\']([^"\']+)["\'][^>]+class=["\'][^"\']*press_logo[^"\']*["\']',
        r'data-office-name=["\']([^"\']+)["\']',
        r'"pressName"\s*:\s*"([^"]+)"',
        r'"officeName"\s*:\s*"([^"]+)"',
        r'"cpName"\s*:\s*"([^"]+)"',
    ]
    for pattern in patterns:
        match = re.search(pattern, html, re.S)
        if match:
            candidate = normalize_press_name(match.group(1))
            if candidate and candidate not in {"네이버뉴스", "네이버 스포츠", "구글뉴스"}:
                return candidate
    host = (urlparse(link).hostname or "").removeprefix("www.")
    original_url = "" if host.startswith("news.google.") else extract_original_article_url(html, response.url)
    if original_url:
        host = (urlparse(original_url).hostname or "").removeprefix("www.")
        if host in DOMAIN_PRESS_MAP:
            return DOMAIN_PRESS_MAP[host]
    office_id = extract_naver_office_id(html)
    if office_id in NAVER_OFFICE_ID_MAP:
        return NAVER_OFFICE_ID_MAP[office_id]
    return ""


def extract_original_article_url(html: str, final_url: str = "") -> str:
    # Daum's related-news outlinks are not the current article's original URL.
    if publisher_identity.is_daum_article(final_url):
        return ""
    patterns = [
        r'"orgUrl"\s*:\s*\{[\s\S]{0,1200}?"url"\s*:\s*"([^"]+)"',
        r'"officeOutlinkNews"\s*:\s*\[[\s\S]{0,1600}?"url"\s*:\s*"([^"]+)"',
        r'class=["\'][^"\']*media_end_head_origin_link[^"\']*["\'][^>]+href=["\']([^"\']+)["\']',
        r'href=["\']([^"\']+)["\'][^>]+class=["\'][^"\']*media_end_head_origin_link[^"\']*["\']',
        r'data-clk=["\']are\.ori["\'][^>]+href=["\']([^"\']+)["\']',
        r'href=["\']([^"\']+)["\'][^>]+data-clk=["\']are\.ori["\']',
    ]
    candidates = []
    for pattern in patterns:
        for match in re.finditer(pattern, html, re.S):
            value = clean_html(match.group(1) if match.groups() else match.group(0)).replace("\\/", "/")
            if value.startswith("http") and not is_rejected_original_url(value):
                candidates.append(value)
    if final_url and not is_rejected_original_url(final_url):
        candidates.insert(0, final_url)
    return candidates[0] if candidates else ""


def extract_naver_office_id(html: str) -> str:
    match = re.search(r'"officeId"\s*:\s*"(\d{3})"', html or "")
    return match.group(1) if match else ""


def canonical_host(value: str) -> str:
    value = (value or "").strip().lower()
    value = re.sub(r"^https?://", "", value)
    value = re.sub(r"^www\.", "", value)
    value = value.split("/", 1)[0]
    return value


def article_host(article: dict) -> str:
    link = str(article.get("link") or article.get("url") or "")
    return canonical_host(link)


def is_excluded_press_article(article: dict) -> bool:
    raw_link = str(article.get("link") or article.get("url") or "").lower()
    host = article_host(article)
    names = {
        str(article.get("source") or "").strip(),
        str(article.get("press") or "").strip(),
    }
    title = str(article.get("title") or "")
    if host in EXCLUDED_PRESS_HOSTS or any(blocked in raw_link for blocked in EXCLUDED_PRESS_HOSTS):
        return True
    if any(name in EXCLUDED_PRESS_NAMES for name in names):
        return True
    if any(name.lower().startswith("mhn") for name in names if name):
        return True
    return bool(re.match(r"^\s*\[(?:MHN포토|MHN스포츠|엠에이치앤포토)\]", title, re.I))


def is_rejected_original_url(value: str) -> bool:
    if is_media_url(value):
        return True
    host = (urlparse(value).hostname or "").removeprefix("www.").lower()
    if not host or host in PORTAL_HOSTS or host in STATIC_HOSTS:
        return True
    if "google." in host or "googleapis." in host or "gstatic." in host or "googleusercontent." in host:
        return True
    return bool(re.search(
        r"(/_next/static/|/static/|\.css(\?|$)|\.js(\?|$)|\.woff2?(\?|$)|\.ttf(\?|$)|\.otf(\?|$)|\.png(\?|$)|\.jpe?g(\?|$)|\.gif(\?|$)|\.svg(\?|$)|\.ico(\?|$)|\.webp(\?|$))",
        value,
        re.I,
    ))


def deduplicate(articles: list[dict]) -> list[dict]:
    seen = set()
    seen_portals = set()
    unique = []
    for article in collapse_portal_article_aliases(articles):
        if is_non_article_result(article):
            article["_excluded_reason"] = "publisher_feed" if is_feed_post(article) else "media_asset_or_photo_caption"
            continue
        # Different publisher article URLs remain distinct; grouping by issue happens later.
        key = str(article.get("link") or "").split("#", 1)[0] or normalize_for_dedup(article.get("title", ""))
        portal_key = portal_duplicate_key(article)
        if portal_key and portal_key in seen_portals:
            continue
        if key and key not in seen:
            seen.add(key)
            if portal_key:
                seen_portals.add(portal_key)
            unique.append(canonicalize_collected_article(article))
    return unique


def normalize_for_dedup(title: str) -> str:
    title = re.sub(r"\[[^\]]+\]|\([^)]+\)", "", title)
    title = re.sub(r"[^0-9A-Za-z가-힣]", "", title)
    return title.lower()[:80]


def apply_exclude_filter(articles: list[dict]) -> list[dict]:
    result = []
    for article in articles:
        if is_excluded_press_article(article):
            continue
        text = article_filter_text(article)
        if not any(word in text for word in config.EXCLUDE_KEYWORDS):
            result.append(article)
    return result


def apply_relevance_filter(articles: list[dict]) -> list[dict]:
    return [article for article in articles if is_relevant_article(article)]


def article_filter_text(article: dict) -> str:
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    return " ".join(
        str(value or "")
        for value in (
            article.get("title"),
            article.get("description"),
            article.get("content"),
            article.get("body"),
            raw.get("title"),
            raw.get("description"),
            raw.get("content"),
            raw.get("body"),
        )
    )


def is_relevant_article(article: dict) -> bool:
    text = article_filter_text(article)
    keyword = str(article.get("keyword", "")).strip()
    query = str(article.get("keyword_query") or keyword).strip()
    category = normalize_keyword_category(article.get("keyword_category"))
    if not text.strip():
        return False
    if analyzer.is_non_business_noise(article):
        return False
    if analyzer.is_sales_conduct_noise_text(text):
        return False

    if category == "other":
        if is_short_incar_collection_keyword(keyword) or is_short_incar_collection_keyword(query):
            return analyzer.has_short_incar_business_context(text)
        if analyzer.is_sales_conduct_context_text(text):
            return True
        return keyword_matches_text(text, keyword) or keyword_matches_text(text, query)

    if article.get("portal") == "trade_press":
        if category == "own":
            return any(name in text for name in analyzer.OWN_NAMES)
        return has_collection_context(text)

    if not article_matches_collection_keyword(article, text):
        return False

    if category == "own":
        return any(name in text for name in analyzer.OWN_NAMES)
    if category == "regulation":
        return has_collection_context(text) and any(word in text for word in analyzer.REGULATION_WORDS)
    if category in {"industry", "competitor"}:
        return has_collection_context(text)
    return has_collection_context(text)


def has_collection_context(text: str) -> bool:
    if analyzer.is_sales_conduct_noise_text(text):
        return False
    if analyzer.is_sales_conduct_context_text(text):
        return True
    if analyzer.contains_competitor_word(text):
        return True
    return any(word in text for word in COLLECTION_CONTEXT_WORDS)


def article_matches_collection_keyword(article: dict, text: str) -> bool:
    keyword = str(article.get("keyword") or "").strip()
    query = str(article.get("keyword_query") or keyword).strip()
    match_mode = normalize_keyword_match_mode(article.get("keyword_match_mode"))
    context_terms = normalize_term_list(article.get("keyword_context_terms"))
    exclude_terms = normalize_term_list(article.get("keyword_exclude_terms"))
    if analyzer.is_sales_conduct_noise_text(text):
        return False
    if terms_match_text(text, exclude_terms):
        return False
    if context_terms and not terms_match_text(text, context_terms):
        return False
    if is_short_incar_collection_keyword(keyword) or is_short_incar_collection_keyword(query):
        return analyzer.has_short_incar_business_context(text)
    if analyzer.is_sales_conduct_context_text(text) and (
        "1200" in compact_keyword(keyword)
        or "수수료" in keyword
        or "정착지원금" in keyword
        or "부당승환" in keyword
        or "승환" in keyword
    ):
        return True
    if match_mode == "exact":
        return exact_keyword_matches_text(text, query) or exact_keyword_matches_text(text, keyword)
    if match_mode == "strict":
        return keyword_matches_text(text, query)
    if article.get("keyword_strict_query"):
        return keyword_matches_text(text, query)
    return keyword_matches_text(text, query) or keyword_matches_text(text, keyword)


def configure_context_rules_from_supabase() -> None:
    try:
        publisher_identity.configure_aliases(supabase_store.load_press_alias_rows())
    except Exception as error:
        console.print(f"[yellow]Publisher aliases unavailable; using bundled registry:[/] {error}")
    try:
        analyzer.configure_context_rules(supabase_store.load_monitor_context_rules())
    except Exception as error:
        console.print(f"[yellow]문맥 규칙 DB 로드 건너뜀:[/] {error}")


def keyword_matches_text(text: str, keyword: str) -> bool:
    keyword = str(keyword or "").strip()
    if not keyword:
        return False
    return keyword in text or compact_keyword(keyword) in compact_keyword(text)


def exact_keyword_matches_text(text: str, keyword: str) -> bool:
    keyword = str(keyword or "").strip()
    if not keyword:
        return False
    return bool(re.search(rf"(?<![0-9A-Za-z가-힣]){re.escape(keyword)}(?![0-9A-Za-z가-힣])", text, flags=re.IGNORECASE))


def terms_match_text(text: str, terms: list[str]) -> bool:
    return any(term_matches_text(text, term) for term in terms)


def term_matches_text(text: str, term: str) -> bool:
    term = str(term or "").strip()
    if not term:
        return False
    if re.fullmatch(r"[A-Za-z0-9]{1,3}", term):
        return bool(re.search(rf"(?<![0-9A-Za-z]){re.escape(term)}(?![0-9A-Za-z])", text, flags=re.IGNORECASE))
    return term in text or compact_keyword(term) in compact_keyword(text)


def compact_keyword(value: str) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def is_short_incar_collection_keyword(keyword: str) -> bool:
    normalized = compact_keyword(keyword)
    return normalized in {"인카", "inca", "incar"}


def is_broad_reputation_keyword(keyword: str) -> bool:
    normalized = compact_keyword(keyword)
    return normalized in {compact_keyword(item) for item in BROAD_REPUTATION_KEYWORDS}


def _daily_observations(window: dict) -> list[dict]:
    try:
        return supabase_store.load_daily_observations(window["end"] - timedelta(hours=24), window["end"])
    except Exception as exc:
        print(f"Daily observation lookup unavailable ({type(exc).__name__}); using fresh searches.")
        return []


def _previous_daily_coverage(since: datetime, start: datetime, end: datetime) -> tuple[set, list]:
    previous = set()
    scanned = []
    for day in (since.date(), end.date()):
        for archive in archiver.load_day_slots(day):
            prior = archive.get("window", {})
            left, right = parse_pub_date(prior.get("start")), parse_pub_date(prior.get("end"))
            if not left or not right or right < since or right > start or prior.get("slot") not in report_window.DAILY_SLOTS:
                continue
            for row in archive.get("articles", []):
                previous.update(archiver.collection_keys(row))
            if "collection_keys" in archive:
                previous.update(archive["collection_keys"])
                scanned.append((left, right))
    return previous, scanned


def _observed_article(row: dict) -> dict:
    article = {**row, "description": row.get("description") or "",
               "keyword_category": row.get("keyword_category") or infer_keyword_category(row.get("keyword") or ""),
               "pub_date": row.get("source_published_at") or row.get("pub_date"),
               "_original_pub_date": row.get("source_published_at") or ""}
    # A company search hit is not proof of a mention. Recheck trade-press titles independently.
    if (article["keyword_category"] == "own" and not is_relevant_article(article)
            and ENABLE_TRADE_PRESS_SOURCES and article.get("source") in {s["name"] for s in TRADE_PRESS_SOURCES}):
        title = publisher_identity.display_headline(article)
        match = re.search(r"보험권|보험사|보험업계|보험대리점|보험설계사|손해보험|생명보험|생보사|손보사|(?<![a-zA-Z])GA(?![a-zA-Z])", title)
        if match:
            article.update(keyword=match.group(), keyword_category="industry")
    return article


def resolve_collected_articles(articles: list[dict], *, not_before: datetime | None = None) -> list[dict]:
    """Reject old Google re-indexes without merging or rewriting the historical article."""
    rows = supabase_store.resolve_stored_article_aliases(articles)
    rows = [row for row in rows if not is_feed_post(row)]
    # A registered alias can resolve to an old publisher record after the initial time check.
    if not_before is not None:
        rows = [r for r in rows if not r.get("_portal_link")
                or (publication_timestamp(r) or not_before) >= not_before]
    candidates = []
    for row in rows:
        if publisher_identity.host_of(row.get("link")) not in {"news.google.com", "news.google.co.kr"}:
            continue
        if row.get("_original_pub_date") or row.get("source_published_at"):
            continue
        if key := replay_headline(row):
            candidates.append((row, key, publication_timestamp(row)))
    if not candidates:
        return rows
    since = min(feed for _, _, feed in candidates) - timedelta(days=30)
    history = supabase_store.load_publisher_history([r for r, _, _ in candidates], since)
    if not history:
        return rows
    originals = {}
    for row in [*history, *rows]:
        if not publisher_identity.is_portal(row.get("link")) and (key := replay_headline(row)):
            originals.setdefault(key, {})[canonical_article_link(row["link"])] = row
    stale = set()
    for row, key, feed in candidates:
        matches = originals.get(key, {})
        if len(matches) != 1:
            continue
        original = next(iter(matches.values()))
        target = row.get("_original_url") or row.get("original_url")
        if target and not publisher_identity.is_portal(target) and canonical_article_link(target) not in matches:
            continue
        published = parse_pub_date(original.get("source_published_at") or original.get("pub_date"))
        discovered = parse_pub_date(original.get("discovered_at"))
        if published and discovered and max(published, discovered) <= feed - timedelta(hours=24):
            row["_excluded_reason"] = "google_reexposure_of_stored_original"
            stale.add(row["link"])
    return [row for row in rows if row.get("link") not in stale]


def reconcile_daily_articles(articles: list[dict], window: dict, observations: list[dict]) -> list[dict]:
    """Supplement a fixed edition without replaying yesterday's lower-ranked stories."""
    start, end = window["start"], window["end"]
    since = end - timedelta(hours=24)
    previous, scanned = _previous_daily_coverage(since, start, end)

    recovered = []
    first_seen = {}
    originals = {}
    for row in observations:
        discovered = parse_pub_date(row.get("discovered_at"))
        if not discovered or not since <= discovered < end:
            continue
        article = _observed_article(row)
        original = parse_pub_date(row.get("source_published_at"))
        for key in archiver.collection_keys(article):
            first_seen[key] = min(discovered, first_seen.get(key, discovered))
            if original:
                originals[key] = min(original, originals.get(key, original))
        recovered.append(article)

    # Prefer the current search result and retain the usual noise filters.
    recovered = apply_exclude_filter(apply_relevance_filter(recovered))
    candidates = deduplicate([*articles, *recovered]) if recovered else articles
    pending = []
    for row in candidates:
        stamp = parse_pub_date(row.get("_original_pub_date") or row.get("source_published_at") or row.get("pub_date"))
        if (stamp and since <= stamp < end and not analyzer.is_passive_market_list(row)
                and not archiver.collection_keys(row) & previous):
            pending.append(row)
    pending = apply_collection_window_filter(pending, {**window, "start": since})
    # Resolving a portal copy may change both the URL and the publication time.
    eligible = []
    for row in resolve_collected_articles(pending):
        keys = archiver.collection_keys(row)
        if keys & previous:
            continue
        original = min((originals[key] for key in keys if key in originals), default=None)
        stamp = parse_pub_date(row.get("_original_pub_date")) or original or parse_pub_date(row.get("pub_date"))
        if not stamp or not since <= stamp < end:
            continue
        if original:
            row["_original_pub_date"] = stamp.isoformat()
        if row.get("_original_pub_date"):
            row["pub_date"] = row["_original_pub_date"]
        if stamp < start:
            # Until the first full scan index exists, require evidence of a delayed discovery.
            known = min((first_seen[key] for key in keys if key in first_seen), default=None)
            if not (keys and (any(left <= stamp < right for left, right in scanned)
                              or (known and start <= known < end))):
                continue
            row["_late_publication"] = stamp.astimezone(KST).strftime("%m.%d %H:%M")
        eligible.append(row)
    print(f"Daily coverage {window['slot']}: {len(eligible)} candidates, "
          f"{sum(bool(row.get('_late_publication')) for row in eligible)} late, {len(observations)} observations.")
    return eligible


def _within_window(stamp: datetime, start: datetime, end: datetime, window: dict) -> bool:
    if window.get("slot") in report_window.DAILY_SLOTS:
        return start <= stamp < end
    return start <= stamp <= end


def apply_collection_window_filter(articles: list[dict], window: dict) -> list[dict]:
    start = window["start"].astimezone(timezone.utc)
    end = window["end"].astimezone(timezone.utc)
    result = []
    for article in articles:
        original = article.get("_original_pub_date") or article.get("source_published_at")
        parsed = parse_pub_date(original or article.get("pub_date", ""))
        if not parsed:
            article["_excluded_reason"] = "missing_or_unparseable_pub_date"
            continue
        if not _within_window(parsed, start, end, window):
            article["_excluded_reason"] = "outside_collection_window"
            continue
        if original:
            article["pub_date"] = article["_original_pub_date"] = parsed.isoformat()
        elif is_stale_google_reexposure(article, parsed, window) and not original_date_allows_article(article, parsed, window):
            article["_excluded_reason"] = "google_rss_reexposure_without_current_original_date"
            continue
        result.append(article)
    return result


def parse_pub_date(value: str) -> datetime | None:
    if not value:
        return None
    normalized = str(value).strip()
    try:
        parsed = parsedate_to_datetime(normalized)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except Exception:
        pass
    try:
        parsed = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=KST)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def print_collection_stats(
    stats: list[tuple[str, int, int]],
    before: int,
    dedup: int,
    relevant: int,
    excluded: int,
    in_window: int,
    window_label: str,
) -> None:
    table = Table(title="수집 결과")
    table.add_column("키워드", style="cyan")
    table.add_column("Naver", justify="right")
    table.add_column("Google", justify="right")
    for keyword, naver, google in stats:
        table.add_row(keyword, str(naver), str(google))
    console.print(table)
    console.print(
        f"[green]수집 {before}건[/] -> 중복제거 {dedup}건 -> 업종 관련성 {relevant}건 "
        f"-> 제외어 필터 {excluded}건 "
        f"-> {window_label} {in_window}건"
    )
