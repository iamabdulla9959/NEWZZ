# Phase 5 regional coverage report

Date: 2026-12-09. The source table is a registry, not proof of working coverage. It has 622 active source rows; 170 have an RSS URL, of which 154 are direct/non-Google RSS and 16 are Google aggregator URLs. 452 active rows have no RSS URL. The schema has no source language or per-source successful-poll timestamp. The latest global worker-run record is dated 2026-09-16, so per-region freshness cannot be established.

State and UT counts below are active registry rows, not verified active publishers, healthy feeds, or eligible local articles. Zero means no matching row under the current registry labels; it does not establish absence of news.

| Region | Registry rows | Region | Registry rows |
|---|---:|---|---:|
| Andhra Pradesh | 8 | Arunachal Pradesh | 10 |
| Assam | 0 | Bihar | 4 |
| Chhattisgarh | 5 | Goa | 9 |
| Gujarat | 5 | Haryana | 3 |
| Himachal Pradesh | 5 | Jharkhand | 3 |
| Karnataka | 1 | Kerala | 2 |
| Madhya Pradesh | 6 | Maharashtra | 3 |
| Manipur | 2 | Meghalaya | 4 |
| Mizoram | 4 | Nagaland | 7 |
| Odisha | 4 | Punjab | 7 |
| Rajasthan | 5 | Sikkim | 7 |
| Tamil Nadu | 3 | Telangana | 1 |
| Tripura | 6 | Uttar Pradesh | 4 |
| Uttarakhand | 2 | West Bengal | 3 |
| Andaman and Nicobar Islands | 5 | Chandigarh | 1 |
| Dadra and Nagar Haveli | 7 | Daman and Diu | Not separately classified |
| Delhi | 1 | Jammu and Kashmir | 5 |
| Ladakh | 5 | Lakshadweep | 2 |
| Puducherry | 6 |  |  |

Large portions of the registry are marked unspecified (449 rows) or national (16). Registry state coverage must not be conflated with feed health. Current database snapshot had 4,924 eligible clusters, 3,982 pending-review cards, and zero published cards. No feed was added by this audit.

Official feed probes: PIB press-release RSS returned HTTP 200 XML (0 entries at probe time); RBI press releases and notifications returned HTTP 200 with 10 entries each; IMD district nowcast returned HTTP 200 XML with 100 entries. A guessed SACHET RSS URL returned HTML and was rejected; SACHET requires a region/identifier-derived CAP feed. Do not integrate a guessed endpoint. Primary-source references: [PIB RSS](https://www.pib.gov.in/ViewRss.aspx?lang=1&reg=1), [RBI RSS](https://www.rbi.org.in/Scripts/rss.aspx), [IMD API portal](https://api.imd.gov.in/public/), [IMD API reference](https://mausam.imd.gov.in/imd_latest/contents/api.pdf), [SACHET feed portal](https://sachet.ndma.gov.in/CapFeed), [SACHET integration guide](https://sachet.ndma.gov.in/docs/Integration_Guide_For_Agencies.pdf).

## Release decision

Regional freshness, language coverage, source independence, duplicate rate, and eligible local article counts are not measurable per region with current telemetry. Coverage is not release-ready. Add monitored source-poll outcomes and normalized state/language metadata before presenting this as a coverage dashboard.
