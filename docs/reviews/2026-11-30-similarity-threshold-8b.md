# Similarity threshold re-check on Qwen3-Embedding-8B (2026-11-30)

**Verdict: keep `HIVEMIND_VECTOR_MIN_SIMILARITY` at 0.45.** On 8B in a production-like setup it keeps 644 of 646 answers in the pooled corpus and in the sixteen single-domain pools, and it empties the vector stream for 42% of searches for another kind of work. A lower value buys nothing: 0.40 keeps all 646 but empties half as many off-topic searches (20%), and MRR is flat from 0.35 to 0.45. No setting changes.

The run also found nine mislabelled answerable queries in the data analysis corpus extension. They were the "weakest answers" (0.28 to 0.41) in every 16-domain measurement since 2026-10-17. With the labels fixed, the weakest true answers are two vague system administration questions at 0.405 and 0.415.

## Setup

- **Model:** Qwen3-Embedding-8B at 1024 dimensions (the `dimensions` request, as `OpenAICompatEmbedder` sends it, `src/hivemind/embeddings/openai_compat.py:121`), full precision, through OpenRouter with one provider pinned (Nebius, no fallbacks). All 2,940 distinct texts (entries as `embeddable_text` builds them, queries wrapped with the default query instruction) were embedded once and served from a cache.
- **Cross-check:** 60 texts embedded locally with the Q8_0 GGUF through llama.cpp (last-token pooling, first 1024 dimensions, L2-normalised, as the October runs did). Same-text cosine against OpenRouter: minimum 0.9987, median 0.9996. Query-to-entry similarities differ by at most 0.0097 (mean -0.0012). So these figures and the October llama.cpp figures are comparable.
- **Search:** a scratch Postgres database (pgvector, the shipped HNSW settings), `Settings().search_config()` defaults (query instruction on, `candidate_top_k`, RRF and recency as shipped, close-match bar 0.65), `SearchService` at k = 5 with the `ignore_age` hint that agents send (ADR 0101). The harness's own `make measure-threshold` uses `MemoryStore` and test-sized config, so this run used a scratch driver around its fixtures (`tests/eval/threshold.py` `extended_scenarios()`).
- **Corpus:** the sixteen-domain corpus (`tests/eval/corpus`), each domain alone as one fleet's pool (off-topic = its own unanswered queries plus every other domain's), all sixteen pooled (2,048 entries, 646 answerable, 192 unanswered), and the golden plus age-varied set. 8B only: it is the production embedder.
- **What changed in ranking since the last 8B run (2026-10-21):** nothing. Every search-path commit since then is a refactor (store and search module splits, comment trims) or adds display-only fields (ADR 0148 `similarity` and `match` on hits: "Ranking is unchanged"; ADRs 0146, 0147, 0155 and 0156 change agent text or tags only).

## Pooled (all sixteen domains)

| threshold | answers kept | hit@5 | MRR | off-topic vector empty | off-topic search empty |
|---|---|---|---|---|---|
| off | 646/646 | 0.975 | 0.912 | 0/192 | 0/192 |
| 0.40 | 646/646 | 0.975 | 0.912 | 0/192 | 0/192 |
| **0.45** | **644/646** | **0.975** | **0.913** | **4/192** | **0/192** |
| 0.50 | 642/646 | 0.978 | 0.917 | 10/192 | 0/192 |
| 0.55 | 635/646 | 0.983 | 0.920 | 22/192 | 1/192 |
| 0.60 | 615/646 | 0.978 | 0.918 | 41/192 | 1/192 |

The two answers lost at 0.45 ("what should wake someone up at night", 0.415; "pdb voluntary", 0.405) are still found: hit@5 is the same as with the cut-off off, because the keyword stream or a close neighbour carries them. 8% of answered queries get the "loose" note (no hit at 0.65 or above) at every threshold.

## Single-domain pools (summed over sixteen)

| threshold | answers kept | mean hit@5 | mean MRR | other-domain queries, vector empty | own unanswered, vector empty | off-topic search empty |
|---|---|---|---|---|---|---|
| off | 646/646 | 0.979 | 0.938 | 0% | 0% | 0% |
| 0.40 | 646/646 | 0.979 | 0.939 | 20% | 1% | 5% |
| **0.45** | **644/646** | **0.983** | **0.941** | **42%** | **3%** | **7%** |
| 0.50 | 642/646 | 0.988 | 0.948 | 66% | 7% | 9% |
| 0.55 | 635/646 | 0.989 | 0.952 | 83% | 15% | 10% |
| 0.60 | 615/646 | 0.985 | 0.949 | 93% | 28% | 10% |

These match the 2026-10-21 rewritten-corpus figures on 8B (99% kept, 41% other-domain emptied at 0.45) within a point, on Postgres instead of the in-memory store.

## Per domain at 0.45 and 0.50

| domain | weakest answer | strongest off-topic | kept 0.45 / 0.50 | MRR off / 0.45 / 0.50 | other-domain vector empty 0.45 / 0.50 |
|---|---|---|---|---|---|
| data analysis | 0.621 | 0.856 | 41/41 / 41 | 0.953 / 0.953 / 0.953 | 32% / 54% |
| software engineering | 0.493 | 0.796 | 41/41 / 40 | 0.856 / 0.879 / 0.923 | 39% / 62% |
| system administration | 0.405 | 0.844 | 39/41 / 39 | 0.911 / 0.911 / 0.917 | 36% / 57% |
| journalism and social science | 0.507 | 0.792 | 42/42 / 42 | 0.863 / 0.877 / 0.901 | 44% / 72% |
| finance analysis | 0.475 | 0.741 | 41/41 / 40 | 0.799 / 0.811 / 0.829 | 77% / 92% |
| web search | 0.598 | 0.754 | 40/40 / 40 | 0.988 / 0.988 / 0.988 | 40% / 69% |
| intelligence analysis | 0.597 | 0.833 | 40/40 / 40 | 0.971 / 0.971 / 0.971 | 40% / 64% |
| vulnerability research | 0.564 | 0.866 | 40/40 / 40 | 0.950 / 0.950 / 0.950 | 30% / 57% |
| blue team | 0.671 | 0.787 | 40/40 / 40 | 0.950 / 0.950 / 0.950 | 26% / 48% |
| red team | 0.554 | 0.812 | 40/40 / 40 | 0.925 / 0.925 / 0.925 | 39% / 66% |
| database engineering | 0.593 | 0.842 | 40/40 / 40 | 0.983 / 0.983 / 0.983 | 52% / 72% |
| network operations | 0.698 | 0.855 | 40/40 / 40 | 1.000 / 1.000 / 1.000 | 38% / 65% |
| data engineering | 0.663 | 0.841 | 40/40 / 40 | 1.000 / 1.000 / 1.000 | 38% / 59% |
| platform engineering | 0.634 | 0.845 | 40/40 / 40 | 0.988 / 0.988 / 0.988 | 42% / 66% |
| research literature | 0.519 | 0.760 | 40/40 / 40 | 0.938 / 0.938 / 0.950 | 54% / 78% |
| legal compliance | 0.652 | 0.771 | 40/40 / 40 | 0.938 / 0.938 / 0.946 | 41% / 67% |

The five original domains (data analysis, software engineering, system administration, journalism and social science, finance analysis) hold the weakest answers; system administration is the only pool that loses any at 0.45, and only its two vague questions. No domain argues for a value below 0.45. Several would tolerate more, but the user's rule is never to go above 0.45, and 0.50 would start losing answers in software engineering and finance.

The recency hint makes no difference here (MRR identical under `default` and `ignore_age`), because the harness writes every entry at the same moment. Age effects are covered by the LongMemEval baseline, not this run.

## Corpus fix: nine data analysis labels

In `tests/eval/corpus/data_analysis.py`, nine answerable queries pointed at the wrong entry of `EXTRA_ENTRIES` (for example "distilbert vs larger model for review sentiment" pointed at the Van Westendorp pricing entry, index 71, instead of the DistilBERT decision, index 80). They were found by ranking each query's labelled entry by cosine on 8B: the nine sat at ranks 13 to 110, while every other domain's labels sit in the top three or are genuinely vague questions. Fixed indices: 67→76, 71→80, 74→83, (76, 77)→(85, 86), 78→84, 89→88, 91→90, 62→66.

Effect: the pooled weakest answer rises from 0.281 to 0.405, pooled MRR from 0.900 to 0.912, and data analysis MRR alone from 0.766 to 0.953. Earlier 16-domain figures in `docs/retrieval-experiments.md` (2026-10-17 onward) included these mislabels, which is part of why they reported weakest answers near 0.34 to 0.39 and a 1% loss at 0.45; the conclusions there (0.45 is the default, don't go higher) are unchanged and, if anything, firmer.

## Not done

- 4B and 0.6B were not run: 8B is production, and project guidance is to set and test thresholds against 8B.
- `make measure-threshold` itself was not changed to use Postgres or production config; the scratch driver was enough for a one-off check.
