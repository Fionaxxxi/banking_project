# English financial corpus v1

Current target: English source retrieval, English questions, and English answers. The nine previously installed Chinese documents have been backed up and retired from the active catalogue, ACL and lexical/vector indexes. Their raw originals remain offline for recovery. See `chinese_retirement.json` for exact IDs, backup directory and vector archive.

## Inputs

The corpus retains the 20 previously used FinanceBench original English financial reports. It supplements them with nine original English documents:

| Format | Sources | Count |
| --- | --- | --- |
| DOCX | World Bank: Bali Fintech Agenda; Armenia financial consumer protection action plan; comparison with good practices | 3 |
| XLSX | HSBC 4Q 2024 data pack, capital/TLAC instruments, ESG data; Bank of England October 2022 statistical validation rules | 4 |
| Markdown | Original FINOS Common Domain Model and Financial Objects README files, pinned to Git commits | 2 |

These have different roles: company financial results, historical regulatory/policy material, and financial-industry domain documentation. Historical material is not represented as current regulation, and FINOS documentation is not company financial results. One very short FINOS `SCOPE.md` candidate was rejected and is not indexed. `supplement_manifest.json` preserves that failure alongside successful downloads.

`manifest.json` freezes all29 original source paths, SHA256 values, periods and provenance. Sources are preserved in their original formats. Local use does not imply unrestricted redistribution rights. Downloaded originals, parsed data and backups are excluded from version control. Evaluation questions, answers and evidence labels are never indexed.

## Index profile

The English-only index uses local `bge-small-en-v1.5`, 384 normalized dimensions, together with the existing English BM25 stemming/stopword pipeline. All retained FinanceBench chunks are re-embedded; Chinese-model 512-dimensional vectors are not reused in the new index. The complete computational model assets are pinned in `model_assets.json` and checked before indexing. The current generator remains `qwen-plus`; its provider alias is not an immutable model version.

PDF parsing/chunks are retained from the previous current-parser run; supplemental originals use the current Word, Excel and Markdown parsers. Chunking is block-aware, target500, with semantic grouping disabled. Only duplicated parent context is bounded to8000 characters; the original files, full parsed document, blocks and chunk text remain available. Generated Excel worksheet labels use English.

All29 sources are prepared and indexed in a separate384-dimensional staging collection before publication. Prior active documents, permissions, BM25 and vector collections are backed up or archived before switching. The standard project startup script now prefers `deploy/docker-compose.finance-en.yml` so queries and future uploads use the same English model.

## Baseline and checks

This replaces the former mixed-language baseline. Previous manifests and reports remain historical records; they are not overwritten to imply that old measurements used this corpus or model. English FinanceBench questions already exist in `eval/datasets/financebench_agent_cases.json`; the earlier Chinese translation draft is not used for this profile.

`installation_report.json` is generated only after actual installation. The input/model/code snapshot and setup check are separate artifacts. A successful setup check is not a financial QA accuracy score, proof of complete multimodal coverage, or M0 acceptance. Formal quality/performance baseline execution resumed on 2026-10-20 and is now complete; see evaluation/BASELINE_REPORT_ZH.md.

Known coverage limits remain: native Word/table extraction, Excel formulas/caches and merged cells, images/OCR, charts, cross-page structures, and evidence locations need dedicated gold-label checks. A raw file being downloadable or having non-empty extracted text does not establish that all its content was parsed correctly.

## Installed state and setup observations (2026-10-20)

Installation completed: 29 documents, 28,771 chunks, English BGE 384 dimensions and `qwen-plus`. The active catalogue contains zero `zh-v1-*` documents. All 29 original source hashes and the frozen code/configuration hashes were verified. `installation_report.json` identifies the pre-switch backup and archived vector collection.

The existing Agent service was recreated with the English model mount; no temporary acceptance container was created. The BFF catalogue and original-file routes were checked: PDF, DOCX, XLSX and Markdown originals were all accessible. Actual English questions cited their expected sources for PDF, DOCX and Markdown. The HSBC Excel year-to-date profit question returned `no_relevant_context` with no answer or citations; this is a recorded failure, not a pass. See `setup_check.json` and `xlsx_setup_diagnostic.json`.

The expected Excel scalar 32309 exists in the original `Group income statement!H15`, parsed cells and two indexed chunks. The exact retrieval/filtering cause remains unestablished. Some resulting table chunks carry the first non-empty row (`HSBC`) as their header rather than complete date/period headers, which needs dedicated table-context evaluation in the multimodal upgrade. No gold answer was injected into the corpus to make the check pass.

During ingestion, the XLSX parser was corrected to stream cached values/formulas together and preserve actual A1 source coordinates after blank rows. Seven relevant parser regression tests passed. The four source workbooks contain 51 worksheets and no formula cells; they do not establish real-world formula extraction coverage. `xlsx_structure_check.json` records this limitation. The formal English quality/performance baseline is now complete; remaining M0 acceptance checks are not implied by these measurements.

## Formal English baseline (2026-10-20)

The frozen evaluation set contains 80 cases covering all 29 originals. All 60 development cases were executed and reviewed against original evidence; one ambiguous case is transparently quarantined, leaving 59 primary cases. Twenty holdout cases remain unexecuted. The 24-request serial performance run is complete. Original setup failures above remain historical observations: the formal HSBC year-to-date question succeeded, without changing that old record. See evaluation/BASELINE_REPORT_ZH.md, evaluation/README.md and evaluation/baseline_receipt.json for results, protocol and integrity hashes. This is an agent-reviewed initial baseline, not full M0 release acceptance.
