"""
Master Feed Ranking Engine.
Computes the FINAL_FEED_SCORE (0..100) using the centralized configurable formula:
  Final = (Importance * 0.40) + (Urgency * 0.20) + (Freshness * 0.15) + (Relevance * 0.15) + (Verification * 0.10)
Generates evidence-backed, human-readable explanations (priority_reason) for why a card ranks where it does.
"""

import re
from typing import Any, Dict, List, Optional
from .config import RankingConfig
from .models import ObjectiveDimensions, StoryScoringOutput


_INDIAN_PLACE_RE = re.compile(
    r"\b(india|indian|andhra pradesh|arunachal|assam|bihar|chhattisgarh|goa|gujarat|haryana|"
    r"himachal|jharkhand|karnataka|kerala|madhya pradesh|maharashtra|manipur|meghalaya|mizoram|"
    r"nagaland|odisha|punjab|rajasthan|sikkim|tamil nadu|telangana|tripura|uttar pradesh|"
    r"uttarakhand|west bengal|delhi|new delhi|mumbai|chennai|kolkata|bengaluru|hyderabad|"
    r"jammu|kashmir|ladakh|puducherry|chandigarh|lakshadweep|andaman|nicobar|bay of bengal|arabian sea)\b",
    re.IGNORECASE,
)
_QUAKES_MAG_RE = re.compile(
    r"\b(?:m|magnitude)\s*([0-9]+(?:\.[0-9]+)?)\b|\b([0-9]+(?:\.[0-9]+)?)\s+magnitude\b",
    re.IGNORECASE,
)
_DISASTER_TOPIC_RE = re.compile(
    r"\b(earthquake|quake|seismic|aftershock|tremor|volcano|eruption|tsunami|cyclone|hurricane|"
    r"typhoon|wildfire|landslide|avalanche|flash flood|severe flood|flooding|seismic hazard|usgs)\b",
    re.IGNORECASE,
)
_MASS_CASUALTY_OR_EMERGENCY_RE = re.compile(
    r"\b(death toll|dead|killed|fatalities|casualt|thousands (?:displaced|affected|evacuated)|"
    r"hundreds (?:dead|killed|displaced|injured)|state of emergency|emergency declared|red alert|"
    r"orange alert|evacuation order|mandatory evacuation|building collapse)\b",
    re.IGNORECASE,
)


def _source_names_blob(sources: Any) -> str:
    if not sources:
        return ""
    parts: List[str] = []
    for s in sources:
        if isinstance(s, dict):
            parts.append(str(s.get("name") or ""))
        else:
            parts.append(str(getattr(s, "name", "") or ""))
    return " ".join(parts).lower()


def _is_indian_story(text: str, state: Optional[str] = None, sources_blob: str = "") -> bool:
    st = (state or "").strip().lower()
    if st in {"in", "india"} or bool(_INDIAN_PLACE_RE.search(st)):
        return True
    if any(tok in sources_blob for tok in ("imd", "india meteorological", "ndma", "sachet")):
        return True
    return bool(_INDIAN_PLACE_RE.search(text))


def is_minor_foreign_earthquake(
    headline: str,
    summary: str = "",
    sources: Any = None,
    state: Optional[str] = None,
) -> bool:
    """True for foreign minor USGS/seismic readings (< M6.0) without casualties or emergency alerts."""
    text = f"{headline or ''} {summary or ''}"
    src_blob = _source_names_blob(sources)
    is_seismic = bool(re.search(r"\b(earthquake|quake|seismic)\b", text, re.IGNORECASE)) or "usgs" in src_blob
    if not is_seismic:
        return False
    if _is_indian_story(text, state=state, sources_blob=src_blob):
        return False
    if _MASS_CASUALTY_OR_EMERGENCY_RE.search(text):
        return False
    m = _QUAKES_MAG_RE.search(text)
    if m:
        mag = float(m.group(1) or m.group(2))
        if mag < 6.0:
            return True
    if "usgs" in src_blob and "pager assessment was green" in text.lower() and not m:
        return True
    return False


def is_disaster_demoted_to_bottom(
    headline: str,
    summary: str = "",
    sources: Any = None,
    state: Optional[str] = None,
    urgency_score: float = 0.0,
) -> bool:
    """Place disaster/seismic/hazard feeds at the bottom unless they are severe active Indian or mass-casualty emergencies."""
    text = f"{headline or ''} {summary or ''}"
    src_blob = _source_names_blob(sources)
    is_hazard = bool(_DISASTER_TOPIC_RE.search(text)) or any(k in src_blob for k in ("usgs", "ndma", "imd"))
    if not is_hazard:
        return False

    # Keep severe active Indian emergencies (Red/Orange NDMA/IMD alerts or evacuation/casualties inside India) near top
    if _is_indian_story(text, state=state, sources_blob=src_blob) and (
        urgency_score >= 75.0 or bool(_MASS_CASUALTY_OR_EMERGENCY_RE.search(text))
    ):
        return False

    # Keep genuine mass-casualty / declared national disaster crises eligible for normal ranking
    if urgency_score >= 90.0 or bool(
        re.search(
            r"\b(death toll|thousands (?:displaced|affected|evacuated)|hundreds (?:dead|killed)|state of emergency|declared an emergency)\b",
            text,
            re.IGNORECASE,
        )
    ):
        return False

    return True


class FeedRankingEngine:
    @classmethod
    def compute_final_score(
        cls,
        objective_importance: float,
        urgency: float,
        freshness: float,
        personal_relevance: float,
        verification_confidence: float,
        dimensions: Optional[ObjectiveDimensions] = None,
        urgency_reason: Optional[str] = None,
        source_count: int = 1,
        tier1_count: int = 0,
        conflict_detected: bool = False,
    ) -> StoryScoringOutput:
        """
        Calculates normalized final feed score and generates evidence-based explanation.
        """
        # Ensure all components are clamped to 0..100
        imp = max(0.0, min(100.0, float(objective_importance)))
        urg = max(0.0, min(100.0, float(urgency)))
        frsh = max(0.0, min(100.0, float(freshness)))
        rel = max(0.0, min(100.0, float(personal_relevance)))
        ver = max(0.0, min(100.0, float(verification_confidence)))

        # Authoritative Emergency Floor: Genuinely urgent civic emergency elevates importance floor.
        # Only active, fresh emergencies (frsh >= 25.0, <24h) elevate the importance floor.
        # Stale historical reports cannot indefinitely invoke an active emergency floor.
        if urg >= RankingConfig.EMERGENCY_URGENCY_THRESHOLD and frsh >= RankingConfig.FRESH_SCORE_THRESHOLD:
            imp = max(imp, RankingConfig.EMERGENCY_IMPORTANCE_FLOOR)

        # Feed Freshness Contract: Natural time decay on effective importance and situational urgency
        # Fresh (<24h, frsh >= 25.0): 100% full weight
        # Recent (24-48h, 10.0 <= frsh < 25.0): gentle decay so fresh news surfaces
        # Historical (>=48h, frsh < 10.0): natural decay preventing old events from indefinitely dominating
        if frsh < RankingConfig.RECENT_SCORE_THRESHOLD:
            eff_imp = imp * RankingConfig.HISTORICAL_IMPORTANCE_DECAY
            eff_urg = min(urg, RankingConfig.HISTORICAL_MAX_URGENCY)
        elif frsh < RankingConfig.FRESH_SCORE_THRESHOLD:
            eff_imp = imp * RankingConfig.RECENT_IMPORTANCE_DECAY
            eff_urg = min(urg, RankingConfig.RECENT_MAX_URGENCY)
        else:
            eff_imp = imp
            eff_urg = urg

        final_score = (
            (eff_imp * RankingConfig.WEIGHT_OBJECTIVE_IMPORTANCE)
            + (eff_urg * RankingConfig.WEIGHT_URGENCY)
            + (frsh * RankingConfig.WEIGHT_FRESHNESS)
            + (rel * RankingConfig.WEIGHT_PERSONAL_RELEVANCE)
            + (ver * RankingConfig.WEIGHT_VERIFICATION)
        )
        final_score = round(max(0.0, min(100.0, final_score)), 2)

        # Generate truthful, evidence-grounded priority explanation
        reason = cls._generate_priority_reason(
            imp=imp,
            urg=urg,
            frsh=frsh,
            rel=rel,
            ver=ver,
            dimensions=dimensions,
            urgency_reason=urgency_reason,
            source_count=source_count,
            tier1_count=tier1_count,
            conflict_detected=conflict_detected,
        )

        breakdown = {
            "objective_importance": imp,
            "urgency": urg,
            "freshness": frsh,
            "personal_relevance": rel,
            "verification_confidence": ver,
            "weights": {
                "importance": RankingConfig.WEIGHT_OBJECTIVE_IMPORTANCE,
                "urgency": RankingConfig.WEIGHT_URGENCY,
                "freshness": RankingConfig.WEIGHT_FRESHNESS,
                "relevance": RankingConfig.WEIGHT_PERSONAL_RELEVANCE,
                "verification": RankingConfig.WEIGHT_VERIFICATION,
            },
        }

        return StoryScoringOutput(
            objective_importance=imp,
            urgency=urg,
            freshness=frsh,
            personal_relevance=rel,
            verification_confidence=ver,
            final_feed_score=final_score,
            priority_reason=reason,
            breakdown=breakdown,
        )

    @classmethod
    def generate_priority_reason(
        cls,
        dimensions: Optional[ObjectiveDimensions] = None,
        urgency: float = 35.0,
        verification: float = 60.0,
        importance: float = 0.0,
        freshness: float = 50.0,
        relevance: float = 50.0,
        urgency_reason: Optional[str] = None,
        source_count: int = 1,
        tier1_count: int = 0,
        conflict_detected: bool = False,
    ) -> str:
        return cls._generate_priority_reason(
            imp=importance,
            urg=urgency,
            frsh=freshness,
            rel=relevance,
            ver=verification,
            dimensions=dimensions,
            urgency_reason=urgency_reason,
            source_count=source_count,
            tier1_count=tier1_count,
            conflict_detected=conflict_detected,
        )

    @staticmethod
    def _generate_priority_reason(
        imp: float,
        urg: float,
        frsh: float,
        rel: float,
        ver: float,
        dimensions: Optional[ObjectiveDimensions] = None,
        urgency_reason: Optional[str] = None,
        source_count: int = 1,
        tier1_count: int = 0,
        conflict_detected: bool = False,
    ) -> str:
        """
        Constructs a concise, evidence-based sentence explaining the story's ranking.
        """
        clauses = []

        # 1. Primary Impact Reason
        if dimensions:
            if dimensions.safety_impact.score >= 12.0:
                clauses.append("Major threat to public life and safety")
            elif dimensions.security_impact.score >= 7.0:
                clauses.append("Critical cybersecurity / national security incident")
            elif dimensions.human_impact.score >= 12.0:
                clauses.append("Substantial human casualty and displacement impact")
            elif dimensions.policy_impact.score >= 7.0:
                clauses.append("Significant government policy or statutory change")
            elif dimensions.economic_impact.score >= 7.0:
                clauses.append("High-consequence macroeconomic development")
            elif dimensions.infrastructure_impact.score >= 6.0:
                clauses.append("Widespread public infrastructure disruption")
            elif imp >= 70.0:
                clauses.append("High overall civic importance")
        elif imp >= 70.0:
            clauses.append("High overall civic importance")

        # 2. Urgency Clause (only for fresh news, frsh >= 25.0)
        if frsh >= RankingConfig.FRESH_SCORE_THRESHOLD:
            if urg >= 85.0:
                clauses.append("actively unfolding emergency requiring immediate public vigilance")
            elif urg >= 65.0:
                clauses.append("developing news event confirmed today")

        # 3. Location Clause
        if rel >= 75.0:
            clauses.append("directly relevant to your local area")

        # 4. Verification Clause
        if conflict_detected:
            clauses.append("conflicting reports detected across sources")
        elif tier1_count >= 2 and source_count >= 2:
            clauses.append(f"corroborated by {source_count} major newsrooms")
        elif source_count >= 2:
            clauses.append(f"corroborated across {source_count} independent sources")
        elif ver >= 85.0:
            clauses.append("confirmed by verified primary wire service")

        if not clauses:
            if imp < 35.0:
                return "Routine informational update; low systemic public safety consequence."
            return "Standard news coverage verified by regional reporting sources."

        # Combine smoothly into a clean explanation
        sentence = clauses[0]
        if len(clauses) > 1:
            sentence += ", " + ", ".join(clauses[1:]) + "."
        else:
            sentence += "."

        return sentence
