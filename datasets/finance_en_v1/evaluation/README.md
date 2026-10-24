# English financial benchmark v1

## Frozen protocol

The user authorizes Codex to review answer correctness and provenance against original files. This is an **agent-reviewed baseline**, not independent human review or a claim of M0 release acceptance.

`benchmark_v1.json` contains 80 English questions, reference answers, original source hashes, evidence and grading rules. Evidence uses physical PDF pages (one based), DOCX body paragraph XPath (one based), XLSX worksheet/A1 cells and Markdown line numbers. Derived calculations state their operands and formula. Gold was prepared before formal responses and is never inserted into document/vector/BM25 indexes. The source manifest contains originals only.

All 29 originals are covered. There are 67 answerable questions and 13 unsupported-period/source-scope questions. Sixty development cases are run now; twenty case-level holdout questions are reserved. Source documents overlap between splits: this is not document-disjoint or independently blinded evaluation. Some development questions overlap the earlier setup checks. Keep the holdout unrun during debugging; once used, record consumption rather than continuing to call it unseen.

The source-grounded set replaces ambiguous legacy judgements. For example, Corning working capital explicitly includes cash (7453 minus 5175 = 2278 USD million), Pfizer's approximate remaining Upjohn cost is 700 times 10% = 70 USD million, and PepsiCo's expectation of no material adverse financial effect does not mean no litigation exists. Historical source periods govern answers; no current financial/legal guidance is being evaluated.

## Execution and adjudication

Use the existing `deploy-agent-1`, real PostgreSQL/Milvus/BM25 and configured `qwen-plus` provider. Preserve the source/index/code configuration. Quality requests use hybrid retrieval, top_k=5, two concurrent requests, no retries and a 180-second client timeout. Each request has an independent user and session to prevent long-term memory contamination. Unsupported-source cases apply the nominated document filter; positive cases search the whole corpus. Raw results and client durations are persisted after every completion. Exceptions and timeouts remain failures, not silently replaced. An initial shared-identity pilot is archived separately and excluded.

Codex reviews every formal response against its gold source, allowing equivalent wording and valid unit conversions. A correct scalar with a wrong period, entity, sign or unit fails. Calculated values allow half a digit of the requested final rounding precision. A partial answer fails strict correctness and can be annotated separately. Refusal is correct only for unanswerable cases; refusal on an answerable case is a quality failure, even when its HTTP/API status is `success`.

Provenance has separate dimensions: correct document; cited passage entails the requested facts; returned original location matches the gold location. Merely naming the right file is not supporting evidence. Missing page/sheet/cell/paragraph fields are recorded as unavailable, not fabricated. Extra unsupported material claims or misleading citations fail strict grounded-answer correctness. Source URLs are checked against the frozen source manifest, with an exception only for a verified local original-file endpoint. `accepted_count` and the API's `hit_rate` are internal counters, **not gold evidence recall**. No retrieval-recall metric will be claimed without ranked candidate evidence and relevance judgements.

## Performance workload

Run after quality requests finish, with no parallel benchmark work. One excluded warm-up precedes 24 measured serial requests: two rounds of a prespecified balanced 12-question development subset (three PDF, three DOCX, three XLSX and three Markdown). Independent identities/sessions are used for every request. Report client end-to-end P50/P95 (nearest rank), mean, min/max, errors/timeouts, and API stage timings when provided. Also report successful-answer and failure latency separately so fast refusals cannot disguise poor quality. This is a warm local Agent plus remote-provider baseline; it excludes browser/BFF/network-to-user time, cold start, saturation and ingestion throughput. With 24 samples, tail estimates are exploratory and cannot establish capacity or an SLO.

`runs/en_baseline_v1/runtime_snapshot.json` freezes safe environment fields and code hashes; credentials and provider URLs are never persisted. The provider's `qwen-plus` alias is not immutable, so remote-model reproducibility has a known limit. Raw quality and performance responses remain separate from the adjudication file and summary. Never overwrite a failed original run to improve its score.

## Coverage limits

This first version covers native financial text/tables, scoped facts, multi-fact answers, explicit arithmetic, cross-page arithmetic, and unsupported requests. It does not certify OCR, chart reasoning, formula recalculation, complex merged-cell handling, browser UX, permission isolation or multi-turn behavior. The current four workbooks have no formula cells. Overall M0 acceptance requires its other checks in addition to this baseline.

## Completed first run (2026-10-20)

All 60 development responses and 24 serial performance responses have been reviewed. EN-066 was found ambiguous after response review and quarantined: 59 development cases form the primary score, while all 60 strict results remain reported. Gold and raw responses were not changed. There are 79 scoreable cases including 20 unexecuted holdout cases. See dataset_issues.json for the reason and next-version wording; apply the same exclusion to future comparisons. BASELINE_REPORT_ZH.md contains results and limitations.
