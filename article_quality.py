"""Network-free checks for search results that are not article pages."""

import html
import re
from urllib.parse import unquote, urlparse

import publisher_identity


def is_feed_url(value: str) -> bool:
    """Match the destination route, never a feed referrer or an RSS article."""
    value = str(value or "")
    if "feed" not in value.lower() and "%" not in value:
        return False
    try:
        path = unquote(urlparse(value).path)
    except ValueError:
        return False
    return bool(re.match(r"^/+(?:ko/|en/)?feeds?(?:/|$)", path, re.I))


def is_kuki_portal(article: dict) -> bool:
    if publisher_identity.host_of(article.get("link")) not in {"news.google.com", "news.google.co.kr"}:
        return False
    source = article.get("source") or article.get("rss_source_name") or ""
    return (source == "쿠키뉴스" or publisher_identity.host_of(article.get("source_url")) in
            {"kukinews.com", "www.kukinews.com", "m.kukinews.com"}
            or str(article.get("title") or "").endswith(" - 쿠키뉴스"))


def is_feed_post(article: dict) -> bool:
    if article.get("status") == "excluded_feed":
        return True
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    link = article.get("link") or article.get("url") or raw.get("link") or ""
    if is_feed_url(link):
        return True
    target = (article.get("_original_url") or article.get("original_url") or article.get("originallink")
              or raw.get("_original_url") or raw.get("original_url"))
    if target and not publisher_identity.is_portal(target):
        # A known article destination beats the portal's copied prose.
        return is_feed_url(target)
    # Kuki sometimes syndicates multiple sentences as the headline on Google.
    # A long headline, the word "feed", or a source RSS URL alone is not enough.
    title = html.unescape(str(article.get("title") or ""))
    return (len(title) >= 90 and is_kuki_portal(article)
            and len(re.findall(r"(?:니다|어요|예요|죠|는데요|해요)[.!?](?=\s|$)", title)) >= 2)


def is_media_url(value: str) -> bool:
    try:
        parsed = urlparse(str(value or ""))
    except ValueError:
        return True
    path = unquote(parsed.path).lower()
    return bool(re.search(r"\.(?:jpe?g|png|gif|webp|svg|avif|mp4|ico|bmp)$", path)
                or re.search(r"/(?:img_view|image_view|photo_view|image_popup)\.(?:html?|php)$", path))


def is_photo_caption(title: str) -> bool:
    title = html.unescape(re.sub(r"<[^>]*>", "", str(title or "")))
    # Require a caption sentence AND an explicit credit/position marker.
    # A normal '[포토] 후원금 전달' headline is still a valid photo article.
    return bool(re.search(r"(?:촬영|포즈|전달|설명).{0,25}(?:하고\s*있다|하는\s*모습|모습이다)", title)
                and re.search(r"[（(]\s*(?:사진\s*[=:：]|왼쪽|오른쪽)", title))


def is_non_article_result(article: dict) -> bool:
    link = article.get("link", "")
    if is_feed_post(article) or is_media_url(link) or is_photo_caption(article.get("title", "")):
        return True
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    target = article.get("_original_url") or article.get("original_url") or raw.get("_original_url")
    # A corrected publisher link takes precedence over an old portal redirect.
    return bool(target and publisher_identity.is_portal(link) and is_media_url(target))


def is_fragment_title(value: object) -> bool:
    text = html.unescape(re.sub(r"<[^>]*>", " ", str(value or ""))).strip()
    return not text or bool(re.fullmatch(r"(?:19|20)\d{2}\s*년?", text))
