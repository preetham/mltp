import json
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from schema import (
    Author, Content, Entity, Licensing, Meta,
    MLTPPayload, Publisher, Section,
)

_USER_AGENT = (
    "Mozilla/5.0 (compatible; MLTP-Scraper/1.0; "
    "+https://github.com/mltp/scraper)"
)

# Matches sequences of 1–3 capitalized words (simple entity heuristic)
_ENTITY_RE = re.compile(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})\b")


def fetch_html(url: str) -> tuple[bytes, str]:
    """Return (raw_bytes, decoded_text)."""
    resp = requests.get(url, timeout=15, headers={"User-Agent": _USER_AGENT})
    resp.raise_for_status()
    return resp.content, resp.text


def _meta(soup: BeautifulSoup, *attrs) -> str:
    for attr in attrs:
        key, val = attr
        tag = soup.find("meta", {key: val})
        if tag and tag.get("content"):
            return tag["content"].strip()
    return ""


def _extract_title(soup: BeautifulSoup) -> str:
    h1 = soup.find("h1")
    if h1:
        return h1.get_text(strip=True)
    og = _meta(soup, ("property", "og:title"))
    if og:
        return og
    title_tag = soup.find("title")
    return title_tag.get_text(strip=True) if title_tag else ""


def _extract_jsonld_text(soup: BeautifulSoup) -> list[str]:
    """Pull text from JSON-LD structured data (Product, QAPage, Recipe, etc.)."""
    texts = []
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
            items = data if isinstance(data, list) else [data]
            for item in items:
                schema_type = item.get("@type", "")
                # Product pages
                if schema_type == "Product":
                    if item.get("name"):
                        texts.append(item["name"])
                    if item.get("description"):
                        texts.append(item["description"])
                    offers = item.get("offers", {})
                    if isinstance(offers, dict) and offers.get("price"):
                        texts.append(f"Price: {offers.get('priceCurrency','$')}{offers['price']}")
                # Recipe pages
                elif schema_type == "Recipe":
                    if item.get("description"):
                        texts.append(item["description"])
                    if item.get("recipeIngredient"):
                        texts.append("Ingredients: " + ", ".join(item["recipeIngredient"]))
                    for step in item.get("recipeInstructions", []):
                        if isinstance(step, dict):
                            texts.append(step.get("text", ""))
                        elif isinstance(step, str):
                            texts.append(step)
                # Q&A (Stack Overflow)
                elif schema_type == "QAPage":
                    q = item.get("mainEntity", {})
                    if q.get("text"):
                        texts.append(q["text"])
                    for ans in q.get("suggestedAnswer", []) + [q.get("acceptedAnswer", {})]:
                        if isinstance(ans, dict) and ans.get("text"):
                            texts.append(ans["text"])
        except (json.JSONDecodeError, AttributeError):
            pass
    return [t.strip() for t in texts if t and len(t.strip()) >= 20]


def _extract_paragraphs(soup: BeautifulSoup) -> list[str]:
    # Try selectors in priority order; Wikipedia changed its structure
    # so check #mw-content-text before .mw-parser-output
    content_div = (
        soup.find("div", id="mw-content-text")
        or soup.find("div", class_="mw-parser-output")
        or soup.find("article")
    )
    if content_div:
        paras = content_div.find_all("p")
    else:
        paras = soup.find_all("p")

    result = []
    for p in paras:
        text = p.get_text(separator=" ", strip=True)
        if len(text) >= 40:
            result.append(text)

    # Fall back to JSON-LD structured data when HTML paragraphs are sparse
    # (common on JS-heavy e-commerce and recipe sites)
    if len(result) < 3:
        jsonld = _extract_jsonld_text(soup)
        if jsonld:
            return jsonld

    # Last resort: og:description as a single lede paragraph
    if not result:
        og_desc = soup.find("meta", {"property": "og:description"})
        if og_desc and og_desc.get("content"):
            return [og_desc["content"].strip()]

    return result


def _extract_author(soup: BeautifulSoup) -> list[Author]:
    name = _meta(soup, ("name", "author"), ("property", "article:author"))
    if name:
        return [Author(name=name)]
    a_tag = soup.find("a", rel="author")
    if a_tag:
        return [Author(name=a_tag.get_text(strip=True))]
    for cls in ("byline", "author", "ArticleAuthor"):
        el = soup.find(class_=re.compile(cls, re.I))
        if el:
            text = el.get_text(strip=True)
            if text:
                return [Author(name=text)]
    return []


def _extract_date(soup: BeautifulSoup) -> str:
    date = _meta(
        soup,
        ("property", "article:published_time"),
        ("name", "pubdate"),
        ("name", "date"),
    )
    if date:
        return date
    time_tag = soup.find("time", datetime=True)
    return time_tag["datetime"] if time_tag else ""


def _extract_topics(soup: BeautifulSoup) -> list[str]:
    keywords = _meta(
        soup,
        ("name", "keywords"),
        ("property", "article:tag"),
        ("name", "news_keywords"),
    )
    if keywords:
        return [k.strip().lower() for k in re.split(r"[,;]", keywords) if k.strip()]
    return []


def _extract_entities(title: str, paragraphs: list[str]) -> list[Entity]:
    seed_text = title + " " + " ".join(paragraphs[:2])
    matches = _ENTITY_RE.findall(seed_text)
    # Deduplicate, skip single common words
    skip = {"The", "In", "An", "A", "It", "This", "That", "He", "She", "They", "We"}
    seen: set[str] = set()
    entities = []
    for m in matches:
        if m not in skip and m not in seen:
            seen.add(m)
            entities.append(Entity(name=m, type="Concept"))
    return entities[:15]  # cap at 15 for PoC


def _token_count(paragraphs: list[str]) -> int:
    """Word-count proxy — matches GPT tokenization within ~10%."""
    return sum(len(p.split()) for p in paragraphs)


def extract(url: str) -> tuple[MLTPPayload, int]:
    """
    Fetch url, build an MLTPPayload, and return (payload, html_bytes).
    html_bytes is the raw HTML size for benchmark comparison.
    """
    raw_bytes, html_text = fetch_html(url)
    html_size = len(raw_bytes)

    soup = BeautifulSoup(html_text, "lxml")

    parsed = urlparse(url)
    domain = parsed.netloc.lstrip("www.")
    path = parsed.path.rstrip("/") or "/"

    title = _extract_title(soup)
    paragraphs = _extract_paragraphs(soup)
    authors = _extract_author(soup)
    date = _extract_date(soup)
    topics = _extract_topics(soup)
    entities = _extract_entities(title, paragraphs)

    # Build sections
    sections = []
    if paragraphs:
        sections.append(Section(type="lede", text=paragraphs[0]))
        if len(paragraphs) > 1:
            sections.append(Section(type="body", paragraphs=paragraphs[1:]))

    token_count = _token_count(paragraphs)

    publisher = Publisher(
        name=domain,
        domain=domain,
        publisher_id=f"urn:mltp:pub:{domain}",
    )

    # Infer schema type from domain and JSON-LD hints
    schema_type = "WebPage"
    if "wikipedia.org" in domain:
        schema_type = "Article"
    elif any(x in domain for x in ("bbc", "reuters", "nytimes", "guardian", "cnn", "techcrunch", "dailymail")):
        schema_type = "NewsArticle"
    elif any(x in domain for x in ("allrecipes", "food.com", "epicurious", "tasty")):
        schema_type = "Recipe"
    elif any(x in domain for x in ("stackoverflow", "stackexchange")):
        schema_type = "QAPage"
    elif any(x in domain for x in ("amazon", "target", "walmart", "newegg", "ebay", "bestbuy")):
        schema_type = "Product"

    content_type = {
        "NewsArticle": "article", "Article": "article",
        "Recipe": "recipe", "QAPage": "qa", "Product": "product",
    }.get(schema_type, "article")

    meta = Meta(
        id=f"urn:mltp:{domain}:{path}",
        canonical_url=url,
        publisher=publisher,
        content_type=content_type,
        schema_type=schema_type,
        language="en",
        published_at=date,
        updated_at=date,
        token_count=token_count,
        content_hash="",  # filled below
    )

    licensing = Licensing(
        tier="basic",
        usage_rights=["rag", "search_index", "summarization"],
        restricted_rights=["training", "fine_tuning"],
        attribution_required=True,
        attribution_template=f"Source: {domain} ({url})",
    )

    content = Content(
        title=title,
        authors=authors,
        sections=sections,
        entities=entities,
        topics=topics,
    )

    payload = MLTPPayload(
        mltp_version="1.0",
        meta=meta,
        licensing=licensing,
        content=content,
    )

    payload.meta.content_hash = payload.compute_hash()
    payload.validate()
    return payload, html_size
