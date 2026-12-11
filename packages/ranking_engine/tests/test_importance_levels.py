import pytest

from packages.ranking_engine.importance_levels import classify_importance


@pytest.mark.parametrize(
    ("score", "urgency", "expected"),
    [(90, 10, "Critical"), (72, 86, "Critical"), (70, 40, "High"), (20, 72, "High"), (45, 10, "Moderate"), (10, 10, "Low")],
)
def test_public_importance_bands_use_impact_and_urgency(score, urgency, expected):
    level, explanation = classify_importance(score, urgency)
    assert level == expected
    assert level in explanation
    assert "public-impact score" in explanation


def test_public_importance_explanation_uses_dimension_evidence():
    level, explanation = classify_importance(92, 80, {"safety_impact": {"score": 18, "evidence": "active cyclone warning"}})
    assert level == "Critical"
    assert "active cyclone warning" in explanation


@pytest.mark.parametrize("headline,summary,category", [
    ("Cyclone warning issued", "Evacuation ordered", "local"),
    ("Public water supply unsafe", "Residents told to boil water", "health"),
    ("New state education policy announced", "Schools will change the curriculum", "education"),
    ("Factory closes; 800 jobs affected", "Workers face layoffs", "employment"),
    ("RBI changes policy rate", "Borrowing costs may change", "business"),
    ("Government expands rural employment scheme", "Funding increases", "policy"),
])
def test_supported_impact_domains_produce_a_valid_explained_level(headline, summary, category):
    from packages.ranking_engine.importance_engine import ImportanceEngine
    dimensions, score = ImportanceEngine.analyze_event_text(headline, summary, category)
    evidence = {name: item.model_dump() for name, item in dimensions}
    level, explanation = classify_importance(score, 50, evidence)
    assert level in {"Critical", "High", "Moderate", "Low"}
    assert explanation
