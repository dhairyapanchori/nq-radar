"""RSS news collector and full-article text fetcher with access-limitation tracking."""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlparse

import feedparser
import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


@dataclass
class NewsArticle:
    """Collected news article with verified source metadata and full-text status."""

    article_id: str
    title: str
    url: str
    source_name: str
    category: str
    is_primary_source: bool
    published_utc: datetime
    rss_summary: str
    full_text: str
    full_text_accessible: bool
    access_note: str
    relevance_score: float = 0.0
    matched_topics: list[str] = field(default_factory=list)


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _parse_published(entry: Any) -> datetime:
    for key in ("published", "updated", "pubDate"):
        raw = entry.get(key)
        if raw:
            try:
                dt = parsedate_to_datetime(raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc)
            except Exception:
                pass
    for key in ("published_parsed", "updated_parsed"):
        st = entry.get(key)
        if st:
            try:
                return datetime(*st[:6], tzinfo=timezone.utc)
            except Exception:
                pass
    return datetime.now(timezone.utc)


def _article_hash(title: str, url: str) -> str:
    norm = f"{_normalize_text(title).lower()}|{url.split('?')[0].strip().lower()}"
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def _score_relevance(
    title: str,
    summary: str,
    is_primary: bool,
    priority: int,
    keywords_map: dict[str, list[str]],
) -> tuple[float, list[str]]:
    blob = f"{title} {summary}".lower()
    score = 0.0
    matched: list[str] = []

    for topic, words in keywords_map.items():
        hits = sum(1 for w in words if w.lower() in blob)
        if hits > 0:
            matched.append(topic)
            score += min(hits, 3) * 2.0

    if is_primary:
        score += 3.0
    score += max(0, 4 - priority) * 0.5
    return round(score, 2), matched


GENERIC_SECTION_SLUGS = {
    "", "/", "bonds", "tech", "technology", "markets", "market", "news",
    "economy", "finance", "business", "stocks", "latest", "home",
}


def is_article_specific_url(url: str) -> bool:
    """Return True only if url appears to point to a specific article/release, not a generic landing page."""
    if not url:
        return False
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    host = parsed.netloc.lower()
    if "news.google.com" in host:
        return False
    path = (parsed.path or "").strip("/")
    if not path:
        return False
    # Reject single-segment generic section pages (e.g. cnbc.com/bonds, cnbc.com/tech)
    segments = [s for s in path.split("/") if s]
    if len(segments) == 1 and segments[0].lower() in GENERIC_SECTION_SLUGS:
        return False
    return True


def fetch_full_article_text(
    url: str,
    user_agent: str,
    timeout: int = 12,
    max_chars: int = 4500,
) -> tuple[str, bool, str]:
    """Fetch and clean full article body text. Explicitly flags blocked/paywalled pages."""
    if not url or "news.google.com" in urlparse(url).netloc.lower():
        return "", False, "Skipped generic aggregator link; headline/RSS summary only."

    headers = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    try:
        resp = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
        if resp.status_code in (401, 403, 429):
            return "", False, f"Website blocked automated access (HTTP {resp.status_code}); RSS summary only."
        if resp.status_code >= 400:
            return "", False, f"HTTP {resp.status_code} fetching article; RSS summary only."

        content_type = resp.headers.get("Content-Type", "").lower()
        if "xml" in content_type and "html" not in content_type:
            return "", False, "Non-HTML document; RSS summary only."

        soup = BeautifulSoup(resp.text, "lxml")
        for tag in soup(["script", "style", "noscript", "header", "footer", "nav", "aside", "form"]):
            tag.decompose()

        # Prefer <article> or <main> if present
        container = soup.find("article") or soup.find("main") or soup.body or soup
        paragraphs = [
            _normalize_text(p.get_text(" ", strip=True))
            for p in container.find_all("p")
        ]
        good_paragraphs = [p for p in paragraphs if len(p) >= 40]
        full_text = "\n".join(good_paragraphs)[:max_chars]

        if len(full_text) < 180:
            return "", False, "Insufficient readable body text (possible JS-only or paywall); RSS summary only."

        return full_text, True, "Full article text retrieved."
    except requests.Timeout:
        return "", False, "Timed out fetching full article; RSS summary only."
    except Exception as exc:
        return "", False, f"Article fetch error ({type(exc).__name__}); RSS summary only."


def collect_news(
    settings: dict[str, Any],
    sources_cfg: dict[str, Any],
    seen_hashes: set[str] | None = None,
    max_articles: int = 12,
) -> tuple[list[NewsArticle], list[str]]:
    """Collect, deduplicate, rank, and fetch full text for NQ-relevant news articles."""
    news_cfg = settings.get("news", {})
    max_age_hours = int(news_cfg.get("max_article_age_hours", 28))
    timeout = int(news_cfg.get("request_timeout_seconds", 12))
    user_agent = str(news_cfg.get("user_agent", "NQ-Radar-V5/1.0"))
    max_chars = int(news_cfg.get("max_article_chars", 4500))

    cutoff_utc = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
    feeds = sources_cfg.get("rss_feeds", [])
    keywords_map = sources_cfg.get("relevance_keywords", {})
    seen = set(seen_hashes or set())

    candidates: list[NewsArticle] = []
    feed_warnings: list[str] = []
    seen_titles_local: set[str] = set()

    for feed_info in feeds:
        name = feed_info.get("name", "Unknown Feed")
        url = feed_info.get("url", "")
        category = feed_info.get("category", "markets")
        priority = int(feed_info.get("priority", 3))
        is_primary = bool(feed_info.get("primary", False))

        if not url:
            continue

        try:
            resp = requests.get(
                url,
                headers={"User-Agent": user_agent},
                timeout=timeout,
            )
            if resp.status_code >= 400:
                feed_warnings.append(f"{name}: HTTP {resp.status_code}")
                continue

            parsed = feedparser.parse(resp.content)
            for entry in parsed.entries[:15]:
                title = _normalize_text(entry.get("title", ""))
                link = _normalize_text(entry.get("link", ""))
                if not title or not link:
                    continue

                pub_dt = _parse_published(entry)
                if pub_dt < cutoff_utc:
                    continue

                title_key = re.sub(r"[^a-z0-9]", "", title.lower())[:64]
                if title_key in seen_titles_local:
                    continue
                seen_titles_local.add(title_key)

                art_id = _article_hash(title, link)
                raw_summary = BeautifulSoup(entry.get("summary", ""), "lxml").get_text(" ", strip=True)
                summary = _normalize_text(raw_summary)[:600]

                score, topics = _score_relevance(title, summary, is_primary, priority, keywords_map)
                # Strict NQ relevance gate: drop unrelated/low-impact noise
                if not topics and not is_primary:
                    continue
                if score < 2.0 and not is_primary:
                    continue

                # Slight penalty if already covered in an earlier report today
                if art_id in seen:
                    score -= 2.5

                candidates.append(
                    NewsArticle(
                        article_id=art_id,
                        title=title,
                        url=link,
                        source_name=name,
                        category=category,
                        is_primary_source=is_primary,
                        published_utc=pub_dt,
                        rss_summary=summary,
                        full_text="",
                        full_text_accessible=False,
                        access_note="Pending fetch",
                        relevance_score=score,
                        matched_topics=topics,
                    )
                )
        except Exception as exc:
            feed_warnings.append(f"{name}: {type(exc).__name__}")
            logger.debug("Feed %s failed: %s", name, exc)

    # Sort by relevance score descending, then recency
    candidates.sort(key=lambda a: (a.relevance_score, a.published_utc.timestamp()), reverse=True)
    selected = candidates[:max_articles]

    for art in selected:
        body, ok, note = fetch_full_article_text(
            art.url,
            user_agent=user_agent,
            timeout=timeout,
            max_chars=max_chars,
        )
        art.full_text = body
        art.full_text_accessible = ok
        art.access_note = note

    return selected, feed_warnings
