# NEWZZ Source-Permission Register (7-Action Granular Model)

> Last audited: `2026-12-09` (`reviewer`: `newzz-compliance-stage1`)
> Runtime code of record: [source_permissions.py](file:///d:/News/apps/worker/worker/source_permissions.py)

Every publisher and feed provider in NEWZZ is governed by explicit, non-overlapping action gates and four separate `store_*` flags (`store_metadata`, `store_rss_excerpt`, `store_article_body`, `store_ai_summary`). No single global flag grants blanket permission.

## Action Definitions

1. **Fetch (`fetch`)**: `True`, `rss_only`, `official_only`, `review_required`, or `False`.
2. **Store (`store_metadata`, `store_rss_excerpt`, `store_article_body`, `store_ai_summary`)**:
   - `store_metadata`: Publisher name, canonical URL, title, timestamps.
   - `store_rss_excerpt`: Exact publisher-provided RSS summary/description.
   - `store_article_body`: Full scraped article text (kept `False` for public redistribution).
   - `store_ai_summary`: AI-generated conditional summary in `cards`.
3. **AI Processing (`ai_processing`)**: LLM/NLP evaluation or fact-checking.
4. **Summarise (`summarise`)**: Multi-source or single-source AI summarization.
5. **Translate (`translate`)**: AI/MT translation of headlines or summaries.
6. **Public Display (`public_display_mode`)**: `attributed_official_with_link`, `verbatim_rss_with_link`, `summary_and_link`, `link_only`, or `withheld`.
7. **Images (`images`)**: `prohibited`, `check_third_party`, `curated_stock_illustrative_only`, or `permitted_with_credit`.

---

## Publisher Matrix

| Publisher | Fetch | Store (Meta / Excerpt / Body / AI) | AI / Summarise / Translate | Verbatim RSS | Public Display | Images | Evidence | Reviewer & Dates |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **PIB** (`www.pib.gov.in`, `pib.gov.in`) | `official_only` | Yes / Yes / **No** / Yes | Yes / Yes / Yes | No | `attributed_official_with_link` | `check_third_party` | PIB website copyright policy permits accurate reproduction of PIB's own material with acknowledgement; excludes third-party content | `newzz-compliance-stage1` (2026-12-09 -> 2027-06-09) |
| **RBI** (`www.rbi.org.in`, `rbi.org.in`) | `official_only` | Yes / Yes / **No** / Yes | Yes / Yes / Yes | No | `attributed_official_with_link` | `check_third_party` | RBI copyright policy permits accurate reproduction with acknowledgement; excludes third-party attachments | `newzz-compliance-stage1` (2026-12-09 -> 2027-06-09) |
| **IMD** (`mausam.imd.gov.in`, `imd.gov.in`, `www.imd.gov.in`) | `official_only` | Yes / Yes / **No** / Yes | Yes / Yes / Yes | No | `attributed_official_with_link` | `check_third_party` | Official weather bulletins/warnings; verify third-party charts/maps separately | `newzz-compliance-stage1` (2026-12-09 -> 2027-06-09) |
| **NDMA Sachet** (`sachet.ndma.gov.in`) | `official_only` | Yes / Yes / **No** / Yes | Yes / Yes / Yes | No | `attributed_official_with_link` | `check_third_party` | Official CAP public disaster alerts with institutional link | `newzz-compliance-stage1` (2026-12-09 -> 2027-06-09) |
| **NASA** (`www.nasa.gov`, `science.nasa.gov`) | `official_only` | Yes / Yes / **No** / Yes | Yes / Yes / Yes | No | `attributed_official_with_link` | `check_third_party` | US Federal Government works public domain (17 U.S.C. § 105); partner visuals excluded | `newzz-compliance-phase3` (2026-12-11 -> 2027-06-11) |
| **USGS** (`earthquake.usgs.gov`, `www.usgs.gov`) | `official_only` | Yes / Yes / **No** / Yes | Yes / Yes / Yes | No | `attributed_official_with_link` | `check_third_party` | US Federal Government seismic hazard feeds public domain (17 U.S.C. § 105) | `newzz-compliance-phase3` (2026-12-11 -> 2027-06-11) |
| **NSF** (`www.nsf.gov`) | `official_only` | Yes / Yes / **No** / Yes | Yes / Yes / Yes | No | `attributed_official_with_link` | `check_third_party` | US Federal Government scientific research news public domain (17 U.S.C. § 105) | `newzz-compliance-phase3` (2026-12-11 -> 2027-06-11) |
| **NIST** (`www.nist.gov`) | `official_only` | Yes / Yes / **No** / Yes | Yes / Yes / Yes | No | `attributed_official_with_link` | `check_third_party` | US Federal Government AI & technology standards news public domain (17 U.S.C. § 105) | `newzz-compliance-phase3` (2026-12-11 -> 2027-06-11) |
| **NOAA** (`www.noaa.gov`) | `official_only` | Yes / Yes / **No** / Yes | Yes / Yes / Yes | No | `attributed_official_with_link` | `check_third_party` | US Federal Government climate & weather releases public domain (17 U.S.C. § 105) | `newzz-compliance-phase3` (2026-12-11 -> 2027-06-11) |
| **TechCrunch** (`techcrunch.com`, `www.techcrunch.com`) | `rss_only` | Yes / Yes / **No** / **No** | **No** / **No** / **No** | **Yes** | `verbatim_rss_with_link` | `prohibited` | TechCrunch RSS terms permit displaying feed content verbatim with attribution + link, and prohibit modifying feed content or inserting ads | `newzz-compliance-stage1` (2026-12-09 -> 2027-03-09) |
| **The Hindu** (`thehindu.com`, `www.thehindu.com`) | `review_required` | Yes / Yes / **No** / **No** | **No** / **No** / **No** | No | `link_only` | `prohibited` | Commercial republication/AI summarization requires written license | `newzz-compliance-stage1` (2026-12-09 -> 2027-01-09) |
| **Times of India** (`timesofindia.indiatimes.com`) | `review_required` | Yes / Yes / **No** / **No** | **No** / **No** / **No** | No | `link_only` | `prohibited` | Personal-use RSS terms; AI reuse/republicaton requires license | `newzz-compliance-stage1` (2026-12-09 -> 2027-01-09) |
| **BBC News** (`bbc.com`, `bbc.co.uk`, `feeds.bbci.co.uk`) | `review_required` | Yes / Yes / **No** / **No** | **No** / **No** / **No** | No | `link_only` | `prohibited` | Non-commercial personal RSS rules; commercial app summaries require license | `newzz-compliance-stage1` (2026-12-09 -> 2027-01-09) |
| **Currents News API** | `False` | Yes / **No** / **No** / **No** | **No** / **No** / **No** | No | `withheld` | `prohibited` | Free tier FAQ excludes end-user AI summaries/derivative apps without separate commercial rights (`ALLOW_CURRENTS_PUBLIC=1` off by default) | `newzz-compliance-stage1` (2026-12-09 -> 2027-01-09) |
| **NewsData.io** | `False` | Yes / **No** / **No** / **No** | **No** / **No** / **No** | No | `withheld` | `prohibited` | Free plan excludes publisher copyright transfer/AI derivative reuse (`ALLOW_NEWSDATA_PUBLIC=1` off by default) | `newzz-compliance-stage1` (2026-12-09 -> 2027-01-09) |
| **Google News RSS** (`news.google.com`) | `False` | **No** / **No** / **No** / **No** | **No** / **No** / **No** | No | `withheld` | `prohibited` | Wrapper URLs obscure direct publisher provenance | `newzz-compliance-stage1` (2026-12-09 -> 2027-01-09) |
