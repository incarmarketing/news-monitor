"""Optional Supabase persistence for collected monitoring data."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import parse_qs, parse_qsl, quote, urlencode, urlparse, urlsplit

import requests
from dotenv import load_dotenv

import analyzer
import article_body
import publisher_identity
from article_quality import is_feed_post, is_fragment_title
from article_aliases import (alias_lookup_bounds, article_link_aliases, cached_full_headline, canonical_article_link,
                             canonicalize_collected_article, collapse_portal_article_aliases, collapse_publisher_copies, has_story_text,
                             portal_alias_targets, publication_minute, publisher_story_id, TRUNCATED)

load_dotenv()
KST = timezone(timedelta(hours=9))

ARTICLE_COLUMNS = (
    "article_hash",
    "alert_identity",
    "report_date",
    "report_slot",
    "window_label",
    "window_start",
    "window_end",
    "risk_level",
    "title",
    "link",
    "source",
    "keyword",
    "summary",
    "discovered_at",
    "pub_date",
    "source_published_at",
    "pub_date_raw",
    "score",
    "category",
    "tone",
    "own_mentioned",
    "negative_target",
    "classification_evidence",
    "classification_reason",
    "classification_confidence",
    "classification_provider",
    "classification_ruleset_version",
    "document_type",
    "own_role",
    "risk_event_type",
    "alert_eligible",
    "classification_decision_path",
    "clipping_recommended",
    "clipping_reason",
    "cluster_size",
    "raw",
)

NEGATIVE_WATCH_COLUMNS = (
    "run_key",
    "scanned_at",
    "minutes_back",
    "scanned_count",
    "negative_count",
    "new_negative_count",
    "status",
    "message",
)

RISK_RESPONSE_DRAFT_COLUMNS = (
    "article_hash",
    "draft_type",
    "title",
    "link",
    "source",
    "tone",
    "risk_level",
    "issue",
    "draft",
    "status",
    "model",
    "context",
    "created_by",
)

GA_COMPANY_COLUMNS = (
    "name",
    "short_name",
    "display_order",
    "active",
    "source_note",
)

GA_DISCLOSURE_COLUMNS = (
    "company_name",
    "stand_mm",
    "period_label",
    "planners",
    "stay_rate",
    "retention_13_life",
    "retention_13_nonlife",
    "retention_25_life",
    "retention_25_nonlife",
    "poor_sales_life",
    "poor_sales_nonlife",
    "withdrawal_life",
    "withdrawal_nonlife",
    "source_url",
    "source_payload",
)

GA_REVENUE_COLUMNS = (
    "company_name",
    "period_key",
    "period_label",
    "amount_krw_100m",
    "operating_profit_krw_100m",
    "net_income_krw_100m",
    "status",
    "source_label",
    "source_url",
    "note",
    "confirmed_at",
)

GA_MARKET_COLUMNS = (
    "stand_mm",
    "period_label",
    "companies_count",
    "total_planners",
    "stay_rate",
    "retention_13_life",
    "retention_13_nonlife",
    "retention_25_life",
    "retention_25_nonlife",
    "poor_sales_life",
    "poor_sales_nonlife",
)

GA_COLLECT_RUN_COLUMNS = (
    "run_key",
    "job_type",
    "stand_mm",
    "status",
    "message",
    "rows_collected",
    "started_at",
    "finished_at",
)

MEDIA_RELATION_EXCLUDED_SOURCES = {
    "google",
    "naver",
    "daum",
    "bing",
    "금융감독원",
    "금융위원회",
    "금융보안원",
    "금융소비자보호처",
}

CATEGORY_FEEDBACK_MAP = {
    "own": "own",
    "company": "own",
    "당사": "own",
    "당사 보도": "own",
    "인카": "own",
    "regulation": "regulation",
    "policy": "regulation",
    "정책/규제": "regulation",
    "규제/정책": "regulation",
    "정책": "regulation",
    "규제": "regulation",
    "competitor": "competitor",
    "ga": "competitor",
    "GA": "competitor",
    "보험사": "competitor",
    "경쟁사": "competitor",
    "industry": "industry",
    "market": "industry",
    "업계동향": "industry",
    "업계 동향": "industry",
    "sponsorship": "sponsorship",
    "sponsor": "sponsorship",
    "브랜드/스폰서십": "sponsorship",
    "브랜드": "sponsorship",
    "스폰서십": "sponsorship",
    "후원/스폰서십": "sponsorship",
    "기타": "other",
    "other": "other",
    "제외": "other",
    "exclude": "other",
    "noise": "other",
}

TONE_FEEDBACK_MAP = {
    "positive": "positive",
    "긍정": "positive",
    "neutral": "neutral",
    "중립": "neutral",
    "caution": "caution",
    "warning": "caution",
    "주의": "caution",
    "negative": "negative",
    "high": "negative",
    "부정": "negative",
    "exclude": "exclude",
    "excluded": "exclude",
    "noise": "exclude",
    "제외": "exclude",
    "노이즈": "exclude",
}

EXCLUDE_CATEGORY_LABELS = {"제외", "exclude", "excluded", "noise", "노이즈"}


class SupabaseConfigError(RuntimeError):
    """Raised when Supabase credentials are incomplete."""


def is_enabled() -> bool:
    return bool(os.getenv("SUPABASE_URL") and write_key())


def write_key() -> str:
    return os.getenv("SUPABASE_SERVICE_ROLE_KEY") or ""


def headers() -> dict[str, str]:
    key = write_key()
    if not key:
        raise SupabaseConfigError("Supabase write key is not configured.")
    return {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json; charset=utf-8",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }


def base_url() -> str:
    value = os.getenv("SUPABASE_URL", "").rstrip("/")
    if not value:
        raise SupabaseConfigError("SUPABASE_URL is not configured.")
    return value


def request(method: str, path: str, **kwargs: Any) -> requests.Response:
    if isinstance(kwargs.get("data"), str):
        kwargs["data"] = kwargs["data"].encode("utf-8")
    extra_headers = kwargs.pop("headers", None) or {}
    request_headers = headers()
    request_headers.update(extra_headers)
    response = requests.request(
        method,
        f"{base_url()}/rest/v1/{path}",
        headers=request_headers,
        timeout=kwargs.pop("timeout", 30),
        **kwargs,
    )
    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        detail = response.text[:500].replace("\n", " ")
        raise requests.HTTPError(f"{exc} - {detail}", response=response) from exc
    return response


def article_hash(article: dict) -> str:
    seed = canonical_article_link(article.get("link")) or f"{article.get('title', '')}|{article.get('pub_date', '')}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def article_alert_identity(article: dict) -> str:
    """Return a stable title identity across regenerated portal URLs."""
    title = publisher_identity.display_headline(article)
    title = re.sub(r"<[^>]+>", " ", title)
    title = re.sub(r"^\s*\[[^\]]{1,40}\]\s*", "", title)
    title = re.sub(r"\s+-\s+(?:www\.)?[a-z0-9.-]+\.[a-z]{2,}\s*$", "", title, flags=re.I)
    return re.sub(r"[^0-9a-zA-Z가-힣]+", "", title).lower()[:300]


def normalize_feedback_link(value: object) -> str:
    raw = str(value or "").strip()
    if not raw or raw == "#":
        return ""
    # The query is often the only article identity (idxno, ncd, ud, ...).
    # Remove only known tracking parameters, never all query values.
    try:
        url = urlsplit(raw)
        if not url.hostname or url.scheme not in {"http", "https"}:
            return ""
        query = [
            (key, item) for key, item in parse_qsl(url.query, keep_blank_values=True)
            if not key.lower().startswith("utm_")
            and key.lower() not in {"gclid", "fbclid"}
            and not (url.hostname == "news.kbs.co.kr" and key == "ref")
        ]
    except ValueError:
        return ""
    return canonical_article_link(url._replace(netloc=url.netloc.lower(), path=url.path.rstrip("/"),
                                              query=urlencode(sorted(query, key=lambda pair: pair[0])), fragment="").geturl())


def normalize_feedback_title(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def normalize_feedback_category(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    return CATEGORY_FEEDBACK_MAP.get(text) or CATEGORY_FEEDBACK_MAP.get(text.lower(), "")


def normalize_feedback_tone(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    return TONE_FEEDBACK_MAP.get(text) or TONE_FEEDBACK_MAP.get(text.lower(), "")


def feedback_index_key(kind: str, value: str) -> str:
    return f"{kind}:{value}"


def build_classification_feedback_index(rows: list[dict]) -> dict[str, dict]:
    """Build a latest-first correction lookup keyed by hash, link, and title."""
    index: dict[str, dict] = {}
    for row in rows:
        category = normalize_feedback_category(row.get("corrected_category"))
        tone = normalize_feedback_tone(row.get("corrected_tone"))
        if str(row.get("corrected_category") or "").strip() in EXCLUDE_CATEGORY_LABELS and not tone:
            tone = "exclude"
        if not category and not tone:
            continue
        correction = {
            "category": category,
            "tone": tone,
            "reason": row.get("reason", ""),
            "created_at": row.get("created_at", ""),
        }
        keys = []
        article_hash_value = str(row.get("article_hash") or "").strip()
        if article_hash_value:
            keys.append(feedback_index_key("hash", article_hash_value))
        link = normalize_feedback_link(row.get("link"))
        if link:
            keys.append(feedback_index_key("link", link))
        title = normalize_feedback_title(row.get("title"))
        # Identical recurring headlines with different article IDs are not overrides.
        if title and not keys:
            keys.append(feedback_index_key("title", title))
        for key in keys:
            index.setdefault(key, correction)
    return index


def load_classification_feedback_index(limit: int = 5000) -> dict[str, dict]:
    if not is_enabled():
        return {}
    query = (
        "classification_feedback?"
        "select=article_hash,title,link,corrected_category,corrected_tone,reason,created_at"
        "&order=created_at.desc"
        f"&limit={limit}"
    )
    if _watch_db_required():
        return build_classification_feedback_index(_watch_rows(query))
    try:
        rows = request("GET", query).json()
        return build_classification_feedback_index(rows if isinstance(rows, list) else [])
    except Exception as error:
        print(f"Supabase classification feedback lookup skipped: {error}")
        return {}


def load_classification_feedback_rows(limit: int = 500) -> list[dict]:
    """Return recent manual classification corrections for the operations ledger."""
    if not is_enabled():
        return []
    query = (
        "classification_feedback?"
        "select=id,article_hash,title,link,previous_category,previous_tone,corrected_category,corrected_tone,reason,created_by,created_at"
        "&order=created_at.desc"
        f"&limit={limit}"
    )
    try:
        rows = request("GET", query).json()
    except Exception as error:
        print(f"Supabase classification feedback rows skipped: {error}")
        return []
    if not isinstance(rows, list):
        return []
    sanitized: list[dict] = []
    for row in rows:
        title = str(row.get("title") or "").strip()
        article_hash_value = str(row.get("article_hash") or "").strip()
        link = str(row.get("link") or "").strip()
        if not title and not article_hash_value and not link:
            continue
        sanitized.append(
            {
                "id": row.get("id"),
                "article_hash": article_hash_value,
                "title": title,
                "link": link,
                "previous_category": row.get("previous_category") or "",
                "previous_tone": row.get("previous_tone") or "",
                "corrected_category": row.get("corrected_category") or "",
                "corrected_tone": row.get("corrected_tone") or "",
                "reason": row.get("reason") or "",
                "created_by": "운영자" if row.get("created_by") else "",
                "created_at": row.get("created_at") or "",
            }
        )
    return sanitized


def classification_feedback_keys_for_article(article: dict) -> list[str]:
    keys = []
    existing_hash = str(article.get("article_hash") or article.get("id") or "").strip()
    if existing_hash and len(existing_hash) >= 24:
        keys.append(feedback_index_key("hash", existing_hash))
    try:
        keys.append(feedback_index_key("hash", article_hash(article)))
    except Exception:
        pass
    link = normalize_feedback_link(article.get("link"))
    if link:
        keys.append(feedback_index_key("link", link))
    for alias in article_link_aliases(article):
        if alias["articleHash"]:
            keys.append(feedback_index_key("hash", alias["articleHash"]))
        if alias_link := normalize_feedback_link(alias["link"]):
            keys.append(feedback_index_key("link", alias_link))
    title = normalize_feedback_title(article.get("title"))
    if title:
        keys.append(feedback_index_key("title", title))
    return list(dict.fromkeys(keys))


def apply_classification_feedback(article: dict, feedback_index: dict[str, dict]) -> bool:
    if not feedback_index:
        return False
    correction = None
    for key in classification_feedback_keys_for_article(article):
        correction = feedback_index.get(key)
        if correction:
            break
    if not correction:
        return False

    category = correction.get("category", "")
    tone = correction.get("tone", "")
    if category:
        article["_category"] = category
        article["category"] = category
    if tone:
        article["_tone"] = tone
        article["tone"] = tone
    if (tone and tone != "negative") or (category and category != "own"):
        article["alert_eligible"] = False
        article["negative_target"] = "none"
        if isinstance(article.get("_ai_context"), dict):
            article["_ai_context"].update(alert_eligible=False, negative_target="none",
                                           **{k: v for k, v in (("category", category), ("tone", tone)) if v})
    if tone == "exclude":
        article["_score"] = min(int(article.get("_score") or article.get("score") or 0), 0)
        article["status"] = "excluded_by_feedback"
    article["_feedback_applied"] = True
    if correction.get("reason"):
        article["_feedback_reason"] = correction.get("reason")
    return bool(category or tone)


def apply_classification_feedback_to_articles(
    articles: list[dict],
    feedback_index: dict[str, dict] | None = None,
) -> int:
    feedback_index = feedback_index if feedback_index is not None else load_classification_feedback_index()
    if not feedback_index:
        return 0
    applied = 0
    for article in articles:
        if apply_classification_feedback(article, feedback_index):
            applied += 1
    if applied:
        print(f"Classification feedback applied: {applied} article(s)")
    return applied


def load_article_analysis_cache(articles: list[dict], batch_size: int = 80, *, strict: bool = False) -> dict[str, dict]:
    """Return existing article analysis keyed by article_hash.

    This keeps scheduled jobs light: previously analyzed articles reuse stored
    classification/summary values instead of spending AI tokens again.
    """
    if not is_enabled() or not articles:
        return {}
    hashes = []
    for article in articles:
        try:
            value = article_hash(article)
        except Exception:
            continue
        if value:
            hashes.append(value)
    hashes = list(dict.fromkeys(hashes))
    if not hashes:
        return {}

    columns = (
        "article_hash,title,link,source,keyword,summary,score,category,tone,"
        "own_mentioned,negative_target,classification_evidence,classification_reason,"
        "classification_confidence,classification_provider,classification_ruleset_version,"
        "document_type,own_role,risk_event_type,alert_eligible,classification_decision_path,"
        "clipping_recommended,clipping_reason,"
        "raw,created_at"
    )
    fallback_columns = "article_hash,title,link,source,keyword,summary,score,category,tone,raw,created_at"
    result: dict[str, dict] = {}
    for index in range(0, len(hashes), batch_size):
        batch = hashes[index : index + batch_size]
        hash_filter = ",".join(batch)
        try:
            rows = request(
                "GET",
                "news_articles?"
                f"select={columns}"
                f"&article_hash=in.({quote(hash_filter, safe=',')})"
                "&order=created_at.desc",
            ).json()
        except Exception as error:
            try:
                rows = request(
                    "GET",
                    "news_articles?"
                    f"select={fallback_columns}"
                    f"&article_hash=in.({quote(hash_filter, safe=',')})"
                    "&order=created_at.desc",
                ).json()
            except Exception as fallback_error:
                if strict:
                    raise RuntimeError("article_cache_lookup_failed") from fallback_error
                print(f"Supabase article analysis cache skipped: {error}; fallback: {fallback_error}")
                continue
        if not isinstance(rows, list):
            if strict:
                raise RuntimeError("invalid_article_cache_response")
            continue
        for row in rows:
            key = str(row.get("article_hash") or "").strip()
            if key and key not in result:
                result[key] = row
    return result


def apply_article_analysis_cache(article: dict, cache_index: dict[str, dict]) -> bool:
    if not cache_index:
        return False
    try:
        key = article_hash(article)
    except Exception:
        return False
    row = cache_index.get(key)
    if not row:
        return False

    raw = row.get("raw") if isinstance(row.get("raw"), dict) else {}
    # Reuse original evidence, not the cached verdict. Metadata-only sources
    # keep a bounded verified sentence; full bodies remain subject to policy.
    full_headline = cached_full_headline(article, row)
    if full_headline:
        article["title"] = full_headline
    # article_hash normally identifies a URL, not a revision. A correction
    # must not inherit the previous story's text, summary or classification.
    if article.get("title") and row.get("title") and article["title"] != row["title"]:
        if publisher_identity.display_headline(article) != publisher_identity.display_headline(row):
            article["_analysis_cache_source_mismatch"] = True
            return False
    if not (article.get("body") or article.get("content")):
        if article_body.verified_body(raw):
            article.update(article_body.replace_source_fields(
                article, title=article.get("title", ""), description=article.get("description", ""),
                body=raw.get("body") or raw.get("content"), method=raw["_body_scope"]["method"],
                source_url=raw["_body_scope"]["source_url"]))
        proof_article = {**article, "_source_evidence_scope": raw.get("_source_evidence_scope")}
        if article_body.verified_source_evidence(proof_article):
            article["_source_evidence_scope"] = dict(raw["_source_evidence_scope"])
    # Publisher evidence survives classification-rule changes and is reused
    # from the same fetched row, without another lookup or page request.
    if publisher_identity.resolve_publisher(article)["name"] == publisher_identity.UNKNOWN:
        identity = publisher_identity.resolve_publisher(row)
        if identity["name"] != publisher_identity.UNKNOWN:
            article.setdefault("source_raw", article.get("source", ""))
            article["source"] = identity["name"]
            article["publisher_resolution"] = identity
            evidence = raw.get("publisher_evidence")
            if isinstance(evidence, dict) and publisher_identity.valid_page_evidence(evidence):
                article["publisher_evidence"] = dict(evidence)
    if article.get("_feedback_applied"):
        return False
    cached_context = raw.get("_ai_context") if isinstance(raw.get("_ai_context"), dict) else raw.get("ai_context")
    cached_context = cached_context if isinstance(cached_context, dict) else {}
    current_ruleset = analyzer.classification_ruleset_version()
    cached_ruleset = str(
        row.get("classification_ruleset_version")
        or cached_context.get("classification_ruleset_version")
        or ""
    ).strip()

    category = str(row.get("category") or "").strip()
    tone = str(row.get("tone") or "").strip()
    summary = str(row.get("summary") or "").strip()
    if category not in analyzer.AI_CONTEXT_CATEGORIES - {"exclude"}:
        category = ""
    if tone not in analyzer.AI_CONTEXT_TONES - {"exclude"}:
        tone = ""
    if not category and not tone and not summary:
        return False

    if summary:
        article["_summary"] = summary
    if cached_ruleset != current_ruleset:
        article["_analysis_cache_stale"] = True
        article["_analysis_cache_stored_ruleset"] = cached_ruleset or "legacy"
        article["_analysis_cache_current_ruleset"] = current_ruleset
        return False

    fresh_scope = article.get("_body_scope") or {}
    cached_scope = raw.get("_body_scope") or {}
    if fresh_scope.get("body_sha256") and fresh_scope.get("body_sha256") != cached_scope.get("body_sha256"):
        article["_analysis_cache_source_mismatch"] = True
        return False

    cached_own_scope = (
        category in {"own", "sponsorship"}
        or row.get("own_mentioned") is True
        or cached_context.get("own_mentioned") is True
        or str(row.get("negative_target") or cached_context.get("negative_target") or "").strip() == "own"
    )
    if cached_own_scope and not analyzer.is_own_article(article):
        article["_analysis_cache_source_mismatch"] = True
        article["_analysis_cache_stored_ruleset"] = cached_ruleset
        article["_analysis_cache_current_ruleset"] = current_ruleset
        return False

    context = {
        **cached_context,
        "category": category or cached_context.get("category") or article.get("_category") or article.get("category") or "",
        "tone": tone or cached_context.get("tone") or article.get("_tone") or article.get("tone") or "",
        "own_mentioned": row.get("own_mentioned", cached_context.get("own_mentioned")),
        "negative_target": row.get("negative_target") or cached_context.get("negative_target") or "none",
        "evidence": row.get("classification_evidence") or cached_context.get("evidence") or "",
        "reason": row.get("classification_reason") or cached_context.get("reason") or "",
        "confidence": row.get("classification_confidence") or cached_context.get("confidence") or 0,
        "provider": row.get("classification_provider") or cached_context.get("provider") or "news_articles_cache",
        "classification_ruleset_version": cached_ruleset,
        "document_type": row.get("document_type") or cached_context.get("document_type") or "other",
        "own_role": row.get("own_role") or cached_context.get("own_role") or "absent",
        "risk_event_type": row.get("risk_event_type") or cached_context.get("risk_event_type") or "none",
        "alert_eligible": bool(row.get("alert_eligible") or cached_context.get("alert_eligible")),
        "classification_decision_path": row.get("classification_decision_path")
        or cached_context.get("classification_decision_path")
        or {},
        "clipping_recommended": row.get("clipping_recommended", cached_context.get("clipping_recommended")),
        "clipping_reason": row.get("clipping_reason") or cached_context.get("clipping_reason") or "",
    }
    if category:
        article["_category"] = category
        article["category"] = category
    if tone:
        article["_tone"] = tone
        article["tone"] = tone
    if row.get("score") is not None:
        article["_cached_score"] = row.get("score")
    article["_ai_context"] = context
    article["_analysis_cache_applied"] = True
    article["_analysis_cache_source"] = "news_articles"
    return True


def apply_cached_analysis_to_articles(
    articles: list[dict],
    cache_index: dict[str, dict] | None = None,
) -> int:
    cache_index = cache_index if cache_index is not None else load_article_analysis_cache(articles, strict=_watch_db_required())
    if not cache_index:
        return 0
    applied = 0
    for article in articles:
        if apply_article_analysis_cache(article, cache_index):
            applied += 1
    if applied:
        print(f"Article analysis cache applied: {applied} article(s)")
    return applied


def parse_pub_date(value: str) -> str | None:
    if not value:
        return None
    raw = str(value).strip()
    try:
        parsed = parsedate_to_datetime(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    except Exception:
        pass
    normalized = (
        raw.replace("년", "-")
        .replace("월", "-")
        .replace("일", "")
        .replace(".", "-")
        .strip()
    )
    normalized = " ".join(normalized.split())
    normalized = re.sub(r"(\d{4}-\d{1,2}-\d{1,2})-\s+", r"\1 ", normalized)
    for fmt in (
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%S.%f%z",
        "%Y-%m-%d %H:%M:%S%z",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
    ):
        try:
            parsed = datetime.strptime(normalized, fmt)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=KST)
            return parsed.astimezone(timezone.utc).isoformat()
        except ValueError:
            continue
    return None


def save_report_run(archive_payload: dict) -> None:
    if not is_enabled():
        return

    window = archive_payload.get("window", {})
    metrics = archive_payload.get("metrics", {})
    report_date = archive_payload.get("date")
    slot = window.get("slot", "")
    run_key = f"{report_date}-{slot}"

    run_row = {
        "run_key": run_key,
        "report_date": report_date,
        "report_slot": slot,
        "timestamp": archive_payload.get("timestamp"),
        "window_label": window.get("label", ""),
        "window_start": window.get("start"),
        "window_end": window.get("end"),
        "risk_level": metrics.get("risk_level", "LOW"),
        "metrics": metrics,
        "briefing": archive_payload.get("briefing", ""),
    }
    request("POST", "report_runs?on_conflict=run_key", data=json.dumps([run_row], ensure_ascii=False))

    articles = archive_payload.get("articles", [])
    apply_classification_feedback_to_articles(articles)
    rows = [
        normalize_article(article, archive_payload)
        for article in articles
    ]
    if rows:
        save_news_article_rows(rows)
        save_own_media_relations(rows)


def save_dashboard_articles(articles: list[dict], *, report_date: str, window: dict, metrics: dict | None = None) -> None:
    """Persist analyzed articles without creating a report run."""
    if not is_enabled() or not articles:
        return
    archive_payload = {
        "date": report_date,
        "window": window,
        "metrics": metrics or {},
    }
    apply_classification_feedback_to_articles(articles)
    rows = [normalize_article(article, archive_payload) for article in articles]
    if rows:
        save_news_article_rows(rows)
        save_own_media_relations(rows)


def save_risk_response_drafts(rows: list[dict]) -> None:
    """Persist AI-generated risk response drafts for dashboard review."""
    if not is_enabled() or not rows:
        return
    payload = []
    for row in rows:
        article = row.get("article") if isinstance(row.get("article"), dict) else {}
        article_key = str(row.get("article_hash") or "").strip()
        if not article_key and article:
            article_key = article_hash(article)
        title = str(row.get("title") or article.get("title") or "").strip()
        draft = str(row.get("draft") or "").strip()
        draft_type = str(row.get("draft_type") or "").strip()
        if not article_key or not title or not draft or draft_type not in {"press", "internal"}:
            continue
        payload.append(
            {
                "article_hash": article_key,
                "draft_type": draft_type,
                "title": title,
                "link": str(row.get("link") or article.get("link") or "").strip(),
                "source": str(row.get("source") or article.get("source") or "").strip(),
                "tone": str(row.get("tone") or article.get("_tone") or article.get("tone") or "negative").strip() or "negative",
                "risk_level": str(row.get("risk_level") or article.get("risk_level") or "MEDIUM").strip() or "MEDIUM",
                "issue": str(row.get("issue") or "").strip(),
                "draft": draft,
                "status": str(row.get("status") or "draft").strip() or "draft",
                "model": str(row.get("model") or "").strip(),
                "context": row.get("context") if isinstance(row.get("context"), dict) else {},
                "created_by": str(row.get("created_by") or "negative_watch").strip() or "negative_watch",
            }
        )
    if not payload:
        return
    request(
        "POST",
        "risk_response_drafts?on_conflict=article_hash,draft_type",
        data=json.dumps([{column: row.get(column) for column in RISK_RESPONSE_DRAFT_COLUMNS} for row in payload], ensure_ascii=False),
        headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
    )


def save_ga_competitor_intel(
    *,
    companies: list[dict] | None = None,
    disclosure_metrics: list[dict] | None = None,
    revenue_metrics: list[dict] | None = None,
    market_metrics: list[dict] | None = None,
    collect_run: dict | None = None,
) -> None:
    """Persist GA competitor disclosure and revenue metrics."""
    if not is_enabled():
        return

    if companies:
        rows = [{column: row.get(column) for column in GA_COMPANY_COLUMNS} for row in companies if row.get("name")]
        if rows:
            request(
                "POST",
                "ga_companies?on_conflict=name",
                data=json.dumps(rows, ensure_ascii=False),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )

    if market_metrics:
        rows = [{column: row.get(column) for column in GA_MARKET_COLUMNS} for row in market_metrics if row.get("stand_mm")]
        if rows:
            request(
                "POST",
                "ga_market_metrics?on_conflict=stand_mm",
                data=json.dumps(rows, ensure_ascii=False),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )

    if disclosure_metrics:
        rows = [
            {column: row.get(column) for column in GA_DISCLOSURE_COLUMNS}
            for row in disclosure_metrics
            if row.get("company_name") and row.get("stand_mm")
        ]
        if rows:
            request(
                "POST",
                "ga_disclosure_metrics?on_conflict=company_name,stand_mm",
                data=json.dumps(rows, ensure_ascii=False),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )

    if revenue_metrics:
        rows = [
            {column: row.get(column) for column in GA_REVENUE_COLUMNS if column in row and row.get(column) is not None}
            for row in revenue_metrics
            if row.get("company_name") and row.get("period_key")
        ]
        if rows:
            request(
                "POST",
                "ga_revenue_metrics?on_conflict=company_name,period_key",
                data=json.dumps(rows, ensure_ascii=False),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )

    if collect_run:
        row = {column: collect_run.get(column) for column in GA_COLLECT_RUN_COLUMNS}
        if row.get("run_key"):
            request(
                "POST",
                "ga_collect_runs?on_conflict=run_key",
                data=json.dumps([row], ensure_ascii=False),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )


def notification_dedupe_key(message_type: str, title: str, status: str = "success", *, channel: str = "") -> str:
    clean_type = re.sub(r"\s+", " ", str(message_type or "").strip())
    clean_title = re.sub(r"\s+", " ", str(title or "").strip())
    clean_channel = re.sub(r"\s+", " ", str(channel or "").strip().lower())
    prefix = f"{clean_channel}:" if clean_channel and clean_channel != "kakao" else ""
    if not clean_type or not clean_title:
        return ""
    if str(status or "").lower() != "success":
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
        digest = hashlib.sha256(f"{clean_type}:{clean_title}:{status}:{stamp}".encode("utf-8")).hexdigest()[:12]
        return f"{prefix}{clean_type}:{clean_title}:{status}:{digest}"
    return f"{prefix}{clean_type}:{clean_title}"


def notification_dedupe_key_exists(dedupe_key: str, *, channel: str | None = None) -> bool:
    if not is_enabled() or not dedupe_key:
        return False
    try:
        channel_filter = f"&channel=eq.{quote(str(channel), safe='')}" if channel else ""
        rows = request(
            "GET",
            "notification_sends?select=id"
            f"&dedupe_key=eq.{quote(dedupe_key, safe='')}"
            f"{channel_filter}"
            "&limit=1",
        ).json()
        return bool(rows)
    except Exception:
        return False


def notification_already_sent(
    message_type: str,
    title: str,
    status: str = "success",
    *,
    strict: bool = False,
    channel: str | None = None,
) -> bool:
    """Return True when the same notification title already has a successful send log."""
    if not is_enabled() or not message_type or not title:
        return False
    dedupe_key = notification_dedupe_key(message_type, title, status, channel=channel or "")
    # Telegram reserves its final key before posting. Pending is not a receipt.
    if channel != "telegram" and dedupe_key and notification_dedupe_key_exists(dedupe_key, channel=channel):
        return True
    channel_filter = f"&channel=eq.{quote(str(channel), safe='')}" if channel else ""
    query = (
        "notification_sends?select=id"
        f"&message_type=eq.{quote(message_type, safe='')}"
        f"&title=eq.{quote(title, safe='')}"
        f"&status=eq.{quote(status, safe='')}"
        f"{channel_filter}"
        "&limit=1"
    )
    try:
        rows = request("GET", query).json()
        return bool(rows)
    except Exception as error:
        print(f"Supabase notification duplicate check skipped: {error}")
        if strict:
            raise
        return False


def negative_alert_link_already_sent(link: str, *, channel: str = "slack") -> bool:
    """A restored headline must not resend a successful alert for the same URL."""
    if not is_enabled() or not re.match(r"https?://", link or ""):
        return False
    encoded_link = urlencode({"article_link": link})
    if channel == "telegram":
        return bool(request("GET", "notification_sends?select=id&channel=eq.telegram"
                            "&message_type=eq.negative_alert&status=eq.success"
                            f"&link_url=eq.{quote(link, safe='')}&limit=1").json())
    query = (
        "notification_sends?select=link_url"
        "&message_type=eq.negative_alert&status=eq.success"
        f"&channel=eq.{quote(channel, safe='')}"
        f"&link_url=like.{quote('*' + encoded_link + '*', safe='')}"
        "&order=id.desc&limit=100"
    )
    rows = request("GET", query).json()
    return any(link in parse_qs(urlparse(str(row.get("link_url") or "")).query).get("article_link", [])
               for row in rows if isinstance(row, dict))


def telegram_coverage_rows(scanned_at: str) -> list[dict]:
    stamp = datetime.fromisoformat(scanned_at).astimezone(KST)
    start = (stamp - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
    path = (
        "news_articles?select=articleHash:article_hash,title,source,link,pub_date,articleAliases:raw->articleAliases"
        "&raw->>_duplicate_of=is.null&tone=neq.exclude&or=(category.eq.own,own_mentioned.eq.true)"
        f"&pub_date=gte.{quote(start.isoformat())}&pub_date=lte.{quote(stamp.isoformat())}"
        "&order=pub_date.desc,article_hash.asc&limit=1000"
    )
    return request("GET", path, timeout=(2, 3)).json()


def recent_telegram_alerts() -> list[dict]:
    """A single lookup for retries and corrected headlines in the watch window."""
    since = datetime.now(timezone.utc) - timedelta(days=1)
    return request(
        "GET",
        "notification_sends?select=dedupe_key,link_url,status,error"
        "&channel=eq.telegram&message_type=eq.negative_alert"
        f"&sent_at=gte.{quote(since.isoformat(), safe='')}&order=sent_at.desc&limit=500",
    ).json()


def claim_telegram_alert(key: str, title: str, body: str, link: str, *, retry: bool,
                         message_type: str = "negative_alert") -> bool:
    """Reserve before calling Telegram. Never reclaim a possibly delivered message."""
    row = {
        "sent_at": datetime.now(timezone.utc).isoformat(), "channel": "telegram",
        "message_type": message_type, "dedupe_key": key, "title": title,
        "body": body, "link_url": link, "status": "pending", "error": "",
    }
    if retry:
        method = "PATCH"
        path = ("notification_sends?channel=eq.telegram&status=eq.failed&error=like.retry:*"
                f"&message_type=eq.{quote(message_type, safe='')}"
                f"&dedupe_key=eq.{quote(key, safe='')}")
        prefer = "return=representation"
    else:
        method = "POST"
        path = "notification_sends?on_conflict=dedupe_key"
        prefer = "resolution=ignore-duplicates,return=representation"
    claimed = request(method, path + "&select=dedupe_key", data=json.dumps(row, ensure_ascii=False),
                      headers={"Prefer": prefer}).json()
    return any(item.get("dedupe_key") == key for item in claimed)


TELEGRAM_ATTEMPT_HISTORY = 20


def _telegram_attempts(key: str) -> list[dict]:
    """Earlier attempts for one reservation. History is best effort and never blocks delivery."""
    try:
        rows = request("GET", "notification_sends?channel=eq.telegram"
                       f"&dedupe_key=eq.{quote(key, safe='')}&select=provider_response&limit=1").json()
        history = ((rows[0].get("provider_response") or {}) if rows else {}).get("attempts") or []
        return [item for item in history if isinstance(item, dict)][-TELEGRAM_ATTEMPT_HISTORY:]
    except Exception:
        return []


def complete_telegram_alert(key: str, status: str, error: str = "") -> None:
    now = datetime.now(timezone.utc).isoformat()
    # Keep every outcome: a later success must not erase why the first attempt failed.
    attempts = [*_telegram_attempts(key), {"at": now, "status": status, "error": error}][-TELEGRAM_ATTEMPT_HISTORY:]
    updated = request(
        "PATCH",
        "notification_sends?channel=eq.telegram&status=eq.pending"
        f"&dedupe_key=eq.{quote(key, safe='')}&select=dedupe_key",
        data=json.dumps({"status": status, "error": error, "sent_at": now,
                         "provider_response": {"attempts": attempts}}, ensure_ascii=False),
        headers={"Prefer": "return=representation"},
    ).json()
    if not updated:
        raise RuntimeError("Telegram alert reservation not found")


def release_held_telegram_alert(key: str, *, operator: str, stale_minutes: int = 10) -> bool:
    """After an operator confirms the message never arrived, allow exactly one new delivery attempt.

    Only an unconfirmed result, or a reservation left pending by a crashed run, is released.
    A confirmed success is never touched, and the operator and time are kept in the history.
    """
    now = datetime.now(timezone.utc)
    stale = (now - timedelta(minutes=stale_minutes)).isoformat()
    released = False
    for condition in ("status=eq.unknown", f"status=eq.pending&sent_at=lt.{quote(stale, safe='')}"):
        attempts = [*_telegram_attempts(key), {"at": now.isoformat(), "status": "released",
                                               "error": "operator_confirmed_missing", "operator": operator[:80]}]
        rows = request(
            "PATCH",
            f"notification_sends?channel=eq.telegram&{condition}&dedupe_key=eq.{quote(key, safe='')}&select=dedupe_key",
            data=json.dumps({"status": "failed", "error": "retry:operator_confirmed_missing",
                             "provider_response": {"attempts": attempts[-TELEGRAM_ATTEMPT_HISTORY:]}}, ensure_ascii=False),
            headers={"Prefer": "return=representation"},
        ).json()
        released = released or bool(rows)
    return released


def repair_daily_notification_links(base_url: str = "https://incarmarketing.github.io/news-monitor/") -> int:
    """Point legacy daily notification rows at their stable report HTML files."""
    if not is_enabled():
        return 0
    rows = load_dashboard_notifications(limit=200)
    fixed = 0
    for row in rows:
        if str(row.get("status") or "").lower() != "success":
            continue
        if "daily" not in str(row.get("message_type") or row.get("type") or ""):
            continue
        date_slot = daily_notification_date_slot(row)
        if not date_slot:
            continue
        date_value, slot = date_slot
        expected_url = stable_daily_report_url(base_url, date_value, slot)
        current_link = str(row.get("link_url") or "")
        title = str(row.get("title") or "")
        update: dict[str, str] = {}
        if current_link != expected_url:
            update["link_url"] = expected_url
        if not re.search(r"(20\d{2}-\d{2}-\d{2})\s+\d{2}", title):
            update["title"] = re.sub(r"(20\d{2}-\d{2}-\d{2})", rf"\1 {slot}", title, count=1)
        if not update:
            continue
        try:
            request(
                "PATCH",
                f"notification_sends?id=eq.{quote(str(row.get('id')), safe='')}",
                data=json.dumps(update, ensure_ascii=False),
            )
            fixed += 1
        except Exception as error:
            print(f"Supabase notification link repair skipped for {row.get('id')}: {error}")
    return fixed


def daily_notification_date_slot(row: dict) -> tuple[str, str] | None:
    title = str(row.get("title") or "")
    link = str(row.get("link_url") or "")
    match = re.search(r"(20\d{2}-\d{2}-\d{2})\s+(\d{2})", title)
    if match:
        return match.group(1), match.group(2)
    date_match = re.search(r"(20\d{2}-\d{2}-\d{2})", title)
    date_value = date_match.group(1) if date_match else ""
    if not date_value:
        return None
    slot = infer_notification_slot(row, link)
    return (date_value, slot) if slot else None


def infer_notification_slot(row: dict, link: str) -> str:
    parsed = urlparse(link)
    query = parse_qs(parsed.query)
    version = (query.get("v") or [""])[0]
    if re.match(r"^\d{12,14}$", version):
        hour = int(version[8:10])
    else:
        sent_at = str(row.get("sent_at") or row.get("created_at") or "")
        try:
            hour = datetime.fromisoformat(sent_at.replace("Z", "+00:00")).astimezone(KST).hour
        except ValueError:
            return ""
    if 5 <= hour <= 10:
        return "08"
    if 11 <= hour <= 15:
        return "13"
    return "18"


def stable_daily_report_url(base_url: str, date_value: str, slot: str) -> str:
    clean = (base_url or "https://incarmarketing.github.io/news-monitor/").split("?", 1)[0]
    if clean.endswith(".html"):
        clean = clean.rsplit("/", 1)[0] + "/"
    if not clean.endswith("/"):
        clean += "/"
    return f"{clean}reports/daily/{date_value}-{str(slot).zfill(2)}.html"


def save_negative_watch_run(
    *,
    run_key: str,
    scanned_at: str,
    minutes_back: int,
    scanned_count: int,
    negative_count: int,
    new_negative_count: int,
    status: str,
    message: str = "",
) -> None:
    if not is_enabled():
        if _watch_db_required():
            raise SupabaseConfigError("Watch database unavailable")
        return
    row = {
        "run_key": run_key,
        "scanned_at": scanned_at,
        "minutes_back": minutes_back,
        "scanned_count": scanned_count,
        "negative_count": negative_count,
        "new_negative_count": new_negative_count,
        "status": status,
        "message": message,
    }
    request(
        "POST",
        "negative_watch_runs?on_conflict=run_key",
        data=json.dumps([{key: row.get(key) for key in NEGATIVE_WATCH_COLUMNS}], ensure_ascii=False),
    )


def _watch_db_required() -> bool:
    return os.getenv("NEGATIVE_WATCH_REQUIRE_DB_LOG", "").lower() in {"1", "true", "yes", "y"}


def _watch_rows(query: str) -> list[dict]:
    """Retry a transient read once. An unavailable database is not an empty feed."""
    if not is_enabled():
        if _watch_db_required():
            raise SupabaseConfigError("Watch database unavailable")
        return []
    for attempt in range(2):
        try:
            rows = request("GET", query, timeout=(4, 12)).json()
            if not isinstance(rows, list):
                raise ValueError("Invalid watch query response")
            return rows
        except requests.RequestException as exc:
            if attempt or (exc.response is not None and exc.response.status_code not in {408, 429, 500, 502, 503, 504}):
                raise
            time.sleep(1)


def load_latest_negative_watch_run() -> dict | None:
    rows = _watch_rows(
        "negative_watch_runs?select=scanned_at,status&status=in.(success,alert_sent)"
        "&order=scanned_at.desc,created_at.desc&limit=1",
    )
    return rows[0] if rows else None


def load_daily_observations(start: datetime, end: datetime) -> list[dict]:
    """Read first sightings from monitoring that may no longer appear in a search page."""
    if not is_enabled():
        return []
    since = quote(start.isoformat(), safe="")
    until = quote(end.isoformat(), safe="")
    fields = ("title,link,source,keyword,description:raw->>description,pub_date,source_published_at,discovered_at,"
              "portal:raw->>portal,_original_url:raw->>_original_url,"
              "keyword_category:raw->>keyword_category,storage_policy:raw->>storage_policy,"
              "articleAliases:raw->articleAliases")
    return request("GET", f"news_articles?select={fields}&report_slot=in.(watch,live)"
                   f"&pub_date=gte.{since}&pub_date=lt.{until}&discovered_at=gte.{since}&discovered_at=lt.{until}"
                   "&raw->>_duplicate_of=is.null&tone=neq.exclude&order=discovered_at.desc,id.desc&limit=1000",
                   timeout=(2, 4)).json()


def load_recent_negative_articles(minutes_back: int, limit: int = 20) -> list[dict]:
    """Load contract-approved negative alerts recently inserted into the shared DB.

    This catches articles discovered by scheduled reports even when the portal
    RSS published time is older than the watcher's short polling window.  The
    alert eligibility flag is the authoritative boundary: category/tone alone
    may contain legacy or intermediate classifications that must never alert.
    """
    since = (datetime.now(timezone.utc) - timedelta(minutes=max(1, minutes_back))).isoformat()
    query = (
        "news_articles?"
        "select=article_hash,alert_identity,report_date,report_slot,window_label,risk_level,title,link,source,"
        "keyword,summary,discovered_at,pub_date,source_published_at,pub_date_raw,score,category,tone,own_mentioned,negative_target,"
        "classification_evidence,classification_reason,classification_confidence,classification_provider,"
        "classification_ruleset_version,document_type,own_role,risk_event_type,alert_eligible,"
        "classification_decision_path,cluster_size,status,created_at,raw"
        "&alert_eligible=eq.true"
        "&raw->>_duplicate_of=is.null"
        "&category=eq.own"
        "&tone=eq.negative"
        f"&created_at=gte.{quote(since, safe='')}"
        "&order=created_at.desc,id.desc"
        f"&limit={limit}"
    )
    rows = []
    for offset in range(0, 2000, limit):
        page = _watch_rows(f"{query}&offset={offset}")
        rows.extend(page)
        if len(page) < limit:
            return rows
    raise RuntimeError("Watch candidate page limit reached")


def load_publisher_history(articles: list[dict], since: datetime) -> list[dict]:
    """Check unresolved RSS titles in batches, without fetching article bodies."""
    if not articles or not is_enabled():
        return []
    keys = sorted({article_alert_identity(row) for row in articles} - {""})
    history = []
    try:
        for offset in range(0, len(keys), 8):
            encoded = quote(",".join(keys[offset:offset + 8]), safe=",")
            rows = request("GET", "news_articles?select=source,title,link,pub_date,source_published_at,discovered_at"
                           f"&alert_identity=in.({encoded})&pub_date=gte.{quote(since.isoformat(), safe='')}"
                           "&raw->>_duplicate_of=is.null&limit=100", timeout=(2, 4)).json()
            if not isinstance(rows, list) or len(rows) >= 100:
                # A partial history cannot establish a unique original.
                return []
            history.extend(rows)
    except (requests.RequestException, ValueError) as exc:
        print(f"Publisher history unavailable ({type(exc).__name__}); keeping unresolved articles.")
        return []
    return history


def load_article_observation_index(articles: list[dict], chunk_size: int = 40) -> dict[str, dict]:
    """Load the earliest stored observation for each stable title identity."""
    if not articles:
        return {}
    identities = sorted(
        {
            identity
            for article in articles
            if (identity := article_alert_identity(article))
        }
    )
    if not identities:
        return {}

    index: dict[str, dict] = {}
    try:
        for offset in range(0, len(identities), max(1, chunk_size)):
            batch = identities[offset : offset + max(1, chunk_size)]
            encoded = quote(",".join(batch), safe=",")
            rows = _watch_rows(
                "news_articles?"
                "select=alert_identity,discovered_at,created_at,pub_date,source_published_at,title,link"
                f"&alert_identity=in.({encoded})"
                "&order=discovered_at.asc"
                f"&limit={max(100, len(batch) * 10)}"
            )
            for row in rows:
                identity = str(row.get("alert_identity") or "")
                if identity and identity not in index:
                    index[identity] = row
    except Exception as error:
        if _watch_db_required():
            raise
        print(f"Supabase article observation lookup skipped: {error}")
        return {}
    return index


def load_own_headlines(since: datetime) -> list[dict]:
    """Headline, outlet and publication time of the company stories collected since then."""
    stamp = quote(since.astimezone(timezone.utc).isoformat(), safe="")
    return _watch_rows(
        "news_articles?select=title,link,source,pub_date,source_published_at&category=eq.own"
        f"&raw->>_duplicate_of=is.null&created_at=gte.{stamp}&order=created_at.desc&limit=1000"
    )


def article_risk_level(article: dict, metrics: dict | None = None) -> str:
    """Return the direct company-risk level for a single article."""
    category = article.get("_category") or article.get("category") or "other"
    tone = article.get("_tone") or article.get("tone") or "neutral"
    if category != "own" or tone != "negative":
        return "LOW"

    source = (metrics or {}).get("risk_level") or article.get("risk_level") or "MEDIUM"
    risk = str(source).upper()
    return risk if risk in {"MEDIUM", "HIGH"} else "MEDIUM"


def normalize_article(article: dict, archive_payload: dict) -> dict:
    if article_body.verified_body(article):
        decision = analyzer.deterministic_risk.classify(article)
        evidence = decision.get("evidence") or next(
            (s for s in analyzer.deterministic_risk.source_sentences(article)
             if analyzer.deterministic_risk.OWN_PATTERN.search(s)), "")
        proof = article_body.source_evidence_scope(article, evidence)
        if not proof:
            body_decision = analyzer.deterministic_risk.classify({"body":article.get("body") or article.get("content")})
            proof = article_body.source_evidence_scope(article, body_decision.get("evidence"))
        article.pop("_source_evidence_scope", None)
        if proof:
            article["_source_evidence_scope"] = proof
    window = archive_payload.get("window", {})
    metrics = archive_payload.get("metrics", {})
    context = normalized_article_context(article)
    identity_article = publisher_identity.normalize_article(article)
    discovered_at = article.get("discovered_at") or article.get("_discovered_at")
    row = {
        "article_hash": article_hash(article),
        "alert_identity": article_alert_identity(article),
        "report_date": archive_payload.get("date"),
        "report_slot": window.get("slot", ""),
        "window_label": window.get("label", ""),
        "window_start": window.get("start"),
        "window_end": window.get("end"),
        "risk_level": article_risk_level(article, metrics),
        "title": article.get("title", ""),
        "link": article.get("link", ""),
        "source": identity_article["source"],
        "keyword": article.get("keyword", ""),
        "summary": article.get("_summary", "") or analyzer.build_quality_summary(article),
        "pub_date": parse_pub_date(article.get("pub_date", "")),
        "source_published_at": parse_pub_date(article.get("_original_pub_date", "")),
        "pub_date_raw": article.get("pub_date", ""),
        "score": article.get("_score", 0),
        "category": article.get("_category", "other"),
        "tone": article.get("_tone", "neutral"),
        "own_mentioned": context.get("own_mentioned"),
        "negative_target": context.get("negative_target", ""),
        "classification_evidence": context.get("evidence", ""),
        "classification_reason": context.get("reason", ""),
        "classification_confidence": context.get("confidence", 0),
        "classification_provider": context.get("provider", ""),
        "classification_ruleset_version": context.get("classification_ruleset_version", ""),
        "document_type": context.get("document_type", "other"),
        "own_role": context.get("own_role", "absent"),
        "risk_event_type": context.get("risk_event_type", "none"),
        "alert_eligible": context.get("alert_eligible", False),
        "classification_decision_path": context.get("classification_decision_path", {}),
        "clipping_recommended": context.get("clipping_recommended", False),
        "clipping_reason": context.get("clipping_reason", ""),
        "cluster_size": article.get("_cluster_size", 1),
        "raw": storage_safe_article(identity_article),
    }
    normalized = {key: row.get(key) for key in ARTICLE_COLUMNS if key != "discovered_at"}
    if discovered_at:
        normalized["discovered_at"] = discovered_at
    return normalized


def storage_safe_article(article: dict) -> dict:
    """Remove publisher text when a source is configured for metadata-only storage."""
    raw = dict(article)
    if str(article.get("storage_policy") or "").strip() != "metadata_only":
        return raw
    text_fields = (
        "body",
        "content",
        "description",
        "summary",
        "article_text",
        "full_text",
        "html",
    )
    for field in text_fields:
        raw.pop(field, None)
    if isinstance(raw.get("raw"), dict):
        raw["raw"] = {key: value for key, value in raw["raw"].items() if key not in text_fields}
    raw["storage_policy"] = "metadata_only"
    return raw


def normalized_article_context(article: dict) -> dict:
    context = article.get("_ai_context") if isinstance(article.get("_ai_context"), dict) else {}
    if not context and isinstance(article.get("ai_context"), dict):
        context = article.get("ai_context")
    own_mentioned = analyzer.is_own_article(article)
    negative_target = str(context.get("negative_target") or "none").strip() or "none"
    if not own_mentioned and negative_target == "own":
        negative_target = "none"
    contract = analyzer.build_classification_contract(
        article,
        {
            **context,
            "category": context.get("category") or article.get("_category") or article.get("category") or "other",
            "tone": context.get("tone") or article.get("_tone") or article.get("tone") or "neutral",
            "own_mentioned": bool(own_mentioned),
            "negative_target": negative_target,
        },
    )
    if (not article.get("_feedback_applied") and (
            contract["classification_decision_path"].get("own_reference_type") == "credit_only"
            or contract["alert_eligible"]
            or analyzer.deterministic_risk.social_contribution_evidence(article))):
        context = analyzer.apply_classification_contract(article, {
            **context, "category": context.get("category") or article.get("_category") or article.get("category") or "other",
            "tone": context.get("tone") or article.get("_tone") or article.get("tone") or "neutral",
        })
        contract = analyzer.build_classification_contract(article, context)
        negative_target = context.get("negative_target") or "none"
    return {
        "own_mentioned": bool(own_mentioned),
        "negative_target": "none" if contract["classification_decision_path"].get("feedback_suppressed") else negative_target,
        "evidence": str(context.get("evidence") or "").strip(),
        "reason": str(context.get("reason") or "").strip(),
        "confidence": safe_float(context.get("confidence"), 0),
        "provider": str(context.get("provider") or "").strip(),
        "classification_ruleset_version": str(contract.get("classification_ruleset_version") or "").strip(),
        "document_type": str(contract.get("document_type") or "other"),
        "own_role": str(contract.get("own_role") or "absent"),
        "risk_event_type": str(contract.get("risk_event_type") or "none"),
        "alert_eligible": bool(contract.get("alert_eligible")),
        "classification_decision_path": contract.get("classification_decision_path") or {},
        "clipping_recommended": bool(context.get("clipping_recommended") or False),
        "clipping_reason": str(context.get("clipping_reason") or "").strip(),
    }


def safe_float(value: object, default: float = 0) -> float:
    try:
        number = float(value)
        return number if number == number else default
    except (TypeError, ValueError):
        return default


_ALIAS_FIELDS = (
    "article_hash,title,link,source,pub_date,source_published_at,report_date,discovered_at,stored_aliases:raw->articleAliases,"
    "category,tone,own_mentioned,negative_target,classification_evidence,classification_reason,classification_provider,"
    "classification_confidence,classification_ruleset_version,document_type,own_role,risk_event_type,alert_eligible,"
    "classification_decision_path,clipping_recommended,clipping_reason,risk_level,"
    "stored_context:raw->_ai_context,stored_feedback:raw->_feedback_applied,stored_source_scope:raw->_source_evidence_scope"
)


def _registered_portal_parents(rows: list[dict]) -> list[dict]:
    """A reindexed RSS item may now be days outside its original time slot."""
    hashes = sorted({article_hash(row) for row in rows if publisher_identity.is_portal(row.get("link"))})
    parents = set()
    for offset in range(0, len(hashes), 40):
        batch = ",".join(hashes[offset:offset + 40])
        marked = _watch_rows("news_articles?select=parent:raw->>_duplicate_of"
                             f"&article_hash=in.({batch})&raw->>_duplicate_of=not.is.null")
        parents.update(item["parent"] for item in marked if re.fullmatch("[a-f0-9]{64}", str(item.get("parent"))))
    result = []
    keys = sorted(parents)
    for offset in range(0, len(keys), 40):
        batch = ",".join(keys[offset:offset + 40])
        result.extend(_watch_rows(f"news_articles?select={_ALIAS_FIELDS}&article_hash=in.({batch})"
                                  "&raw->>_duplicate_of=is.null"))
    return result


def _inherit_reviewed_classification(updated: dict, raw: dict, original: dict) -> None:
    if (original.get("stored_feedback") is True
            or original.get("classification_ruleset_version") == analyzer.classification_ruleset_version()):
        # A short RSS copy cannot replace a reviewed publisher classification.
        for key in ARTICLE_COLUMNS:
            if key in original and key not in {"article_hash", "title", "link", "source", "pub_date", "report_date", "discovered_at"}:
                updated[key] = original[key]
        raw.update(_category=original.get("category"), category=original.get("category"),
                   _tone=original.get("tone"), tone=original.get("tone"))
        if original.get("stored_context"):
            raw["_ai_context"] = original["stored_context"]
        if original.get("stored_feedback") is True:
            raw["_feedback_applied"] = True
            updated.update(_feedback_applied=True, _category=original.get("category"), _tone=original.get("tone"))
        proof = original.get("stored_source_scope")
        if proof and article_body.verified_source_evidence({**updated, "_source_evidence_scope": proof}):
            raw["_source_evidence_scope"] = proof


def resolve_stored_article_aliases(rows: list[dict]) -> list[dict]:
    """Resolve both arrival orders without returning unrelated historical rows."""
    rows = [canonicalize_collected_article(row) for row in collapse_portal_article_aliases(rows)]
    if not is_enabled():
        return rows
    slots = {}
    for row in rows:
        stamp = publication_minute(row)
        source = publisher_identity.resolve_publisher(row)["name"]
        if stamp and row.get("link") and source != publisher_identity.UNKNOWN:
            key = source, stamp.astimezone(KST).date()
            before, after = alias_lookup_bounds(row, stamp)
            start, end = slots.get(key, (before, after))
            slots[key] = min(start, before), max(end, after)
    if not slots and not any(publisher_identity.is_portal(row.get("link")) for row in rows):
        return rows
    try:
        existing = []
        earliest = min((day for _, day in slots), default=datetime.now(KST).date()) - timedelta(days=1)
        ranges = sorted(slots.items())
        for offset in range(0, len(ranges), 12):
            filters = [
                (f"and(source.eq.{json.dumps(source, ensure_ascii=False)}"
                 f",pub_date.gte.{start.isoformat()}"
                 f",pub_date.lt.{(end + timedelta(minutes=1)).isoformat()})")
                for (source, _), (start, end) in ranges[offset:offset + 12]
            ]
            payload = _watch_rows(f"news_articles?select={_ALIAS_FIELDS}&report_date=gte.{earliest.isoformat()}"
                                  "&raw->>_duplicate_of=is.null&or=(" + quote(",".join(filters), safe="(),.:") + ")&limit=400")
            if len(payload) >= 400:
                raise ValueError("article_alias_lookup_limit_reached")
            existing.extend(payload)
        initial = portal_alias_targets([*existing, *rows], stored_count=len(existing))
        unresolved = [row for i, row in enumerate(rows, len(existing)) if i not in initial]
        existing.extend(_registered_portal_parents(unresolved))
        existing = collapse_publisher_copies(existing)
        by_link = {entry["link"]: entry for entry in existing}
        by_story = {key: entry for entry in existing if (key := publisher_story_id(entry.get("link")))}
        # A fresh original may have no aliases in its feed, even though its
        # previous stored version already owns receipts or manual feedback.
        combined = list(existing)
        for row in rows:
            stored = by_link.get(row.get("link"), {})
            if not stored and (parent := by_story.get(publisher_story_id(row.get("link")))):
                stored = parent
                aliases = article_link_aliases(row)
                aliases.append({"articleHash": article_hash(row), "link": row["link"]})
                # The headline alone cannot overrule a tone read from the text,
                # but a new negative finding must still reach the alert path.
                weaker = not has_story_text(row) and "negative" not in (row.get("tone"), row.get("_tone"))
                row = {**row, "link": parent["link"], "articleAliases": aliases,
                       "article_hash": parent["article_hash"]}
                if not TRUNCATED.search(parent.get("title") or "") and parent.get("title"):
                    row["title"] = parent["title"]
                if parent.get("stored_feedback") is True or weaker:
                    raw = dict(row.get("raw") or {})
                    _inherit_reviewed_classification(row, raw, parent)
                    row["raw"] = raw
            if stored.get("source_published_at"):
                stamp = stored["source_published_at"]
                row = {**row, "pub_date": stamp, "_original_pub_date": stamp, "source_published_at": stamp}
            if headline := cached_full_headline(row, stored):
                row = {**row, "title": headline}
            aliases = article_link_aliases(stored)
            if aliases:
                aliases.extend(a for a in article_link_aliases(row) if a not in aliases)
                row = {**row, "articleAliases": aliases}
            combined.append(row)
        targets = portal_alias_targets(combined, stored_count=len(existing))
        for copy, target in targets.items():
            if copy >= len(existing) or target < len(existing):
                continue
            old, original = combined[copy], combined[target]
            aliases = article_link_aliases(original)
            for alias in [*article_link_aliases(old), {"articleHash": old["article_hash"], "link": old["link"]}]:
                if alias not in aliases and alias["link"] != original["link"]:
                    aliases.append(alias)
            title = publisher_identity.display_headline(original)
            full = publisher_identity.display_headline(old)
            if TRUNCATED.search(title) and full.startswith(TRUNCATED.sub("", title).rstrip()) and not TRUNCATED.search(full):
                original = {**original, "title": full}
            combined[target] = {**original, "articleAliases": aliases}
        resolved = []
        for index in range(len(existing), len(combined)):
            row = combined[index]
            if index not in targets:
                resolved.append(row)
                continue
            original = combined[targets[index]]
            aliases = article_link_aliases(original)
            for alias in article_link_aliases(row):
                if alias not in aliases:
                    aliases.append(alias)
            alias = {"articleHash": row.get("article_hash") or article_hash(row), "link": row["link"]}
            if alias not in aliases:
                aliases.append(alias)
            title = publisher_identity.display_headline(original)
            full = publisher_identity.display_headline(row)
            if TRUNCATED.search(title) and full.startswith(TRUNCATED.sub("", title).rstrip()) and not TRUNCATED.search(full):
                title = full
            raw = dict(row.get("raw") or {})
            raw.update({"articleAliases": aliases, "_canonical_article_hash": original.get("article_hash") or article_hash(original)})
            updated = {**row, "link": original["link"], "title": title, "articleAliases": aliases, "_portal_link": row["link"]}
            if original.get("pub_date"):
                updated["pub_date"] = original["pub_date"]
            if original.get("source_published_at"):
                updated["_original_pub_date"] = updated["source_published_at"] = original["source_published_at"]
            _inherit_reviewed_classification(updated, raw, original)
            if original.get("discovered_at"):
                updated["discovered_at"] = original["discovered_at"]
            updated["raw"] = raw
            if "article_hash" in row:
                updated["article_hash"] = original.get("article_hash") or article_hash(original)
            resolved.append(updated)
        unique = {}
        for row in resolved:
            key = row.get("article_hash") or row.get("link") or row.get("title")
            previous = unique.get(key)
            if previous is None or previous.get("_portal_link") and not row.get("_portal_link"):
                unique[key] = row
            if previous is not None:
                aliases = article_link_aliases(previous)
                aliases.extend(a for a in article_link_aliases(row) if a not in aliases)
                unique[key] = {**unique[key], "articleAliases": aliases}
        return list(unique.values())
    except Exception as error:
        if _watch_db_required() and isinstance(error, requests.RequestException):
            raise
        print(f"Article alias lookup deferred; preserving collected articles: {error}")
        return rows


def save_news_article_rows(rows: list[dict]) -> None:
    """Persist articles without silently discarding classification metadata."""
    rows = [row for row in rows if not is_feed_post(row)]
    # Older archives must not overwrite a repaired full headline with a fragment.
    valid_rows = [row for row in rows if not row.get("title") or not is_fragment_title(row["title"])]
    if len(valid_rows) != len(rows):
        print(f"Supabase article persistence skipped fragment titles: {len(rows) - len(valid_rows)}")
    if not valid_rows:
        return
    rows = valid_rows
    rows = resolve_stored_article_aliases(rows)
    prepared = []
    for row in rows:
        if is_feed_post(row):
            continue
        saved = {key: value for key, value in row.items() if key in ARTICLE_COLUMNS}
        if row.get("articleAliases") or row.get("_portal_link"):
            raw = dict(row.get("raw") or {})
            if row.get("articleAliases"):
                raw["articleAliases"] = row["articleAliases"]
            if row.get("_portal_link"):
                raw["_portal_link"] = row["_portal_link"]
            saved["raw"] = raw
        prepared.append(saved)
    # PostgREST requires identical keys per batch. Omitted observation fields
    # must remain omitted, rather than overwriting stored first-seen times.
    batches = {}
    for row in prepared:
        batches.setdefault(tuple(sorted(row)), []).append(row)
    for batch in batches.values():
        try:
            _save_news_article_batch(batch)
        except requests.RequestException as error:
            transient = isinstance(error, (requests.Timeout, requests.ConnectionError)) or (
                error.response is not None and error.response.status_code in {408, 429, 500, 502, 503, 504}
            )
            if not transient or not all(
                row.get("report_slot") == "watch" and row.get("article_hash") and row.get("window_end")
                for row in batch
            ):
                raise
            print(f"Transient watch article write error ({type(error).__name__}); checking commit.")
            time.sleep(2)
            _recover_watch_batch(batch)


def _recover_watch_batch(batch: list[dict]) -> None:
    # A timeout can arrive after commit. Do not replay a confirmed or superseded write.
    fields = ("tone", "category", "alert_eligible", "risk_level")
    for offset in range(0, len(batch), 20):
        chunk = batch[offset:offset + 20]
        hashes = ",".join(quote(row["article_hash"], safe="") for row in chunk)
        response = request(
            "GET",
            f"news_articles?select=article_hash,window_end,{','.join(fields)}&article_hash=in.({hashes})",
            timeout=10,
        )
        stored = {row["article_hash"]: row for row in response.json()}
        missing = []
        for row in chunk:
            saved = stored.get(row["article_hash"], {})
            if saved.get("window_end"):
                previous = datetime.fromisoformat(saved["window_end"].replace("Z", "+00:00"))
                requested = datetime.fromisoformat(row["window_end"].replace("Z", "+00:00"))
                if previous > requested or (
                    previous == requested and all(saved.get(key) == row.get(key) for key in fields)
                ):
                    continue
            missing.append(row)
        if missing:
            _save_news_article_batch(missing)


def _save_news_article_batch(rows: list[dict]) -> None:
    try:
        request("POST", "news_articles?on_conflict=article_hash", data=json.dumps(rows, ensure_ascii=False))
    except requests.HTTPError as error:
        detail = str(error)
        compatibility_columns = {
            column
            for column in ("discovered_at", "alert_identity", "source_published_at")
            if column in detail
        }
        if not compatibility_columns or (error.response is not None and error.response.status_code != 400):
            raise

        compatible_rows = [
            {
                column: value
                for column, value in row.items()
                if column not in compatibility_columns
            }
            for row in rows
        ]
        print(
            "Supabase news_articles observation columns missing; retried without: "
            + ", ".join(sorted(compatibility_columns))
        )
        request(
            "POST",
            "news_articles?on_conflict=article_hash",
            data=json.dumps(compatible_rows, ensure_ascii=False),
        )


def save_own_media_relations(article_rows: list[dict]) -> None:
    """Ensure every outlet that has carried a company article has a media row."""
    own_sources = sorted(
        {
            str(row.get("source") or "").strip()
            for row in article_rows
            if row.get("own_mentioned") is True and is_manageable_media_source(row.get("source"))
        }
    )
    if not own_sources:
        return
    try:
        rows = [{
                "name": source,
                "status": "중립",
                "grade": "B",
                "owner": "",
                "contact_date": None,
                "memo": "당사 기사 게재 이력으로 자동 등록된 관리 대상",
                "hidden": False,
            } for source in own_sources]
        request("POST", "media_relations?on_conflict=name", data=json.dumps(rows, ensure_ascii=False),
                headers={"Prefer": "resolution=ignore-duplicates,return=minimal"})
    except Exception as error:
        print(f"Supabase media relation seed deferred: {error}")


def is_manageable_media_source(source: object) -> bool:
    name = str(source or "").strip()
    if not name or name == publisher_identity.UNKNOWN or not publisher_identity.valid_name(name):
        return False
    lower = name.lower()
    if name in MEDIA_RELATION_EXCLUDED_SOURCES or lower in MEDIA_RELATION_EXCLUDED_SOURCES:
        return False
    return not any(token in lower for token in ("google", "naver", "daum"))


def dashboard_history_version(before_date: str) -> tuple[int, str]:
    """Include hidden rows so changes to duplicate flags invalidate the snapshot too."""
    response = request(
        "GET", "news_articles?select=updated_at"
        f"&report_date=lt.{quote(before_date, safe='-')}&order=updated_at.desc&limit=1",
        headers={"Prefer": "count=exact"}, timeout=(2, 5),
    )
    count = response.headers.get("Content-Range", "").partition("/")[2]
    rows = response.json()
    if not count.isdecimal() or not rows or not rows[0].get("updated_at"):
        raise ValueError("Incomplete historical dashboard version")
    return int(count), rows[0]["updated_at"]


def load_dashboard_articles(
    limit: int = 50000,
    page_size: int = 1000,
    start_date: str = "",
    *,
    before_date: str = "",
) -> list[dict]:
    if not is_enabled():
        return []
    rows: list[dict] = []

    def load_pages(select_fields: str) -> list[dict]:
        loaded: list[dict] = []
        date_filter = f"&report_date=gte.{quote(start_date, safe='-')}" if start_date else ""
        if before_date:
            date_filter += f"&report_date=lt.{quote(before_date, safe='-')}"
        select = (
            f"news_articles?select={select_fields}"
            f"{date_filter}&raw->>_duplicate_of=is.null&order=report_date.desc,score.desc,article_hash.asc"
        )
        for offset in range(0, limit, page_size):
            response = request("GET", f"{select}&limit={page_size}&offset={offset}")
            page = response.json()
            if not isinstance(page, list):
                raise ValueError("Invalid dashboard article page")
            if not page:
                break
            loaded.extend(page)
            if len(page) < page_size:
                break
        return loaded

    base_fields = (
        "article_hash,report_date,report_slot,window_label,risk_level,title,link,source,"
        "keyword,summary,pub_date,pub_date_raw,score,category,tone,own_mentioned,"
        "negative_target,classification_evidence,classification_reason,cluster_size,status,"
        "review_decision:classification_decision_path->>decision"
    )
    try:
        rows = load_pages(f"{base_fields},discovered_at,articleAliases:raw->articleAliases")
    except requests.HTTPError as error:
        detail = str(error)
        if "discovered_at" not in detail:
            raise
        print("Supabase news_articles discovered_at column missing; dashboard article load retried without it.")
        rows = load_pages(f"{base_fields},articleAliases:raw->articleAliases")
    if rows and not before_date:
        save_own_media_relations(rows)
    return rows


def load_dashboard_report_runs(limit: int = 1000) -> list[dict]:
    if not is_enabled():
        return []
    response = request(
        "GET",
        (
            "report_runs?"
            "select=run_key,report_date,report_slot,timestamp,window_label,window_start,window_end,risk_level,metrics"
            f"&order=report_date.desc,report_slot.desc&limit={limit}"
        ),
    )
    return response.json()


def load_article_consistency_overrides() -> list[dict]:
    """Load reviewed identities and classifications once per static publication."""
    if not is_enabled():
        return []
    fields = (
        "article_hash,title,link,source,category,tone,own_mentioned,negative_target,"
        "classification_evidence,classification_reason,classification_provider,"
        "classification_ruleset_version,document_type,own_role,risk_event_type,alert_eligible,"
        "review_decision:classification_decision_path->>decision,"
        "articleAliases:raw->articleAliases,_source_evidence_scope:raw->_source_evidence_scope,"
        "_feedback_applied:raw->_feedback_applied"
    )
    rows = []
    for offset in range(0, 5000, 500):
        page = request("GET", f"news_articles?select={fields}&raw->>_duplicate_of=is.null"
                       "&or=(raw->articleAliases.not.is.null,classification_ruleset_version.like.classification-contract-v9*,"
                       "raw->>_feedback_applied.eq.true,and(category.eq.own,tone.eq.negative))"
                       f"&order=id.asc&limit=500&offset={offset}").json()
        if not isinstance(page, list):
            raise ValueError("invalid_article_consistency_overrides")
        rows.extend(page)
        if len(page) < 500:
            return rows
    raise ValueError("article_consistency_override_limit_reached")


def load_report_run_archives(limit: int = 120) -> list[dict]:
    if not is_enabled():
        return []
    response = request(
        "GET",
        (
            "report_runs?"
            "select=run_key,report_date,report_slot,timestamp,window_label,window_start,window_end,risk_level,metrics,briefing"
            f"&order=report_date.desc,report_slot.desc&limit={limit}"
        ),
    )
    return response.json()


def load_articles_for_report_slot(report_date: str, report_slot: str, limit: int = 5000) -> list[dict]:
    if not is_enabled() or not report_date or not report_slot:
        return []
    base_fields = (
        "article_hash,report_date,report_slot,window_label,risk_level,title,link,source,"
        "keyword,summary,pub_date,pub_date_raw,source_published_at,score,category,tone,cluster_size,status,"
        "_late_publication:raw->>_late_publication,_repost_of:raw->_repost_of"
    )

    def fetch(select_fields: str) -> list[dict]:
        response = request(
            "GET",
            (
                "news_articles?"
                f"select={select_fields}"
                f"&report_date=eq.{quote(report_date, safe='')}"
                f"&report_slot=eq.{quote(str(report_slot).zfill(2), safe='')}"
                "&raw->>_duplicate_of=is.null"
                f"&order=score.desc&limit={limit}"
            ),
        )
        return response.json()

    try:
        return collapse_portal_article_aliases(fetch(f"{base_fields},discovered_at"))
    except requests.HTTPError as error:
        if "discovered_at" not in str(error):
            raise
        return collapse_portal_article_aliases(fetch(base_fields))


def load_dashboard_notifications(limit: int = 80) -> list[dict]:
    if not is_enabled():
        return []
    response = request(
        "GET",
        (
            "notification_sends?"
            "select=id,sent_at,channel,message_type,dedupe_key,title,body,link_url,status,error,created_at"
            f"&order=sent_at.desc&limit={limit}"
        ),
    )
    return response.json()


def load_dashboard_watch_runs(limit: int = 20) -> list[dict]:
    if not is_enabled():
        return []
    response = request(
        "GET",
        (
            "negative_watch_runs?"
            "select=run_key,scanned_at,minutes_back,scanned_count,negative_count,new_negative_count,status,message"
            f"&order=scanned_at.desc&limit={limit}"
        ),
    )
    return response.json()


def load_dashboard_job_runs(limit: int = 200) -> list[dict]:
    if not is_enabled():
        return []
    response = request(
        "GET",
        (
            "job_runs?"
            "select=run_key,job_type,report_date,report_slot,workflow,status,started_at,finished_at,last_seen_at,error,details,created_at,updated_at"
            "&job_type=in.(daily_report,period_report,weekly_report,monthly_report)"
            f"&order=started_at.desc,created_at.desc&limit={limit}"
        ),
    )
    return response.json()


def load_dashboard_scraps(limit: int = 100) -> list[dict]:
    if not is_enabled():
        return []
    response = request(
        "GET",
        (
            "article_scraps?"
            "select=article_hash,article_snapshot,created_at"
            f"&order=created_at.desc&limit={limit}"
        ),
    )
    return response.json()


def load_monitor_keyword_rows() -> list[dict]:
    if not is_enabled():
        return []
    try:
        response = request(
            "GET",
            (
                "monitor_keywords?"
                "select=keyword,category,subcategory,entity_type,enabled,is_search_keyword,require_article_mention,match_target,match_mode,context_terms,exclude_terms,default_tone,analysis_excluded,priority,memo"
                "&enabled=eq.true&order=category.asc,priority.asc,created_at.asc"
            ),
        )
    except requests.HTTPError as error:
        status = getattr(error.response, "status_code", None)
        if status not in {400, 404}:
            raise
        response = request(
            "GET",
            "monitor_keywords?select=keyword,category,enabled&enabled=eq.true&order=category.asc,created_at.asc",
        )
    rows = []
    for row in response.json():
        keyword = str(row.get("keyword") or "").strip()
        if not keyword:
            continue
        rows.append(
            {
                "keyword": keyword,
                "category": row.get("category") or "other",
                "subcategory": row.get("subcategory") or "",
                "entity_type": str(row.get("entity_type") or "keyword").strip() or "keyword",
                "enabled": row.get("enabled", True) is not False,
                "is_search_keyword": row.get("is_search_keyword", True) is not False,
                "require_article_mention": row.get("require_article_mention", False) is True,
                "match_target": str(row.get("match_target") or "title_summary").strip() or "title_summary",
                "match_mode": str(row.get("match_mode") or "keyword").strip() or "keyword",
                "context_terms": row.get("context_terms") if isinstance(row.get("context_terms"), list) else [],
                "exclude_terms": row.get("exclude_terms") if isinstance(row.get("exclude_terms"), list) else [],
                "default_tone": str(row.get("default_tone") or "neutral").strip() or "neutral",
                "analysis_excluded": row.get("analysis_excluded", False) is True,
                "priority": row.get("priority") or 100,
                "memo": row.get("memo") or "",
            }
        )
    return rows


def load_press_alias_rows(limit: int = 1000) -> list[dict]:
    if not is_enabled():
        return []
    response = request(
        "GET",
        f"press_aliases?select=host,press_name&order=press_name.asc,host.asc&limit={limit}",
    )
    rows = []
    for row in response.json():
        host = str(row.get("host") or "").strip().lower()
        press_name = str(row.get("press_name") or "").strip()
        if not host or not press_name:
            continue
        rows.append({"host": host, "press_name": press_name})
    return rows


def load_media_relation_rows(limit: int = 1000) -> list[dict]:
    """Return media CRM rows for the static dashboard operations snapshot."""
    if not is_enabled():
        return []
    try:
        response = request(
            "GET",
            (
                "media_relations?"
                "select=name,url,status,grade,owner,contact_date,beat,lead_reporter,email,phone,memo,hidden"
                "&order=name.asc"
                f"&limit={limit}"
            ),
        )
    except Exception as error:
        print(f"Supabase media relation rows skipped: {error}")
        return []
    rows = response.json()
    if not isinstance(rows, list):
        return []
    return [row for row in rows if not row.get("hidden")]


def load_reporter_rows(limit: int = 500) -> list[dict]:
    """Return reporter CRM rows for the static dashboard operations snapshot."""
    if not is_enabled():
        return []
    try:
        response = request(
            "GET",
            (
                "reporters?"
                "select=id,name,media,beat,status,contact_date,email,phone,request,memo,updated_at"
                "&order=updated_at.desc"
                f"&limit={limit}"
            ),
        )
    except Exception as error:
        print(f"Supabase reporter rows skipped: {error}")
        return []
    rows = response.json()
    return rows if isinstance(rows, list) else []


def load_ad_spend_rows(limit: int = 500) -> list[dict]:
    """Return ad/sponsorship spend rows for the static dashboard operations snapshot."""
    if not is_enabled():
        return []
    try:
        response = request(
            "GET",
            (
                "ad_spends?"
                "select=id,media,spend_month,amount,spend_type,memo,updated_at"
                "&order=spend_month.desc,updated_at.desc"
                f"&limit={limit}"
            ),
        )
    except Exception as error:
        print(f"Supabase ad spend rows skipped: {error}")
        return []
    rows = response.json()
    return rows if isinstance(rows, list) else []


def load_monitor_context_rules() -> list[dict]:
    if not is_enabled():
        return []
    try:
        response = request(
            "GET",
            (
                  "monitor_context_rules?"
                  "select=rule_key,label,category,tone,trigger_terms,required_terms,exclude_terms,"
                  "trigger_mode,required_mode,priority,enabled,rule_group,rule_type,decision,"
                  "dashboard_visible,test_note"
                "&enabled=eq.true&order=priority.asc,rule_key.asc"
            ),
        )
    except requests.HTTPError as error:
        status = getattr(error.response, "status_code", None)
        if status in {400, 404}:
            return []
        raise
    rows = []
    for row in response.json():
        if not isinstance(row, dict):
            continue
        rows.append(
            {
                "rule_key": str(row.get("rule_key") or "").strip(),
                "label": str(row.get("label") or "").strip(),
                "category": row.get("category") or "other",
                "tone": row.get("tone") or "neutral",
                "trigger_terms": row.get("trigger_terms") if isinstance(row.get("trigger_terms"), list) else [],
                "required_terms": row.get("required_terms") if isinstance(row.get("required_terms"), list) else [],
                "exclude_terms": row.get("exclude_terms") if isinstance(row.get("exclude_terms"), list) else [],
                "trigger_mode": str(row.get("trigger_mode") or "any").strip().lower(),
                "required_mode": str(row.get("required_mode") or "any").strip().lower(),
                  "priority": row.get("priority") or 100,
                  "enabled": row.get("enabled", True) is not False,
                  "rule_group": str(row.get("rule_group") or "").strip(),
                  "rule_type": str(row.get("rule_type") or "classify").strip(),
                  "decision": str(row.get("decision") or "").strip(),
                  "dashboard_visible": row.get("dashboard_visible", True) is not False,
                  "test_note": str(row.get("test_note") or "").strip(),
              }
        )
    return rows


