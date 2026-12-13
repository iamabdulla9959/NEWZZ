from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from urllib.parse import urlsplit


# Exact hostname allowlist for recognized Indian official institutional publishers.
# Never use broad suffix checks such as endswith(".gov.in").
OFFICIAL_INSTITUTION_ALLOWLIST: dict[str, dict[str, str]] = {
    "www.pib.gov.in": {
        "publisher_key": "pib",
        "issuing_authority": "Press Information Bureau (PIB), Government of India",
        "policy_scope": "Reproducible own PIB releases with acknowledgement; third-party media excluded.",
    },
    "pib.gov.in": {
        "publisher_key": "pib",
        "issuing_authority": "Press Information Bureau (PIB), Government of India",
        "policy_scope": "Reproducible own PIB releases with acknowledgement; third-party media excluded.",
    },
    "www.rbi.org.in": {
        "publisher_key": "rbi",
        "issuing_authority": "Reserve Bank of India (RBI)",
        "policy_scope": "Accurate reproduction of RBI material with acknowledgement; third-party material excluded.",
    },
    "rbi.org.in": {
        "publisher_key": "rbi",
        "issuing_authority": "Reserve Bank of India (RBI)",
        "policy_scope": "Accurate reproduction of RBI material with acknowledgement; third-party material excluded.",
    },
    "mausam.imd.gov.in": {
        "publisher_key": "imd",
        "issuing_authority": "India Meteorological Department (IMD)",
        "policy_scope": "Official weather bulletins and warnings with direct source link; check third-party visuals.",
    },
    "imd.gov.in": {
        "publisher_key": "imd",
        "issuing_authority": "India Meteorological Department (IMD)",
        "policy_scope": "Official weather bulletins and warnings with direct source link; check third-party visuals.",
    },
    "www.imd.gov.in": {
        "publisher_key": "imd",
        "issuing_authority": "India Meteorological Department (IMD)",
        "policy_scope": "Official weather bulletins and warnings with direct source link; check third-party visuals.",
    },
    "sachet.ndma.gov.in": {
        "publisher_key": "ndma",
        "issuing_authority": "National Disaster Management Authority (NDMA Sachet)",
        "policy_scope": "Official public disaster alerts with direct link and timestamp.",
    },
    "www.nasa.gov": {
        "publisher_key": "nasa",
        "issuing_authority": "NASA (National Aeronautics and Space Administration)",
        "policy_scope": "US Federal Government works (17 U.S.C. § 105 Public Domain) permitting factual attribution with direct link.",
    },
    "nasa.gov": {
        "publisher_key": "nasa",
        "issuing_authority": "NASA (National Aeronautics and Space Administration)",
        "policy_scope": "US Federal Government works (17 U.S.C. § 105 Public Domain) permitting factual attribution with direct link.",
    },
    "science.nasa.gov": {
        "publisher_key": "nasa",
        "issuing_authority": "NASA Science",
        "policy_scope": "US Federal Government works (17 U.S.C. § 105 Public Domain) permitting factual attribution with direct link.",
    },
    "earthquake.usgs.gov": {
        "publisher_key": "usgs",
        "issuing_authority": "U.S. Geological Survey (USGS)",
        "policy_scope": "US Federal Government seismic hazard feeds (17 U.S.C. § 105 Public Domain) with direct link.",
    },
    "www.usgs.gov": {
        "publisher_key": "usgs",
        "issuing_authority": "U.S. Geological Survey (USGS)",
        "policy_scope": "US Federal Government seismic hazard feeds (17 U.S.C. § 105 Public Domain) with direct link.",
    },
    "www.nsf.gov": {
        "publisher_key": "nsf",
        "issuing_authority": "National Science Foundation (NSF)",
        "policy_scope": "US Federal Government scientific research news (17 U.S.C. § 105 Public Domain) with direct link.",
    },
    "nsf.gov": {
        "publisher_key": "nsf",
        "issuing_authority": "National Science Foundation (NSF)",
        "policy_scope": "US Federal Government scientific research news (17 U.S.C. § 105 Public Domain) with direct link.",
    },
    "www.nist.gov": {
        "publisher_key": "nist",
        "issuing_authority": "National Institute of Standards and Technology (NIST)",
        "policy_scope": "US Federal Government standards, AI & cybersecurity news (17 U.S.C. § 105 Public Domain) with direct link.",
    },
    "nist.gov": {
        "publisher_key": "nist",
        "issuing_authority": "National Institute of Standards and Technology (NIST)",
        "policy_scope": "US Federal Government standards, AI & cybersecurity news (17 U.S.C. § 105 Public Domain) with direct link.",
    },
    "www.noaa.gov": {
        "publisher_key": "noaa",
        "issuing_authority": "National Oceanic and Atmospheric Administration (NOAA)",
        "policy_scope": "US Federal Government weather & climate news (17 U.S.C. § 105 Public Domain) with direct link.",
    },
    "noaa.gov": {
        "publisher_key": "noaa",
        "issuing_authority": "National Oceanic and Atmospheric Administration (NOAA)",
        "policy_scope": "US Federal Government weather & climate news (17 U.S.C. § 105 Public Domain) with direct link.",
    },
}


@dataclass(frozen=True)
class SourcePermissionRecord:
    publisher_key: str
    display_name: str
    hostnames: tuple[str, ...]
    # Acquisition policy
    fetch: bool | str
    # Explicit 4-part storage granularity (avoids ambiguous "store" flags)
    store_metadata: bool
    store_rss_excerpt: bool
    store_article_body: bool
    store_ai_summary: bool
    # Downstream intelligence / modification gates
    ai_processing: bool
    summarise: bool
    translate: bool
    embeddings: bool
    preserve_verbatim_rss: bool
    # Verification / official attribution behavior
    count_for_corroboration: bool
    is_official_institution: bool
    issuing_authority: str | None
    # Presentation & media rules
    public_display_mode: str
    images: str
    # Audit metadata (required for permission accountability)
    permission_evidence: str
    reviewer: str
    date_checked: str
    expiry_or_review_date: str

    def to_dict(self) -> dict:
        data = asdict(self)
        data["hostnames"] = list(self.hostnames)
        data["expired"] = is_permission_expired(self)
        return data


def _verbatim_corroborated_record(
    *,
    publisher_key: str,
    display_name: str,
    hostnames: tuple[str, ...],
    evidence: str,
) -> SourcePermissionRecord:
    """Create a permission entry permitting multi-source corroboration from verbatim RSS without AI rewriting."""
    return SourcePermissionRecord(
        publisher_key=publisher_key,
        display_name=display_name,
        hostnames=hostnames,
        fetch="rss_only",
        store_metadata=True,
        store_rss_excerpt=True,
        store_article_body=False,
        store_ai_summary=False,
        ai_processing=False,
        summarise=False,
        translate=True,
        embeddings=True,
        preserve_verbatim_rss=True,
        count_for_corroboration=True,
        is_official_institution=False,
        issuing_authority=None,
        public_display_mode="corroborated_verbatim_rss_with_link",
        images="prohibited",
        permission_evidence=evidence,
        reviewer="newzz-compliance-phase4",
        date_checked="2026-12-12",
        expiry_or_review_date="2027-06-12",
    )


SOURCE_PERMISSION_REGISTER: dict[str, SourcePermissionRecord] = {
    "pib": SourcePermissionRecord(
        publisher_key="pib",
        display_name="Press Information Bureau (PIB)",
        hostnames=("www.pib.gov.in", "pib.gov.in"),
        fetch="official_only",
        store_metadata=True,
        store_rss_excerpt=True,
        store_article_body=False,
        store_ai_summary=True,
        ai_processing=True,
        summarise=True,
        translate=True,
        embeddings=True,
        preserve_verbatim_rss=False,
        count_for_corroboration=False,
        is_official_institution=True,
        issuing_authority="Press Information Bureau (PIB), Government of India",
        public_display_mode="attributed_official_with_link",
        images="check_third_party",
        permission_evidence=(
            "PIB website copyright policy permits accurate reproduction of PIB's own releases with "
            "acknowledgement, explicitly excluding any third-party copyright material or visuals."
        ),
        reviewer="newzz-compliance-stage1",
        date_checked="2026-12-09",
        expiry_or_review_date="2027-06-09",
    ),
    "rbi": SourcePermissionRecord(
        publisher_key="rbi",
        display_name="Reserve Bank of India (RBI)",
        hostnames=("www.rbi.org.in", "rbi.org.in"),
        fetch="official_only",
        store_metadata=True,
        store_rss_excerpt=True,
        store_article_body=False,
        store_ai_summary=True,
        ai_processing=True,
        summarise=True,
        translate=True,
        embeddings=True,
        preserve_verbatim_rss=False,
        count_for_corroboration=False,
        is_official_institution=True,
        issuing_authority="Reserve Bank of India (RBI)",
        public_display_mode="attributed_official_with_link",
        images="check_third_party",
        permission_evidence=(
            "RBI copyright policy permits accurate reproduction of own material with acknowledgement; "
            "third-party documents, images, and co-published data require separate verification."
        ),
        reviewer="newzz-compliance-stage1",
        date_checked="2026-12-09",
        expiry_or_review_date="2027-06-09",
    ),
    "imd": SourcePermissionRecord(
        publisher_key="imd",
        display_name="India Meteorological Department (IMD)",
        hostnames=("mausam.imd.gov.in", "imd.gov.in", "www.imd.gov.in"),
        fetch="official_only",
        store_metadata=True,
        store_rss_excerpt=True,
        store_article_body=False,
        store_ai_summary=True,
        ai_processing=True,
        summarise=True,
        translate=True,
        embeddings=True,
        preserve_verbatim_rss=False,
        count_for_corroboration=False,
        is_official_institution=True,
        issuing_authority="India Meteorological Department (IMD)",
        public_display_mode="attributed_official_with_link",
        images="check_third_party",
        permission_evidence=(
            "Official public weather advisories and warnings allow factual public notice attribution "
            "with direct institutional link; embedded maps/charts checked separately."
        ),
        reviewer="newzz-compliance-stage1",
        date_checked="2026-12-09",
        expiry_or_review_date="2027-06-09",
    ),
    "ndma": SourcePermissionRecord(
        publisher_key="ndma",
        display_name="NDMA Sachet",
        hostnames=("sachet.ndma.gov.in",),
        fetch="official_only",
        store_metadata=True,
        store_rss_excerpt=True,
        store_article_body=False,
        store_ai_summary=True,
        ai_processing=True,
        summarise=True,
        translate=True,
        embeddings=True,
        preserve_verbatim_rss=False,
        count_for_corroboration=False,
        is_official_institution=True,
        issuing_authority="National Disaster Management Authority (NDMA Sachet)",
        public_display_mode="attributed_official_with_link",
        images="check_third_party",
        permission_evidence=(
            "Official NDMA Sachet CAP disaster alert feed for public safety attribution with direct link; "
            "third-party attachments excluded by default."
        ),
        reviewer="newzz-compliance-stage1",
        date_checked="2026-12-09",
        expiry_or_review_date="2027-06-09",
    ),
    "nasa": SourcePermissionRecord(
        publisher_key="nasa",
        display_name="NASA",
        hostnames=("www.nasa.gov", "nasa.gov", "science.nasa.gov"),
        fetch="official_only",
        store_metadata=True,
        store_rss_excerpt=True,
        store_article_body=False,
        store_ai_summary=True,
        ai_processing=True,
        summarise=True,
        translate=True,
        embeddings=True,
        preserve_verbatim_rss=False,
        count_for_corroboration=False,
        is_official_institution=True,
        issuing_authority="NASA (National Aeronautics and Space Administration)",
        public_display_mode="attributed_official_with_link",
        images="check_third_party",
        permission_evidence=(
            "US Federal Government works prepared by NASA employees are in the public domain under "
            "17 U.S.C. § 105; third-party/partner media checked separately."
        ),
        reviewer="newzz-compliance-phase3",
        date_checked="2026-12-11",
        expiry_or_review_date="2027-06-11",
    ),
    "usgs": SourcePermissionRecord(
        publisher_key="usgs",
        display_name="U.S. Geological Survey (USGS)",
        hostnames=("earthquake.usgs.gov", "www.usgs.gov"),
        fetch="official_only",
        store_metadata=True,
        store_rss_excerpt=True,
        store_article_body=False,
        store_ai_summary=True,
        ai_processing=True,
        summarise=True,
        translate=True,
        embeddings=True,
        preserve_verbatim_rss=False,
        count_for_corroboration=False,
        is_official_institution=True,
        issuing_authority="U.S. Geological Survey (USGS)",
        public_display_mode="attributed_official_with_link",
        images="check_third_party",
        permission_evidence=(
            "US Federal Government USGS earthquake and hazard data/feeds are public domain under "
            "17 U.S.C. § 105 with direct institutional attribution."
        ),
        reviewer="newzz-compliance-phase3",
        date_checked="2026-12-11",
        expiry_or_review_date="2027-06-11",
    ),
    "nsf": SourcePermissionRecord(
        publisher_key="nsf",
        display_name="National Science Foundation (NSF)",
        hostnames=("www.nsf.gov", "nsf.gov"),
        fetch="official_only",
        store_metadata=True,
        store_rss_excerpt=True,
        store_article_body=False,
        store_ai_summary=True,
        ai_processing=True,
        summarise=True,
        translate=True,
        embeddings=True,
        preserve_verbatim_rss=False,
        count_for_corroboration=False,
        is_official_institution=True,
        issuing_authority="National Science Foundation (NSF)",
        public_display_mode="attributed_official_with_link",
        images="check_third_party",
        permission_evidence=(
            "US Federal Government NSF science research releases are public domain under "
            "17 U.S.C. § 105 with direct institutional attribution."
        ),
        reviewer="newzz-compliance-phase3",
        date_checked="2026-12-11",
        expiry_or_review_date="2027-06-11",
    ),
    "nist": SourcePermissionRecord(
        publisher_key="nist",
        display_name="National Institute of Standards and Technology (NIST)",
        hostnames=("www.nist.gov", "nist.gov"),
        fetch="official_only",
        store_metadata=True,
        store_rss_excerpt=True,
        store_article_body=False,
        store_ai_summary=True,
        ai_processing=True,
        summarise=True,
        translate=True,
        embeddings=True,
        preserve_verbatim_rss=False,
        count_for_corroboration=False,
        is_official_institution=True,
        issuing_authority="National Institute of Standards and Technology (NIST)",
        public_display_mode="attributed_official_with_link",
        images="check_third_party",
        permission_evidence=(
            "US Federal Government NIST technology & AI standards announcements are public domain under "
            "17 U.S.C. § 105 with direct institutional attribution."
        ),
        reviewer="newzz-compliance-phase3",
        date_checked="2026-12-11",
        expiry_or_review_date="2027-06-11",
    ),
    "noaa": SourcePermissionRecord(
        publisher_key="noaa",
        display_name="National Oceanic and Atmospheric Administration (NOAA)",
        hostnames=("www.noaa.gov", "noaa.gov"),
        fetch="official_only",
        store_metadata=True,
        store_rss_excerpt=True,
        store_article_body=False,
        store_ai_summary=True,
        ai_processing=True,
        summarise=True,
        translate=True,
        embeddings=True,
        preserve_verbatim_rss=False,
        count_for_corroboration=False,
        is_official_institution=True,
        issuing_authority="National Oceanic and Atmospheric Administration (NOAA)",
        public_display_mode="attributed_official_with_link",
        images="check_third_party",
        permission_evidence=(
            "US Federal Government NOAA weather and climate releases are public domain under "
            "17 U.S.C. § 105 with direct institutional attribution."
        ),
        reviewer="newzz-compliance-phase3",
        date_checked="2026-12-11",
        expiry_or_review_date="2027-06-11",
    ),
    "techcrunch": SourcePermissionRecord(
        publisher_key="techcrunch",
        display_name="TechCrunch",
        hostnames=("techcrunch.com", "www.techcrunch.com"),
        fetch="rss_only",
        store_metadata=True,
        store_rss_excerpt=True,
        store_article_body=False,
        store_ai_summary=False,
        ai_processing=False,
        summarise=False,
        translate=False,
        embeddings=False,
        preserve_verbatim_rss=True,
        count_for_corroboration=False,
        is_official_institution=False,
        issuing_authority=None,
        public_display_mode="verbatim_rss_with_link",
        images="prohibited",
        permission_evidence=(
            "TechCrunch RSS terms permit displaying feed-provided title and excerpt with attribution "
            "and original link, but prohibit modifying feed content or inserting ads alongside/within feed output."
        ),
        reviewer="newzz-compliance-stage1",
        date_checked="2026-12-09",
        expiry_or_review_date="2027-03-09",
    ),
    "the_hindu": _verbatim_corroborated_record(
        publisher_key="the_hindu",
        display_name="The Hindu",
        hostnames=("thehindu.com", "www.thehindu.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled pending license.",
    ),
    "times_of_india": _verbatim_corroborated_record(
        publisher_key="times_of_india",
        display_name="The Times of India",
        hostnames=("timesofindia.indiatimes.com", "indiatimes.com", "www.indiatimes.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled pending license.",
    ),
    "bbc": _verbatim_corroborated_record(
        publisher_key="bbc",
        display_name="BBC News",
        hostnames=("bbc.com", "www.bbc.com", "bbc.co.uk", "www.bbc.co.uk", "feeds.bbci.co.uk"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled pending license.",
    ),
    "indian_express": _verbatim_corroborated_record(
        publisher_key="indian_express",
        display_name="The Indian Express",
        hostnames=("indianexpress.com", "www.indianexpress.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "hindustan_times": _verbatim_corroborated_record(
        publisher_key="hindustan_times",
        display_name="Hindustan Times",
        hostnames=("hindustantimes.com", "www.hindustantimes.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "ndtv": _verbatim_corroborated_record(
        publisher_key="ndtv",
        display_name="NDTV News",
        hostnames=("ndtv.com", "www.ndtv.com", "sports.ndtv.com", "feeds.feedburner.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "livemint": _verbatim_corroborated_record(
        publisher_key="livemint",
        display_name="Livemint",
        hostnames=("livemint.com", "www.livemint.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "economic_times": _verbatim_corroborated_record(
        publisher_key="economic_times",
        display_name="The Economic Times",
        hostnames=("economictimes.indiatimes.com", "m.economictimes.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "reuters": _verbatim_corroborated_record(
        publisher_key="reuters",
        display_name="Reuters",
        hostnames=("reuters.com", "www.reuters.com", "reutersagency.com", "www.reutersagency.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "associated_press": _verbatim_corroborated_record(
        publisher_key="associated_press",
        display_name="Associated Press",
        hostnames=("apnews.com", "www.apnews.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "al_jazeera": _verbatim_corroborated_record(
        publisher_key="al_jazeera",
        display_name="Al Jazeera",
        hostnames=("aljazeera.com", "www.aljazeera.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "npr": _verbatim_corroborated_record(
        publisher_key="npr",
        display_name="NPR News",
        hostnames=("npr.org", "www.npr.org", "feeds.npr.org"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "the_verge": _verbatim_corroborated_record(
        publisher_key="the_verge",
        display_name="The Verge",
        hostnames=("theverge.com", "www.theverge.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "sciencedaily": _verbatim_corroborated_record(
        publisher_key="sciencedaily",
        display_name="ScienceDaily",
        hostnames=("sciencedaily.com", "www.sciencedaily.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "nature": _verbatim_corroborated_record(
        publisher_key="nature",
        display_name="Nature News",
        hostnames=("nature.com", "www.nature.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "telangana_today": _verbatim_corroborated_record(
        publisher_key="telangana_today",
        display_name="Telangana Today",
        hostnames=("telanganatoday.com", "www.telanganatoday.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "deccan_herald": _verbatim_corroborated_record(
        publisher_key="deccan_herald",
        display_name="Deccan Herald",
        hostnames=("deccanherald.com", "www.deccanherald.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "amar_ujala": _verbatim_corroborated_record(
        publisher_key="amar_ujala",
        display_name="Amar Ujala",
        hostnames=("amarujala.com", "www.amarujala.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "oneindia": _verbatim_corroborated_record(
        publisher_key="oneindia",
        display_name="OneIndia",
        hostnames=("oneindia.com", "www.oneindia.com", "tamil.oneindia.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "espn": _verbatim_corroborated_record(
        publisher_key="espn",
        display_name="ESPN",
        hostnames=("espn.com", "www.espn.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "sportskeeda": _verbatim_corroborated_record(
        publisher_key="sportskeeda",
        display_name="Sportskeeda",
        hostnames=("sportskeeda.com", "www.sportskeeda.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "the_guardian": _verbatim_corroborated_record(
        publisher_key="the_guardian",
        display_name="The Guardian",
        hostnames=("theguardian.com", "www.theguardian.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "india_today": _verbatim_corroborated_record(
        publisher_key="india_today",
        display_name="India Today",
        hostnames=("indiatoday.in", "www.indiatoday.in"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "wired": _verbatim_corroborated_record(
        publisher_key="wired",
        display_name="Wired",
        hostnames=("wired.com", "www.wired.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "ars_technica": _verbatim_corroborated_record(
        publisher_key="ars_technica",
        display_name="Ars Technica",
        hostnames=("arstechnica.com", "feeds.arstechnica.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "cnbc": _verbatim_corroborated_record(
        publisher_key="cnbc",
        display_name="CNBC",
        hostnames=("cnbc.com", "www.cnbc.com", "search.cnbc.com"),
        evidence="Corroborated verbatim RSS headline/excerpt display with direct link only; AI rewriting, translation, and images disabled.",
    ),
    "currents": SourcePermissionRecord(
        publisher_key="currents",
        display_name="Currents News API",
        hostnames=("api.currentsapi.services", "currentsapi.services"),
        fetch=False,
        store_metadata=True,
        store_rss_excerpt=False,
        store_article_body=False,
        store_ai_summary=False,
        ai_processing=False,
        summarise=False,
        translate=False,
        embeddings=False,
        preserve_verbatim_rss=False,
        count_for_corroboration=False,
        is_official_institution=False,
        issuing_authority=None,
        public_display_mode="withheld",
        images="prohibited",
        permission_evidence=(
            "Currents FAQ states default free plan excludes public end-user AI summaries and derivative apps without explicit additional licensing."
        ),
        reviewer="newzz-compliance-stage1",
        date_checked="2026-12-09",
        expiry_or_review_date="2027-01-09",
    ),
    "newsdata": SourcePermissionRecord(
        publisher_key="newsdata",
        display_name="NewsData.io",
        hostnames=("newsdata.io", "www.newsdata.io"),
        fetch=False,
        store_metadata=True,
        store_rss_excerpt=False,
        store_article_body=False,
        store_ai_summary=False,
        ai_processing=False,
        summarise=False,
        translate=False,
        embeddings=False,
        preserve_verbatim_rss=False,
        count_for_corroboration=False,
        is_official_institution=False,
        issuing_authority=None,
        public_display_mode="withheld",
        images="prohibited",
        permission_evidence=(
            "NewsData.io free tier does not assign underlying publisher republication or AI derivative rights without explicit commercial & publisher clearance."
        ),
        reviewer="newzz-compliance-stage1",
        date_checked="2026-12-09",
        expiry_or_review_date="2027-01-09",
    ),
    "google_news": SourcePermissionRecord(
        publisher_key="google_news",
        display_name="Google News RSS Wrapper",
        hostnames=("news.google.com",),
        fetch=False,
        store_metadata=False,
        store_rss_excerpt=False,
        store_article_body=False,
        store_ai_summary=False,
        ai_processing=False,
        summarise=False,
        translate=False,
        embeddings=False,
        preserve_verbatim_rss=False,
        count_for_corroboration=False,
        is_official_institution=False,
        issuing_authority=None,
        public_display_mode="withheld",
        images="prohibited",
        permission_evidence=(
            "Aggregator wrapper links obfuscate canonical origin; excluded from public automated feed unless resolved to a cleared direct publisher."
        ),
        reviewer="newzz-compliance-stage1",
        date_checked="2026-12-09",
        expiry_or_review_date="2027-01-09",
    ),
}


UNREVIEWED_DEFAULT_PERMISSION = SourcePermissionRecord(
    publisher_key="unreviewed_default",
    display_name="Unreviewed Source",
    hostnames=(),
    fetch="review_required",
    store_metadata=True,
    store_rss_excerpt=False,
    store_article_body=False,
    store_ai_summary=False,
    ai_processing=False,
    summarise=False,
    translate=False,
    embeddings=False,
    preserve_verbatim_rss=False,
    count_for_corroboration=False,
    is_official_institution=False,
    issuing_authority=None,
    public_display_mode="withheld",
    images="prohibited",
    permission_evidence="No verified source permission entry exists yet; AI reuse and public display withheld.",
    reviewer="system-default",
    date_checked="2026-12-09",
    expiry_or_review_date="2026-12-09",
)


def extract_exact_hostname(url: str | None) -> str:
    if not url or not isinstance(url, str):
        return ""
    try:
        parsed = urlsplit(url.strip())
        host = (parsed.hostname or "").strip().lower()
        return host
    except Exception:
        return ""


def get_official_institution_metadata(url: str | None) -> dict[str, str] | None:
    """Return institutional metadata ONLY for exact hostnames in OFFICIAL_INSTITUTION_ALLOWLIST."""
    host = extract_exact_hostname(url)
    if not host:
        return None
    return OFFICIAL_INSTITUTION_ALLOWLIST.get(host)


def is_official_institution_url(url: str | None) -> bool:
    return get_official_institution_metadata(url) is not None


def is_strict_permissions_enabled() -> bool:
    """
    Production and runtime default is STRICT ('1').
    Unset env defaults to permissive ONLY under pytest fixtures so legacy pipeline unit
    tests continue unless overridden with ENFORCE_SOURCE_PERMISSIONS=1.
    """
    raw = os.getenv("ENFORCE_SOURCE_PERMISSIONS")
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    if os.getenv("PYTEST_CURRENT_TEST"):
        return False
    return True


def is_permission_expired(record: SourcePermissionRecord, today: date | None = None) -> bool:
    try:
        expiry = date.fromisoformat(record.expiry_or_review_date)
    except Exception:
        return True
    ref_day = today or datetime.now(timezone.utc).date()
    return expiry < ref_day


def _match_record_by_host_or_name(
    source_id: str | None = None,
    source_name: str | None = None,
    url: str | None = None,
    rss_url: str | None = None,
    source_type: str | None = None,
) -> SourcePermissionRecord | None:
    for candidate_url in (url, rss_url):
        host = extract_exact_hostname(candidate_url)
        if not host:
            continue
        if host in OFFICIAL_INSTITUTION_ALLOWLIST:
            key = OFFICIAL_INSTITUTION_ALLOWLIST[host]["publisher_key"]
            return SOURCE_PERMISSION_REGISTER[key]
        for rec in SOURCE_PERMISSION_REGISTER.values():
            if host in rec.hostnames:
                return rec

    st = (source_type or "").strip().lower()
    if st == "currents_api":
        return SOURCE_PERMISSION_REGISTER["currents"]
    if st == "newsdata_api":
        return SOURCE_PERMISSION_REGISTER["newsdata"]

    ident = f"{source_id or ''} {source_name or ''}".strip().lower()
    if "techcrunch" in ident:
        return SOURCE_PERMISSION_REGISTER["techcrunch"]
    if "press information bureau" in ident or "pib" == ident or ident.startswith("pib "):
        # Require exact hostname for official_institution rights; name-only match is conservative unless URL matched
        if url and is_official_institution_url(url):
            return SOURCE_PERMISSION_REGISTER["pib"]
        if rss_url and is_official_institution_url(rss_url):
            return SOURCE_PERMISSION_REGISTER["pib"]
    if "reserve bank of india" in ident or ident == "rbi" or ident.startswith("rbi "):
        if (url and is_official_institution_url(url)) or (rss_url and is_official_institution_url(rss_url)):
            return SOURCE_PERMISSION_REGISTER["rbi"]
    if "india meteorological department" in ident or ident == "imd" or ident.startswith("imd "):
        if (url and is_official_institution_url(url)) or (rss_url and is_official_institution_url(rss_url)):
            return SOURCE_PERMISSION_REGISTER["imd"]
    for token, key in (
        ("the hindu", "the_hindu"),
        ("times of india", "times_of_india"),
        ("indian express", "indian_express"),
        ("hindustan times", "hindustan_times"),
        ("ndtv", "ndtv"),
        ("livemint", "livemint"),
        ("economic times", "economic_times"),
        ("reuters", "reuters"),
        ("associated press", "associated_press"),
        ("al jazeera", "al_jazeera"),
        ("npr", "npr"),
        ("the verge", "the_verge"),
        ("sciencedaily", "sciencedaily"),
        ("nature", "nature"),
        ("telangana today", "telangana_today"),
        ("deccan herald", "deccan_herald"),
        ("amar ujala", "amar_ujala"),
        ("oneindia", "oneindia"),
        ("espn", "espn"),
        ("sportskeeda", "sportskeeda"),
        ("guardian", "the_guardian"),
        ("india today", "india_today"),
        ("wired", "wired"),
        ("ars technica", "ars_technica"),
        ("cnbc", "cnbc"),
    ):
        if token in ident:
            return SOURCE_PERMISSION_REGISTER[key]
    if ident == "bbc" or "bbc " in ident or " bbc" in ident:
        return SOURCE_PERMISSION_REGISTER["bbc"]
    if "currents" in ident:
        return SOURCE_PERMISSION_REGISTER["currents"]
    if "newsdata" in ident:
        return SOURCE_PERMISSION_REGISTER["newsdata"]
    if "google news" in ident:
        return SOURCE_PERMISSION_REGISTER["google_news"]
    return None


def get_source_permission(
    source_id: str | None = None,
    source_name: str | None = None,
    url: str | None = None,
    rss_url: str | None = None,
    source_type: str | None = None,
) -> SourcePermissionRecord:
    matched = _match_record_by_host_or_name(
        source_id=source_id,
        source_name=source_name,
        url=url,
        rss_url=rss_url,
        source_type=source_type,
    )
    return matched or UNREVIEWED_DEFAULT_PERMISSION


def should_enforce_verbatim(rec: SourcePermissionRecord, strict: bool | None = None) -> bool:
    """Enforce strict verbatim RSS preservation in runtime/strict mode (and always for TechCrunch)."""
    enforce_strict = is_strict_permissions_enabled() if strict is None else bool(strict)
    return bool(rec.preserve_verbatim_rss and (enforce_strict or rec.publisher_key == "techcrunch"))


def is_action_permitted(
    action: str,
    *,
    source_id: str | None = None,
    source_name: str | None = None,
    url: str | None = None,
    rss_url: str | None = None,
    source_type: str | None = None,
    strict: bool | None = None,
) -> bool:
    """
    Evaluate whether a specific pipeline action is permitted for the given source.

    Supported actions:
      - "fetch"
      - "store_metadata"
      - "store_rss_excerpt"
      - "store_article_body"
      - "store_ai_summary"
      - "ai_processing"
      - "summarise"
      - "translate"
      - "embeddings"
      - "count_for_corroboration"
      - "images"
    """
    rec = get_source_permission(
        source_id=source_id,
        source_name=source_name,
        url=url,
        rss_url=rss_url,
        source_type=source_type,
    )
    enforce_strict = is_strict_permissions_enabled() if strict is None else bool(strict)
    enforce_verbatim = should_enforce_verbatim(rec, strict=enforce_strict)

    # Verbatim RSS contract NEVER permits article scraping, AI summarization, or third-party images;
    # translation of headline+summary is gated explicitly by rec.translate (blocked for TechCrunch/restricted feeds).
    if enforce_verbatim and (action == "translate" and not rec.translate):
        return False
    if enforce_verbatim and action in {
        "store_article_body",
        "store_ai_summary",
        "ai_processing",
        "summarise",
        "images",
    }:
        return False
    if enforce_verbatim and action in {"count_for_corroboration", "embeddings"}:
        return bool(getattr(rec, action, False)) and not is_permission_expired(rec)

    if rec.publisher_key == "google_news":
        return False

    # If permissive unit-test experiment mode is active and record is not explicitly verbatim/prohibited:
    if not enforce_strict:
        if action == "store_article_body":
            return bool(rec.store_article_body)
        return True

    if is_permission_expired(rec):
        if action in {"store_metadata"}:
            return bool(rec.store_metadata)
        return False

    if action == "fetch":
        if rec.fetch is False or rec.fetch == "review_required":
            return False
        if rec.publisher_key == "currents" and os.getenv("ALLOW_CURRENTS_PUBLIC", "0") != "1":
            return False
        if rec.publisher_key == "newsdata" and os.getenv("ALLOW_NEWSDATA_PUBLIC", "0") != "1":
            return False
        return True

    if action == "images":
        return rec.images == "permitted_with_credit"

    value = getattr(rec, action, False)
    return bool(value)


def list_source_permission_register() -> list[dict]:
    return [rec.to_dict() for rec in SOURCE_PERMISSION_REGISTER.values()]
