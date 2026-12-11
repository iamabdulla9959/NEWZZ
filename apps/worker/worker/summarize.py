from __future__ import annotations

from typing import Any

from worker.llm import JUDGE_SYSTEM_PROMPT, LLMClient, SUMMARIZER_SYSTEM_PROMPT

REQUIRED_FIELDS = {"headline", "summary", "summary_sections", "category", "key_facts", "conflicts", "content_type"}
SUMMARY_SECTION_LABELS = {
    "what_happened": "What happened?",
    "who_involved": "Who was involved?",
    "when_where": "When and where?",
    "why": "Why did it happen?",
    "important_details": "Important details",
    "what_next": "What happens next?",
    "who_affected": "Who is affected?",
    "impact": "What is the impact?",
    "why_it_matters": "Why does it matter?",
    "unknown": "What is still unknown?",
}


def format_summary_sections(sections: dict[str, Any]) -> str:
    parts = []
    for key, label in SUMMARY_SECTION_LABELS.items():
        value = sections.get(key)
        if value is None or not str(value).strip():
            continue
        parts.append(f"{label} {str(value).strip()}")
    return "\n\n".join(parts)


def summarize_articles(
    llm: LLMClient,
    articles: list[dict[str, str]],
    category_hint: str = "national",
) -> dict[str, Any]:
    user = "Category hint: {hint}\n\nSources:\n".format(hint=category_hint)
    per_art_limit = max(600, min(4000, 12000 // max(1, len(articles))))
    for i, art in enumerate(articles, start=1):
        user += (
            f"\n--- SOURCE {i}: {art.get('name', 'Unknown')} ---\n"
            f"TITLE: {art.get('title', '')}\n"
            f"URL: {art.get('url', '')}\n"
            f"TEXT:\n{art.get('text', '')[:per_art_limit]}\n"
        )
    last_error: Exception | None = None
    for _ in range(2):
        try:
            data = llm.complete_json(SUMMARIZER_SYSTEM_PROMPT, user)
            missing = REQUIRED_FIELDS - set(data)
            if missing:
                raise ValueError(f"summary JSON missing fields: {sorted(missing)}")
            sections = data.get("summary_sections")
            if not isinstance(sections, dict):
                raise ValueError("missing summary section object")
            missing_sections = set(SUMMARY_SECTION_LABELS) - set(sections)
            if missing_sections:
                raise ValueError(f"missing summary section fields: {sorted(missing_sections)}")
            if not str(sections.get("what_happened") or "").strip():
                raise ValueError("missing summary section: what_happened")
            data["summary"] = format_summary_sections(sections)
            return data
        except Exception as exc:  # retry once, then fail to review queue
            last_error = exc
    raise RuntimeError(f"summarization failed after retry: {last_error}") from last_error


def judge_fact_consistency(
    llm: LLMClient,
    summary: str,
    source_texts: list[str],
) -> dict[str, Any]:
    user = f"SUMMARY:\n{summary}\n\nSOURCES:\n" + "\n---\n".join(source_texts)
    try:
        data = llm.complete_json(JUDGE_SYSTEM_PROMPT, user)
    except Exception as exc:  # fail closed
        return {"consistent": False, "issues": [f"judge_error:{exc}"]}
    consistent = bool(data.get("consistent") is True)
    issues = data.get("issues") or []
    if not isinstance(issues, list):
        issues = [str(issues)]
    return {"consistent": consistent, "issues": issues}
