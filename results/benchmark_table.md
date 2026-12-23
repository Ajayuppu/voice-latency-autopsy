| Stage | Pipeline A p50 (ms) | Pipeline A p95 (ms) | Pipeline B p50 (ms) | Pipeline B p95 (ms) |
|---|---:|---:|---:|---:|
| STT first partial (from first audio sent) | 654 | 738 | n/a | n/a |
| STT final transcript (from end of speech) | 672 | 765 | n/a | n/a |
| LLM time to first token (Ergo) | 1,958 | 3,197 | n/a | n/a |
| LLM total (Ergo) | 1,996 | 3,262 | n/a | n/a |
| TTS time to first audio byte (Polly) | 110 | 185 | n/a | n/a |
| TTS total (Polly) | 249 | 470 | n/a | n/a |
| Nova Sonic caller transcript (from end of speech) | n/a | n/a | 602 | 744 |
| Nova Sonic first assistant text (from end of speech) | n/a | n/a | 865 | 1,007 |
| **End-to-end: end of speech -> first agent audio** | 2,625 | 3,856 | 975 | 1,117 |
| End-to-end: end of speech -> last agent audio | 2,702 | 3,985 | 1,766 | 2,164 |
| Estimated cost per call (USD, mean) | 0.00647 | | 0.00287 | |
