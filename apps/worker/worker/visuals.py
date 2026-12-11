from __future__ import annotations

import json
import logging
import os
import re
import urllib.parse
import urllib.request
from typing import Any

from sqlalchemy.orm import Session

from app.models import Card
from worker.validate import matches_sensitivity

logger = logging.getLogger("newsreels.visuals")

# In-memory query cache to preserve Unsplash rate limits
_UNSPLASH_CACHE: dict[str, list[dict[str, Any]]] = {}

UNSPLASH_UTM = "utm_source=newzz&utm_medium=referral"
UNSPLASH_HOME_URL = f"https://unsplash.com/?{UNSPLASH_UTM}"

SENSITIVE_WORDS = {
    "kill", "dead", "death", "died", "toll", "collapse", "tragedy",
    "murder", "blast", "bomb", "casualt", "victim", "drown", "fire",
    "accident", "suicide", "shooting", "funeral", "grief",
    "crash", "disaster", "cyclone", "earthquake", "flood", "riot",
    "assault", "terror", "arson", "hospitalized", "stampede",
}


def is_sensitive_story(text: str) -> bool:
    """Checks if a story contains sensitive/tragic/incident themes that should NOT use stock photos."""
    if matches_sensitivity(text):
        return True
    tokens = set(re.findall(r"[a-z']+", (text or "").lower()))
    return bool(tokens & SENSITIVE_WORDS)


def _with_utm(url: str | None, utm: str = UNSPLASH_UTM) -> str | None:
    if not url or not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    sep = "&" if "?" in cleaned else "?"
    if "utm_source=" in cleaned:
        return cleaned
    return f"{cleaned}{sep}{utm}"


class UnsplashClient:
    def __init__(self, access_key: str | None = None) -> None:
        self.access_key = (access_key if access_key is not None else os.getenv("UNSPLASH_ACCESS_KEY", "")).strip()
        self.utm = UNSPLASH_UTM

    def search_photos(self, query: str, per_page: int = 10) -> list[dict[str, Any]]:
        query_clean = (query or "").strip().lower()
        if not query_clean:
            return []

        if query_clean not in _UNSPLASH_CACHE:
            if not self.access_key:
                logger.warning("Unsplash access key not configured")
                return []

            encoded_query = urllib.parse.quote(query_clean)
            url = (
                f"https://api.unsplash.com/search/photos"
                f"?query={encoded_query}&per_page={per_page}&orientation=portrait"
            )
            req = urllib.request.Request(
                url,
                headers={
                    "Authorization": f"Client-ID {self.access_key}",
                    "Accept-Version": "v1",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=10.0) as resp:
                    data = json.loads(resp.read().decode())
                    _UNSPLASH_CACHE[query_clean] = data.get("results", [])
            except Exception as exc:
                logger.warning("Unsplash search failed for '%s': %s", query_clean, exc)
                _UNSPLASH_CACHE[query_clean] = []

        return list(_UNSPLASH_CACHE.get(query_clean, []))

    def trigger_download(self, download_location: str | None) -> bool:
        """Calls Unsplash download_location ONLY when a photo is explicitly chosen/attached."""
        if not download_location or not self.access_key:
            return False
        req = urllib.request.Request(
            download_location,
            headers={
                "Authorization": f"Client-ID {self.access_key}",
                "Accept-Version": "v1",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                return 200 <= getattr(resp, "status", 200) < 300
        except Exception as exc:
            logger.warning("Unsplash download trigger failed: %s", exc)
            return False

    def format_curated_photo(self, photo: dict[str, Any]) -> dict[str, Any]:
        """Builds full Unsplash attribution payload with hotlinked image + dedicated photographer profile URL."""
        urls = photo.get("urls") or {}
        image_url = urls.get("regular") or urls.get("small")
        user = photo.get("user") or {}
        author_name = user.get("name") or user.get("username")
        raw_profile_url = (user.get("links") or {}).get("html")
        if not raw_profile_url and user.get("username"):
            raw_profile_url = f"https://unsplash.com/@{user['username']}"
        author_link = _with_utm(raw_profile_url, self.utm)
        download_location = (photo.get("links") or {}).get("download_location")
        return {
            "image_url": image_url,
            "image_author": author_name,
            "image_author_url": author_link,
            "image_source_name": "Unsplash",
            "image_source_url": f"https://unsplash.com/?{self.utm}",
            "image_is_illustrative": True,
            "download_location": download_location,
        }

    def select_photo(self, photo: dict[str, Any]) -> dict[str, Any]:
        """Formats photo attribution and triggers download_location at explicit selection time."""
        formatted = self.format_curated_photo(photo)
        dl = formatted.get("download_location")
        if dl:
            self.trigger_download(dl)
        return formatted

    def search_photo(self, query: str) -> dict[str, Any]:
        """Deterministic non-random lookup (returns first matching candidate if any)."""
        results = self.search_photos(query)
        if not results:
            return {"image_url": None, "image_author": None, "image_author_url": None}
        return self.select_photo(results[0])


def attach_curated_unsplash_photo(
    card: Card,
    photo_payload: dict[str, Any],
    *,
    client: UnsplashClient | None = None,
) -> bool:
    """Explicitly attaches a curated Unsplash photo to a non-sensitive card."""
    combined_text = f"{card.headline} {card.summary}"
    if is_sensitive_story(combined_text):
        card.image_url = None
        card.image_author = None
        card.image_author_url = None
        return False

    unsplash = client or UnsplashClient()
    selected = unsplash.select_photo(photo_payload)
    if not selected.get("image_url") or not selected.get("image_author") or not selected.get("image_author_url"):
        return False

    card.image_url = selected["image_url"]
    card.image_author = selected["image_author"]
    card.image_author_url = selected["image_author_url"]
    return True


def derive_visual_query(card: Card) -> str:
    """Derives a concise search term for optional manual Unsplash curation."""
    headline = (card.headline or "").lower()
    category = (card.category or "").lower()

    if "ai" in headline or "openai" in headline or "microsoft" in headline or "tech" in headline:
        return "artificial intelligence technology"
    if "plane" in headline or "aircraft" in headline or "airport" in headline:
        return "airplane runway airport"
    if "france" in headline or "modi" in headline or "diplomacy" in headline:
        return "paris diplomacy international relations"
    if "temple" in headline:
        return "architecture monument temple"
    if "parliament" in headline or "assembly" in headline or "politics" in headline or "election" in headline:
        return "government politics assembly"
    if "court" in headline or "sue" in headline or "lawsuit" in headline:
        return "courtroom law justice"
    if "space" in headline or "isro" in headline or "moon" in headline:
        return "space rocket astronomy"

    category_fallbacks = {
        "tech": "modern technology digital",
        "science": "science research laboratory",
        "national": "india city architecture",
        "international": "world globe international",
        "state": "india landscape city",
        "district": "indian city street",
    }
    return category_fallbacks.get(category, "editorial modern news")


def assign_card_visuals(card: Card, db: Session | None = None) -> None:
    """Defaults to clean editorial typography (AUTO_ATTACH_STOCK_IMAGES=0).
    Automated pipelines MUST NOT attach random stock imagery unless explicitly enabled.
    Sensitive/incident stories never receive stock photos.
    """
    combined_text = f"{card.headline} {card.summary}"

    if is_sensitive_story(combined_text) or os.getenv("AUTO_ATTACH_STOCK_IMAGES", "0") != "1":
        card.image_url = None
        card.image_author = None
        card.image_author_url = None
        return

    client = UnsplashClient()
    query = derive_visual_query(card)
    photo_data = client.search_photo(query)
    if photo_data.get("image_url") and photo_data.get("image_author") and photo_data.get("image_author_url"):
        card.image_url = photo_data["image_url"]
        card.image_author = photo_data["image_author"]
        card.image_author_url = photo_data["image_author_url"]
    else:
        card.image_url = None
        card.image_author = None
        card.image_author_url = None
