"""Network-free checks for search results that are media assets, not articles."""

import html
import re
from urllib.parse import unquote, urlparse

import publisher_identity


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
    if is_media_url(link) or is_photo_caption(article.get("title", "")):
        return True
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    target = article.get("_original_url") or article.get("original_url") or raw.get("_original_url")
    # A corrected publisher link takes precedence over an old portal redirect.
    return bool(target and publisher_identity.is_portal(link) and is_media_url(target))


def is_fragment_title(value: object) -> bool:
    text = html.unescape(re.sub(r"<[^>]*>", " ", str(value or ""))).strip()
    return not text or bool(re.fullmatch(r"(?:19|20)\d{2}\s*년?", text))
