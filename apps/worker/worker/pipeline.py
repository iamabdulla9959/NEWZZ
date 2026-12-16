from __future__ import annotations

import os
import re
from datetime import datetime, timezone
import time

from sqlalchemy.orm import Session


from worker import paths  # noqa: F401

from app.models import (
    Article,
    Card,
    CardSource,
    ReviewQueueItem,
    StoryCluster,
    new_id,
)
from worker.cluster import DEFAULT_THRESHOLD, cluster_article
from worker.llm import LLMClient
from worker.summarize import judge_fact_consistency, summarize_articles
from worker.validate import (
    check_banned_words,
    check_word_count,
    matches_sensitivity,
    run_rule_checks,
)
from worker.scoring import calculate_objective_score
from worker.source_permissions import (
    get_official_institution_metadata,
    get_source_permission,
    is_action_permitted,
    is_official_institution_url,
    should_enforce_verbatim,
)
from worker.visuals import assign_card_visuals
from worker.verify import (
    SourceRef,
    detect_numeric_conflicts,
    determine_verification_type,
    is_publish_eligible,
)


def cluster_unassigned_articles(
    db: Session,
    threshold: float = DEFAULT_THRESHOLD,
    log_filtered: bool = False,
) -> int:
    """Clusters unassigned articles using geographic sharding and title keyword pre-filtering."""
    unassigned = db.query(Article).filter(Article.cluster_id.is_(None)).all()
    assigned = 0
    for article in unassigned:
        cluster_article(db, article, threshold=threshold, log_filtered=log_filtered)
        assigned += 1
    db.commit()
    return assigned


def evaluate_cluster(db: Session, cluster: StoryCluster) -> None:
    articles = db.query(Article).filter(Article.cluster_id == cluster.id).all()
    if not articles:
        cluster.eligible = False
        cluster.flagged_conflict = False
        cluster.conflict_notes = []
        db.commit()
        return

    refs = [
        SourceRef(
            source_id=a.source_id,
            trust_tier=a.source.trust_tier,
            name=a.source.name,
            verified_local_source=bool(getattr(a.source, "verified_local_source", False)),
            wire_attribution=getattr(a, "wire_attribution", None),
            text=f"{a.title}\n{a.raw_text}",
            headline=a.title,
            url=a.url,
            official_institution=is_official_institution_url(a.url),
            permitted_for_corroboration=is_action_permitted(
                "count_for_corroboration",
                source_id=a.source_id,
                source_name=getattr(a.source, "name", None),
                url=a.url,
                rss_url=getattr(a.source, "rss_url", None),
                source_type=getattr(a.source, "source_type", None),
            ),
        )
        for a in articles
    ]
    category = (
        articles[0].category
        or (articles[0].source.category if articles and articles[0].source else "")
    )
    cluster.eligible = is_publish_eligible(refs, scope=category)
    if len(articles) >= 2:
        numeric = _collect_numbers(articles)
        notes = detect_numeric_conflicts(numeric)
    else:
        notes = []
    cluster.flagged_conflict = bool(notes)
    cluster.conflict_notes = notes
    db.commit()


def process_eligible_clusters(
    db: Session,
    llm: LLMClient,
    expected_lease_holder: str | None = None,
    expected_lease_generation: int | None = None,
    lease_name: str = "canonical_ingestion",
) -> list[str]:
    produced: list[str] = []
    clusters = db.query(StoryCluster).filter(StoryCluster.eligible.is_(True)).order_by(StoryCluster.created_at.desc()).all()
    # Round-robin interleave across primary sources so all categories publish evenly instead of starving behind one feed.
    buckets: dict[str, list[StoryCluster]] = {}
    for cl in clusters:
        first_art = db.query(Article.source_id).filter(Article.cluster_id == cl.id).first()
        key = str(first_art[0]) if first_art else "unknown"
        buckets.setdefault(key, []).append(cl)
    interleaved: list[StoryCluster] = []
    bucket_lists = list(buckets.values())
    idx_rr = 0
    while any(idx_rr < len(b) for b in bucket_lists):
        for b in bucket_lists:
            if idx_rr < len(b):
                interleaved.append(b[idx_rr])
        idx_rr += 1
    clusters = interleaved
    max_per_run = max(1, int(os.getenv("MAX_CLUSTERS_PER_RUN", "45")))
    clusters_to_process = [
        cl for cl in clusters
        if db.query(Card.id).filter(Card.cluster_id == cl.id, Card.verified_status != "rejected").first() is None
    ][:max_per_run]
    print(f"[Pipeline] Found {len(clusters)} eligible clusters ({len(clusters_to_process)} unprocessed queued this cycle)", flush=True)
    for idx, cluster in enumerate(clusters_to_process):
        articles = db.query(Article).filter(Article.cluster_id == cluster.id).all()
        if not articles:
            continue
        if expected_lease_holder is not None and expected_lease_generation is not None:
            from worker.coordination import validate_lease_fencing, renew_lease, StaleLeaseError
            if not validate_lease_fencing(
                db,
                lease_name=lease_name,
                holder_id=expected_lease_holder,
                expected_generation=expected_lease_generation,
            ):
                db.rollback()
                raise StaleLeaseError(
                    f"Lease fencing failed for '{lease_name}': holder '{expected_lease_holder}' at gen {expected_lease_generation} superseded"
                )
            renew_lease(
                db,
                lease_name=lease_name,
                holder_id=expected_lease_holder,
                ttl_seconds=600,
                expected_generation=expected_lease_generation,
            )
        category = articles[0].source.category if articles else "national"
        title_snip = articles[0].title[:50] if articles else "Untitled"

        permitted_articles: list[Article] = []
        verbatim_articles: list[Article] = []
        for art in articles:
            perm = get_source_permission(
                source_id=art.source_id,
                source_name=getattr(art.source, "name", None),
                url=art.url,
                rss_url=getattr(art.source, "rss_url", None),
                source_type=getattr(art.source, "source_type", None),
            )
            if should_enforce_verbatim(perm):
                verbatim_articles.append(art)
                continue
            can_ai = is_action_permitted(
                "ai_processing",
                source_id=art.source_id,
                source_name=getattr(art.source, "name", None),
                url=art.url,
                rss_url=getattr(art.source, "rss_url", None),
                source_type=getattr(art.source, "source_type", None),
            ) and is_action_permitted(
                "summarise",
                source_id=art.source_id,
                source_name=getattr(art.source, "name", None),
                url=art.url,
                rss_url=getattr(art.source, "rss_url", None),
                source_type=getattr(art.source, "source_type", None),
            )
            if can_ai:
                permitted_articles.append(art)

        if not permitted_articles:
            # Never call LLM summarization or fact judge when no article permits AI processing
            if verbatim_articles:
                v_art = max(verbatim_articles, key=lambda a: len((a.raw_text or "").strip()))
                card = _build_card(
                    cluster,
                    articles,
                    {
                        "headline": v_art.title,
                        "summary": v_art.raw_text or "",
                        "category": category,
                    },
                )
                all_pubs = [a.published_at for a in articles if a.published_at]
                first_reported_at = min(all_pubs) if all_pubs else None
                card.published_at = first_reported_at or v_art.published_at
                card.impact_evidence = {
                    "summary_supporting_article_ids": [],
                    "summary_supporting_sources": [],
                    "verbatim_rss_preserved": True,
                }
                # Publish corroborated multi-source verbatim RSS directly without LLM alteration
                from worker.verify import count_independent_sources
                corroborating_refs = [
                    SourceRef(
                        source_id=a.source_id,
                        trust_tier=a.source.trust_tier,
                        name=a.source.name,
                        verified_local_source=bool(getattr(a.source, "verified_local_source", False)),
                        wire_attribution=getattr(a, "wire_attribution", None),
                        text=f"{a.title}\n{a.raw_text}",
                        headline=a.title,
                        url=a.url,
                        official_institution=is_official_institution_url(a.url),
                        permitted_for_corroboration=is_action_permitted(
                            "count_for_corroboration",
                            source_id=a.source_id,
                            source_name=getattr(a.source, "name", None),
                            url=a.url,
                            rss_url=getattr(a.source, "rss_url", None),
                            source_type=getattr(a.source, "source_type", None),
                        ),
                    )
                    for a in verbatim_articles
                ]
                permitted_corroboration_refs = [r for r in corroborating_refs if r.permitted_for_corroboration]
                ind_groups = count_independent_sources(permitted_corroboration_refs)
                has_trusted_pub = any(
                    str(r.trust_tier).strip() in ("1", "2", "2.0") or r.trust_tier in (1, 2)
                    for r in permitted_corroboration_refs
                )
                combined_v = " ".join([card.headline, card.summary] + [a.title for a in verbatim_articles])
                v_reasons: list[str] = []
                if card.summary:
                    wc_res = check_word_count(card.summary)
                    bw_res = check_banned_words(card.summary)
                    v_reasons.extend(wc_res.reasons)
                    v_reasons.extend(bw_res.reasons)
                if cluster.flagged_conflict:
                    v_reasons.append("flagged_conflict")
                if matches_sensitivity(combined_v):
                    v_reasons.append("sensitivity_keyword")

                from packages.ranking_engine.feed_ranking_engine import is_minor_foreign_earthquake
                if is_minor_foreign_earthquake(card.headline, card.summary, sources=articles, state=card.state):
                    v_reasons.append("minor_foreign_earthquake_excluded")

                db.add(card)
                db.flush()
                _attach_sources(card, articles)

                if len(ind_groups) >= 2 and has_trusted_pub and not v_reasons:
                    _apply_dynamic_ranking(
                        card,
                        articles,
                        conflict_detected=False,
                        source_count=len(ind_groups),
                        is_developing=False,
                        merge_dims=False,
                    )
                    card.verification_type = "cross_verified"
                    card.verified_status = "published"
                    # Avoid exposing mechanical corroboration counts as "Why It Matters" editorial significance
                    if re.match(r"^(?:corroborated\s+across\s+\d+|published\s+directly\s+by)", (card.priority_reason or "").strip(), re.IGNORECASE):
                        card.priority_reason = ""
                    if card.newzz_published_at is None:
                        card.newzz_published_at = datetime.now(timezone.utc)
                    db.commit()
                    try:
                        from app.routers.feed import invalidate_feed_cache
                        invalidate_feed_cache()
                    except Exception:
                        pass
                    produced.append(card.id)
                    print(f"[Pipeline] -> Corroborated verbatim RSS published ({len(ind_groups)} sources): '{card.headline}'", flush=True)
                    continue
                queue_reasons = ["verbatim_rss_only_no_ai_modification", *v_reasons]
                card.verified_status = "pending_review"
                db.add(
                    ReviewQueueItem(
                        id=new_id(),
                        card_id=card.id,
                        reasons=queue_reasons,
                        source_excerpts=_excerpts(verbatim_articles),
                        status="pending",
                    )
                )
                db.commit()
                produced.append(card.id)
                continue
            else:
                card = _build_card(
                    cluster,
                    articles,
                    {
                        "headline": articles[0].title[:255],
                        "summary": "",
                        "category": category,
                    },
                )
                queue_reasons = ["source_permission_review_required"]
            card.impact_evidence = {
                "summary_supporting_article_ids": [],
                "summary_supporting_sources": [],
                "verbatim_rss_preserved": bool(verbatim_articles),
            }
            card.verified_status = "pending_review"
            db.add(card)
            db.flush()
            _attach_sources(card, articles)
            db.add(
                ReviewQueueItem(
                    id=new_id(),
                    card_id=card.id,
                    reasons=queue_reasons,
                    source_excerpts=_excerpts(verbatim_articles or articles),
                    status="pending",
                )
            )
            db.commit()
            produced.append(card.id)
            continue

        print(f"[Pipeline] [{idx+1}/{len(clusters)}] Summarizing: '{title_snip}' ({len(permitted_articles)} permitted/{len(articles)} total sources)...", flush=True)
        time.sleep(1.0)
        payload = [
            {
                "name": a.source.name,
                "title": a.title,
                "url": a.url,
                "text": a.raw_text,
            }
            for a in permitted_articles
        ]
        try:
            summary_json = summarize_articles(llm, payload, category_hint=category)
        except Exception as exc:  # fail closed
            card = _build_card(cluster, articles, {
                "headline": permitted_articles[0].title[:80] if permitted_articles else "Review needed",
                "summary": "",
                "category": category,
            })
            card.impact_evidence = {
                "summary_supporting_article_ids": [],
                "summary_supporting_sources": [],
            }
            db.add(card)
            db.flush()
            _attach_sources(card, articles)
            db.add(
                ReviewQueueItem(
                    id=new_id(),
                    card_id=card.id,
                    reasons=[f"summarize_error:{exc}"],
                    source_excerpts=_excerpts(permitted_articles),
                    status="pending",
                )
            )
            card.verified_status = "pending_review"
            db.commit()
            produced.append(card.id)
            print(f"[Pipeline] -> Card queued (summarize_error): {exc}", flush=True)
            continue

        card = _build_card(cluster, articles, summary_json)
        db.add(card)
        db.flush()
        _attach_sources(card, articles)
        assign_card_visuals(card, db)

        reasons: list[str] = []
        if card.content_type != "NEWS":
            reasons.append(f"content_type:{card.content_type}")
        if cluster.flagged_conflict:
            reasons.append("flagged_conflict")
        combined = " ".join([card.headline, card.summary] + [a.title for a in permitted_articles])
        if matches_sensitivity(combined):
            reasons.append("sensitivity_keyword")

        rules = run_rule_checks(card.summary)
        reasons.extend(rules.reasons)

        # Fact consistency: use original_text ONLY from permitted sources
        try:
            source_verifications = [
                f"{a.title}\n{a.original_text or a.raw_text}" for a in permitted_articles
            ]
            judge = judge_fact_consistency(llm, card.summary, source_verifications)
        except Exception as exc:  # fail closed
            judge = {"consistent": False, "issues": [f"judge_error:{exc}"]}
        raw_issues = []
        if not judge.get("consistent"):
            raw_issues = judge.get("issues")
            issues_list = raw_issues if isinstance(raw_issues, list) else ["fact_inconsistent"]
            reasons.extend([str(i) for i in issues_list])

        # Establish authentic story chronology for all built cards (published or pending_review)
        all_pubs = [a.published_at for a in articles if a.published_at]
        first_reported_at = min(all_pubs) if all_pubs else None
        independent_pubs = [
            a.published_at for a in articles
            if a.published_at and not getattr(a, "wire_attribution", None)
        ]
        latest_independent_at = max(independent_pubs) if independent_pubs else first_reported_at
        lead_pub = articles[0].published_at if articles else None
        card.published_at = lead_pub if (lead_pub and lead_pub in independent_pubs) else (first_reported_at or lead_pub)

        if card.impact_evidence is None or not isinstance(card.impact_evidence, dict):
            card.impact_evidence = {}
        card.impact_evidence["first_reported_at"] = first_reported_at.isoformat() if first_reported_at else None
        card.impact_evidence["latest_independent_report_at"] = latest_independent_at.isoformat() if latest_independent_at else None
        card.impact_evidence["summary_supporting_article_ids"] = [a.id for a in permitted_articles]
        card.impact_evidence["summary_supporting_sources"] = [
            a.source.name for a in permitted_articles if getattr(a, "source", None)
        ]
        official_meta = next(
            (get_official_institution_metadata(a.url) for a in articles if is_official_institution_url(a.url)),
            None,
        )
        if official_meta:
            card.impact_evidence["issuing_authority"] = official_meta["issuing_authority"]

        obj_score, impact_hits = calculate_objective_score(
            articles=articles,
            headline=card.headline,
            summary=card.summary,
            published_at=card.published_at,
            priority_score=card.priority_score,
        )
        card.objective_score = obj_score
        card.impact_keywords_count = impact_hits

        _apply_dynamic_ranking(
            card,
            articles,
            conflict_detected=bool(cluster.flagged_conflict),
            source_count=len(articles),
            is_developing=True,
            merge_dims=True,
        )

        if reasons:
            card.verified_status = "pending_review"
            db.add(
                ReviewQueueItem(
                    id=new_id(),
                    card_id=card.id,
                    reasons=reasons,
                    source_excerpts=_excerpts(articles),
                    status="pending",
                )
            )
            print(f"[Pipeline] -> Card queued: {reasons}", flush=True)
        else:
            card.verified_status = "published"
            if card.newzz_published_at is None:
                card.newzz_published_at = datetime.now(timezone.utc)
            try:
                from app.routers.feed import invalidate_feed_cache
                invalidate_feed_cache()
            except Exception:
                pass
            print(f"[Pipeline] -> Card published (score={card.final_feed_score or obj_score}): '{card.headline}'", flush=True)
        if expected_lease_holder is not None and expected_lease_generation is not None:
            from worker.coordination import validate_lease_fencing, StaleLeaseError
            if not validate_lease_fencing(
                db,
                lease_name=lease_name,
                holder_id=expected_lease_holder,
                expected_generation=expected_lease_generation,
            ):
                db.rollback()
                print(
                    f"[Pipeline] Stale lease detected! Holder '{expected_lease_holder}' gen {expected_lease_generation} "
                    f"superseded on lease '{lease_name}'. Aborting card publication.",
                    flush=True,
                )
                raise StaleLeaseError(
                    f"Lease fencing failed for '{lease_name}': holder '{expected_lease_holder}' at gen {expected_lease_generation} superseded"
                )

        db.commit()
        produced.append(card.id)
    return produced


def _apply_dynamic_ranking(
    card: Card,
    articles: list[Article],
    *,
    conflict_detected: bool,
    source_count: int,
    is_developing: bool,
    merge_dims: bool,
) -> None:
    """Compute and attach multi-dimensional ranking scores to a built card."""
    try:
        from packages.ranking_engine.importance_engine import ImportanceEngine
        from packages.ranking_engine.urgency_engine import UrgencyEngine
        from packages.ranking_engine.verification_engine import VerificationEngine
        from packages.ranking_engine.feed_ranking_engine import FeedRankingEngine
        from packages.ranking_engine.freshness_engine import FreshnessEngine

        dims, imp_score = ImportanceEngine.analyze_event_text(
            title=card.headline,
            summary=card.summary,
            category=card.category,
        )
        urg_score, _ = UrgencyEngine.calculate_urgency(
            title=card.headline,
            summary=card.summary,
            is_developing=is_developing,
        )
        ver_score, ver_meta = VerificationEngine.calculate_verification(
            sources=[
                {
                    "name": getattr(a.source, "name", "Wire"),
                    "url": getattr(a, "url", ""),
                    "tier": getattr(a.source, "trust_tier", "2"),
                }
                for a in articles
            ],
            conflict_detected=conflict_detected,
        )
        frsh_score = FreshnessEngine.calculate_freshness(
            published_at=card.published_at,
            current_time=datetime.now(timezone.utc),
        )
        scoring_out = FeedRankingEngine.compute_final_score(
            objective_importance=imp_score,
            urgency=urg_score,
            freshness=frsh_score,
            personal_relevance=25.0,
            verification_confidence=ver_score,
            dimensions=dims,
            source_count=source_count,
            tier1_count=ver_meta.get("tier1_source_count", 0),
        )
        card.importance_score = imp_score
        card.urgency_score = urg_score
        card.freshness_score = frsh_score
        card.verification_score = ver_score
        card.personal_relevance_score = 25.0
        card.final_feed_score = scoring_out.final_feed_score
        card.priority_reason = scoring_out.priority_reason or ""
        if merge_dims:
            merged_evidence = dict(card.impact_evidence) if isinstance(card.impact_evidence, dict) else {}
            merged_evidence.update(dims.model_dump())
            card.impact_evidence = merged_evidence
    except Exception as rank_err:
        print(f"[Pipeline] Ranking engine fallback warning: {rank_err}", flush=True)


def _build_card(cluster: StoryCluster, articles: list[Article], summary_json: dict) -> Card:
    category = str(summary_json.get("category") or (articles[0].source.category if articles else "national"))
    refs = [
        SourceRef(
            source_id=a.source_id,
            trust_tier=a.source.trust_tier,
            name=a.source.name,
            verified_local_source=bool(getattr(a.source, "verified_local_source", False)),
            wire_attribution=getattr(a, "wire_attribution", None),
            text=f"{a.title}\n{a.raw_text}",
            headline=a.title,
            url=a.url,
            official_institution=is_official_institution_url(a.url),
            permitted_for_corroboration=is_action_permitted(
                "count_for_corroboration",
                source_id=a.source_id,
                source_name=getattr(a.source, "name", None),
                url=a.url,
                rss_url=getattr(a.source, "rss_url", None),
                source_type=getattr(a.source, "source_type", None),
            ),
        )
        for a in articles
    ]
    v_type = determine_verification_type(refs, scope=category, flagged_conflict=cluster.flagged_conflict)
    district = articles[0].district if (articles and articles[0].district) else None
    state = articles[0].state or (articles[0].source.region if articles else None)

    is_dev_only = any(
        getattr(a.source, "source_type", None) == "newsapi_dev_only"
        for a in articles if getattr(a, "source", None)
    )
    created_by_tag = "dev_testing" if is_dev_only else "live_pipeline"

    try:
        priority_score = int(summary_json.get("priority_score", 5))
    except (ValueError, TypeError):
        priority_score = 5
        
    content_type = str(summary_json.get("content_type", "NEWS")).upper().strip()
    if content_type not in ["NEWS", "NEWSLETTER", "PROMOTIONAL", "OPINION", "PRESS_RELEASE", "ANALYSIS", "UNKNOWN"]:
        content_type = "UNKNOWN"

    return Card(
        id=new_id(),
        cluster_id=cluster.id,
        headline=str(summary_json.get("headline") or "")[:255],
        summary=str(summary_json.get("summary") or ""),
        category=category,
        verified_status="draft",
        verification_type=v_type,
        district=district,
        state=state,
        priority_score=priority_score,
        content_type=content_type,
        created_by=created_by_tag,
    )



def _attach_sources(card: Card, articles: list[Article]) -> None:
    seen: set[str] = set()
    for article in articles:
        if article.source_id in seen:
            continue
        seen.add(article.source_id)
        card.sources.append(
            CardSource(
                id=new_id(),
                card_id=card.id,
                source_id=article.source_id,
                article_id=article.id,
                name=article.source.name,
                url=article.url,
                trust_tier=article.source.trust_tier,
            )
        )


def _excerpts(articles: list[Article]) -> str:
    parts = [f"{a.source.name}\n{a.url}\n{a.title}\n{(a.original_text or a.raw_text)[:800]}" for a in articles]
    return "\n\n-----\n\n".join(parts)


def _collect_numbers(articles: list[Article]) -> dict[str, list[float]]:
    """Lightweight numeric harvest for conflict checks (labeled '<n> <word>')."""
    import re

    collected: dict[str, list[float]] = {}
    pattern = re.compile(r"(\d+(?:\.\d+)?)\s+([a-zA-Z]+)")
    for article in articles:
        text = f"{article.title} {article.raw_text}".lower()
        for num, label in pattern.findall(text):
            collected.setdefault(label, []).append(float(num))
    return collected
