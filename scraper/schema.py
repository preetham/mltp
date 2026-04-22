import hashlib
import json
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Optional
from urllib.parse import urlparse


@dataclass
class Publisher:
    name: str
    domain: str
    publisher_id: str  # urn:mltp:pub:<domain>


@dataclass
class Author:
    name: str
    role: str = "author"


@dataclass
class Section:
    type: str  # "lede" | "body" | "context"
    text: str = ""
    paragraphs: list[str] = field(default_factory=list)


@dataclass
class Entity:
    name: str
    type: str  # "Organization" | "Person" | "Legislation" | "Concept"
    wikidata: str = ""


@dataclass
class Licensing:
    tier: str = "basic"  # "free" | "basic" | "premium" | "training"
    usage_rights: list[str] = field(default_factory=lambda: ["rag", "search_index", "summarization"])
    restricted_rights: list[str] = field(default_factory=lambda: ["training", "fine_tuning"])
    attribution_required: bool = True
    attribution_template: str = ""


@dataclass
class Content:
    title: str
    authors: list[Author] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    entities: list[Entity] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)


@dataclass
class Meta:
    id: str
    canonical_url: str
    publisher: Publisher
    content_type: str = "article"
    schema_type: str = "WebPage"
    language: str = "en"
    published_at: str = ""
    updated_at: str = ""
    token_count: int = 0
    content_hash: str = ""


@dataclass
class MLTPPayload:
    mltp_version: str
    meta: Meta
    licensing: Licensing
    content: Content

    def compute_hash(self) -> str:
        parts = []
        for s in self.content.sections:
            if s.type == "body":
                parts.extend(s.paragraphs)
            else:
                if s.text:
                    parts.append(s.text)
        text = " ".join(parts)
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return f"sha256:{digest}"

    def to_dict(self) -> dict:
        def _convert(obj):
            if isinstance(obj, list):
                return [_convert(i) for i in obj]
            if hasattr(obj, "__dataclass_fields__"):
                return {k: _convert(v) for k, v in asdict(obj).items()}
            return obj

        return {
            "mltp_version": self.mltp_version,
            "meta": _convert(self.meta),
            "licensing": _convert(self.licensing),
            "content": _convert(self.content),
        }

    def validate(self):
        errors = []
        if self.mltp_version != "1.0":
            errors.append("mltp_version must be '1.0'")
        if not self.meta.id.startswith("urn:mltp:"):
            errors.append("meta.id must start with 'urn:mltp:'")
        parsed = urlparse(self.meta.canonical_url)
        if not parsed.scheme or not parsed.netloc:
            errors.append("meta.canonical_url must be a valid URL")
        if not self.meta.publisher.publisher_id.startswith("urn:mltp:pub:"):
            errors.append("meta.publisher.publisher_id must start with 'urn:mltp:pub:'")
        if not self.meta.content_hash.startswith("sha256:"):
            errors.append("meta.content_hash must be prefixed with 'sha256:'")
        if self.licensing.tier not in ("free", "basic", "premium", "training"):
            errors.append("licensing.tier must be one of: free, basic, premium, training")
        if not self.licensing.usage_rights:
            errors.append("licensing.usage_rights must have at least one entry")
        if not self.content.title:
            errors.append("content.title must be non-empty")
        if not self.content.sections:
            errors.append("content.sections must have at least one section")
        if errors:
            raise ValueError("MLTP validation failed:\n" + "\n".join(f"  - {e}" for e in errors))
