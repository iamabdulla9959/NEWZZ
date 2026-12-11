# Phase 5 translation status

Date: 2026-12-09. No language has been certified as production-quality by this audit. The API now distinguishes selectable, provider-configured, operational, quality-validated, and human-review states. Provider credentials being present only makes translation experimental; it is not a health check or quality result.

| Language | Code | Selectable | Operationally proven | Quality validated | Native review |
|---|---|---:|---:|---:|---|
| English | en | Yes | Source language | Not applicable | Not applicable |
| Hindi | hi | Yes | No | No | Not reviewed |
| Telugu | te | Yes | No | No | Not reviewed |
| Tamil | ta | Yes | No | No | Not reviewed |
| Kannada | kn | Yes | No | No | Not reviewed |
| Malayalam | ml | Yes | No | No | Not reviewed |
| Marathi | mr | Yes | No | No | Not reviewed |
| Bengali | bn | Yes | No | No | Not reviewed |
| Gujarati | gu | Yes | No | No | Not reviewed |
| Punjabi | pa | Yes | No | No | Not reviewed |
| Odia | or | Yes | No | No | Not reviewed |
| Assamese | as | Yes | No | No | Not reviewed |
| Urdu | ur | Yes | No | No | Not reviewed |
| Sanskrit | sa | Yes | No | No | Not reviewed |
| Nepali | ne | Yes | No | No | Not reviewed |
| Kashmiri | ks | Yes | No | No | Not reviewed |
| Konkani | kok | Yes | No | No | Not reviewed |
| Sindhi | sd | Yes | No | No | Not reviewed |
| Manipuri | mni | Yes | No | No | Not reviewed |
| Bodo | brx | Yes | No | No | Not reviewed |
| Dogri | doi | Yes | No | No | Not reviewed |
| Santali | sat | Yes | No | No | Not reviewed |
| Maithili | mai | Yes | No | No | Not reviewed |

The configured provider diagnostics indicate credentials exist for one or more server-side providers. No provider health probe or reproducible 23-language benchmark was run. IndicTrans2 is now reported configured only when its model path and required components are present. The Groq “verified languages” fallback list is empty until measured. Translation integrity tests include currency preservation, including the prior Odia rupee regression. Native review workflow, reviewer assignments, quality dashboard, per-language quality scores, cost telemetry, and successful failover measurements remain incomplete.

## Release decision

All non-English languages remain experimental/unvalidated or source-language fallback. Do not market them as production-supported. Bhashini credentials and native reviewers are still needed for any claimed coverage; provider/model selection requires per-language domain benchmark and review.
