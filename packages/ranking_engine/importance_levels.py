"""Public importance bands, separate from ranking confidence and personalization."""
from __future__ import annotations


def classify_importance(score: float, urgency: float, evidence: dict | None = None) -> tuple[str, str]:
    """Map objective public-impact and urgency scores to an explainable band.

    Critical: objective impact >=85, or impact >=70 with urgent >=85.
    High: impact >=65, or urgent >=70.
    Moderate: impact >=35. Low: otherwise.
    Verification confidence, regional/personal relevance, and popularity are
    intentionally excluded from the band.
    """
    impact = max(0.0, min(100.0, float(score or 0)))
    urgent = max(0.0, min(100.0, float(urgency or 0)))
    if impact >= 85 or (impact >= 70 and urgent >= 85):
        level = "Critical"
    elif impact >= 65 or urgent >= 70:
        level = "High"
    elif impact >= 35:
        level = "Moderate"
    else:
        level = "Low"

    evidence = evidence or {}
    candidates = []
    for key in (
        "human_impact", "safety_impact", "geographic_impact", "economic_impact",
        "policy_impact", "infrastructure_impact", "security_impact", "consequence_impact",
    ):
        item = evidence.get(key)
        if isinstance(item, dict):
            text = str(item.get("evidence") or item.get("explanation") or "").strip()
            value = float(item.get("score") or 0)
            if text:
                candidates.append((value, text))
    driver = max(candidates, default=(0.0, ""))[1]
    reason = f"{level}: public-impact score {impact:.0f}/100 and urgency {urgent:.0f}/100"
    if driver:
        reason += f"; key impact evidence: {driver[:180]}"
    else:
        reason += "; no specific impact evidence was recorded"
    return level, reason
