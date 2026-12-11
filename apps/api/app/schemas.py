from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class CardSourceOut(BaseModel):
    source_id: str
    name: str
    url: str
    trust_tier: str | int
    url_type: str = "direct"
    provenance_status: str = "name_only_match"

    model_config = {"from_attributes": True}


class CardOut(BaseModel):
    id: str
    headline: str
    summary: str
    category: str
    verified_status: str
    verification_type: str | None = None
    corroboration_count: int = 1
    is_single_source: bool = True
    created_at: datetime | None = None
    published_at: datetime | None = None
    newzz_published_at: datetime | None = None
    district: str | None = None
    state: str | None = None
    objective_score: float = 0.0
    priority_score: int = 5
    importance_score: float = 0.0
    importance_level: str = "Low"
    importance_explanation: str = ""
    urgency_score: float = 0.0
    freshness_score: float = 0.0
    verification_score: float = 0.0
    personal_relevance_score: float = 0.0
    final_feed_score: float = 0.0
    priority_reason: str = ""
    impact_evidence: dict | None = None
    image_url: str | None = None
    image_author: str | None = None
    image_author_url: str | None = None
    image_is_illustrative: bool = False
    image_caption: str | None = None
    image_source_name: str | None = None
    image_source_url: str | None = None
    issuing_authority: str | None = None
    applicable_period: str | None = None
    summary_supporting_sources: list[str] = []
    sources: list[CardSourceOut] = []
    original_language: str = "en"
    translation_language: str | None = None
    translation_status: str = "original"
    translated_headline: str | None = None
    translated_summary: str | None = None
    translated_why: str | None = None
    translation_provider: str | None = None
    rtl: bool = False

    model_config = {"from_attributes": True}


class FeedOut(BaseModel):
    items: list[CardOut]
    offset: int
    limit: int
    total: int
    fallback_used: bool = False
    fallback_level: str | None = None
    empty_reason: str | None = None


class UserPreferencesIn(BaseModel):
    category_order: list[str] = []
    preferred_language: str = "en"
    preferred_state: str | None = None


class UserPreferencesOut(BaseModel):
    device_id: str
    category_order: list[str] = []
    preferred_language: str = "en"
    preferred_state: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class IngestionHealthOut(BaseModel):
    status: str
    provider: str = "rss"
    last_run_timestamp: datetime | None = None
    sources_polled: int = 0
    articles_ingested: int = 0
    credits_used: int = 0
    errors: list[str] = []
    duration_seconds: float = 0.0


class CardReportIn(BaseModel):
    reason: Literal[
        "factual_inaccuracy",
        "misleading_translation",
        "offensive_or_harmful_ai_content",
        "attribution_or_copyright_concern",
        "other",
    ]
    details: str = Field(default="", max_length=1000)
    device_id: str | None = Field(default=None, max_length=128)


class CardReportOut(BaseModel):
    status: str
    card_id: str
    reason: str
    review_item_id: str
