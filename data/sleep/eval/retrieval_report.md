# Retrieval evaluation (2026-12-24 15:13)

2021 policy sections, 301 queries. Metrics at k = 1, 5, 10; MRR at 10.

| Mode | hit@1 | hit@5 | hit@10 | recall@10 | MRR |
|---|---|---|---|---|---|
| bm25 | 0.22 | 0.38 | 0.48 | 0.43 | 0.29 |
| bm25 +arranged | 0.48 | 0.62 | 0.65 | 0.59 | 0.55 |
| bm25+scope | 0.18 | 0.34 | 0.43 | 0.38 | 0.25 |
| bm25+scope +arranged | 0.47 | 0.59 | 0.60 | 0.55 | 0.52 |
| text | 0.17 | 0.33 | 0.40 | 0.35 | 0.24 |
| text +arranged | 0.45 | 0.59 | 0.59 | 0.53 | 0.51 |
| vector | 0.18 | 0.33 | 0.43 | 0.39 | 0.24 |
| vector +arranged | 0.41 | 0.57 | 0.59 | 0.53 | 0.48 |
| hybrid | 0.21 | 0.37 | 0.46 | 0.40 | 0.28 |
| hybrid +arranged | 0.54 | 0.68 | 0.68 | 0.61 | 0.60 |
| hybrid+scope | 0.18 | 0.33 | 0.42 | 0.37 | 0.24 |
| hybrid+scope +arranged | 0.51 | 0.63 | 0.64 | 0.57 | 0.57 |

## hit@5 by query type

| Mode | context (20) | exception (10) | internal (17) | lookalike (15) | multi (10) | paraphrase (37) | temporal (10) | ticket (182) |
|---|---|---|---|---|---|---|---|---|
| bm25 | 1.00 | 0.50 | 0.88 | 1.00 | 0.60 | 0.05 | 0.70 | 0.24 |
| bm25 +arranged | 0.95 | 0.80 | 0.88 | 1.00 | 0.90 | 0.51 | 0.80 | 0.52 |
| bm25+scope | 0.40 | 0.70 | 0.88 | 1.00 | 0.60 | 0.05 | 0.20 | 0.25 |
| bm25+scope +arranged | 0.40 | 0.90 | 0.88 | 1.00 | 0.90 | 0.51 | 0.30 | 0.55 |
| text | 1.00 | 0.60 | 0.77 | 0.60 | 0.30 | 0.05 | 0.40 | 0.24 |
| text +arranged | 0.95 | 1.00 | 0.77 | 0.60 | 0.90 | 0.62 | 0.50 | 0.49 |
| vector | 0.95 | 0.80 | 0.94 | 0.67 | 0.80 | 0.24 | 0.40 | 0.13 |
| vector +arranged | 0.95 | 0.90 | 0.94 | 0.67 | 1.00 | 0.84 | 0.50 | 0.40 |
| hybrid | 1.00 | 0.70 | 0.82 | 0.60 | 0.50 | 0.14 | 0.50 | 0.26 |
| hybrid +arranged | 1.00 | 1.00 | 0.82 | 0.60 | 1.00 | 0.86 | 0.60 | 0.58 |
| hybrid+scope | 0.40 | 0.60 | 0.82 | 0.60 | 0.60 | 0.14 | 0.20 | 0.28 |
| hybrid+scope +arranged | 0.40 | 1.00 | 0.82 | 0.60 | 1.00 | 0.86 | 0.30 | 0.57 |

Scoped modes search only current US retail and internal sections, so questions about other audiences, regions or archived editions (types `context` and part of `temporal`) can't be answered in those modes by design.
