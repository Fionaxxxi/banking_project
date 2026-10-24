# API Contract

M6 adds `performance_metrics.llm_provider_usage`: successful transport response
count, usage-reporting response count, and provider-reported prompt/completion/total
token sums. Missing counters are null, not zero cost. Only numeric counters are
retained; no prompts, provider endpoints or credentials. Coalesced followers do
not duplicate the leader's usage. Retries without usage and monetary billing
remain unknown; logical per-stage call counts remain separate.

Query preparation may infer a canonical physical file format (for example `pdf`),
but must not invent hard resource scopes from company/topic labels. Explicit
request filters are retained; source-name resolution uses the real catalogue and
current ACL. This applies equally to initial and corrective retrieval.
For worksheet questions explicitly requesting reported figures, a local section
labelled constant currency cannot supply the citation even when the current-period
number happens to match. The original local section takes precedence over shared
worksheet opening headers when determining that reporting basis.

## POST /api/chat

Current stage: CP2 bounded Agent runtime with session memory, QueryPlan input,
dynamic tool schemas, retrieval quality gates, and citation consistency checks.

The endpoint runs the CP2 orchestration flow:

```text
request validation -> ConversationMemory -> QueryUnderstanding -> QueryPlan
-> IntentPolicyRouter -> AgentRunner -> ToolExecutor -> EvidenceGate
-> corrective retrieval (at most once) -> AnswerFormatter/CitationChecker
-> memory write-back -> JSON response
```

`stream` is reserved for future SSE or fetch streaming support. In the current implementation, requests with `stream: true` still return normal JSON.

## Request

```json
{
  "query": "项目 Q1 阶段需要完成哪些功能？",
  "session_id": "local-session-001",
  "top_k": 5,
  "filters": {},
  "stream": false,
  "retrieval_mode": "hybrid"
}
```

Fields:

- `query`: Required user question. After trimming whitespace, it must not be empty.
- `session_id`: Optional session identifier. Reusing it enables process-local
  short-term conversation memory.
- `top_k`: Optional retrieval count. Default is `5`, valid range is `1-20`.
- `filters`: Optional retrieval filters. Default is `null`.
- `stream`: Optional streaming flag. Default is `false`; current version returns JSON.
- `retrieval_mode`: Optional retrieval mode. Supported values are `vector`, `bm25`, and `hybrid`; default is `hybrid`.

## Success Response

```json
{
  "trace_id": "trace-xxxxxxxx",
  "status": "success",
  "answer": "根据当前检索上下文，Q1 阶段主要需要打通用户提问、检索、Prompt 组装、答案生成和引用展示的基础链路。[1]",
  "message": "",
  "citations": [
    {
      "citation_id": 1,
      "title": "Agent 层 Q1 范围",
      "source_url": "https://example.local/docs/agent-q1-plan",
      "doc_id": "agent-q1-plan",
      "chunk_id": "chunk-001",
      "score": 0.96,
      "snippet": "Q1 只实现简化版单轮 RAG Agent，使用 Mock Retrieval 和 Mock LLM 打通最小闭环。"
    }
  ]
}
```

## Error Response

```json
{
  "trace_id": "trace-xxxxxxxx",
  "status": "invalid_query",
  "answer": "",
  "message": "请输入有效问题。",
  "citations": []
}
```

## Citations

- `citation_id`: Citation number starting from `1`.
- `title`: Source chunk title.
- `source_url`: Optional source URL.
- `doc_id`: Source document ID.
- `chunk_id`: Source chunk ID.
- `score`: Retrieval score.
- `snippet`: Short excerpt from `chunk_text` for Web display.

## Supported Status

- `success`
- `clarification_required`
- `agent_limit_reached`
- `tool_error`
- `invalid_query`
- `no_relevant_context`
- `retrieval_error`
- `llm_error`
- `unsupported`

`clarification_required` keeps `answer` empty and puts the Agent's clarification
question in `message`, matching the existing Web error/status rendering path.

## Week 3 Quality Rules

2026-10-19 evidence-gate repair: when a citation-required policy receives a
nonempty model answer without tool calls and without accepted evidence, the
Runner discards that answer and performs at most one required
`search_documents` call through the existing ToolExecutor/EvidenceGate path.
The call uses the server's standalone query, filters, retrieval mode, trace and
top-k, and consumes the existing tool/retrieval/iteration budgets. If search is
not available, no budget remains, authorization fails, or evidence is rejected,
the answer cannot be returned as `success`. Repeated-tool fallback also requires
accepted evidence for citation-required requests. Casual chat and system-help
policies that do not require citations retain their direct-answer behavior.

- Empty or whitespace-only `query` returns `invalid_query` before retrieval or LLM calls.
- Empty retrieval results return `no_relevant_context` before LLM calls.
- Retrieval results below `MIN_RETRIEVAL_SCORE` are filtered out; if none remain, Agent returns `no_relevant_context`.
- Intent policies constrain candidate tools, iteration/tool/retrieval budgets,
  and retrieval strategy before the Runner executes.
- Evidence is accepted by `EvidenceGate` before final answer generation; a
  failed first attempt may trigger one bounded corrective retrieval.
- `CitationChecker` validates that exposed citations are backed by accepted
  request-local Evidence.
- Retrieval exceptions return `retrieval_error` with an empty answer and empty citations.
- LLM exceptions or empty LLM output return `llm_error` with an empty answer and empty citations.
- Success responses normalize answer references so bracketed citation IDs only point to existing citations.

## Prompt Trust Rules

The prompt requires the LLM to:

- answer only from retrieved context;
- avoid using outside knowledge;
- avoid inventing facts, numbers, workflows, owners, or dates;
- attach citation IDs to key claims;
- state that current materials are insufficient when context cannot support an answer.

## Tool Layer Integration

Agent Runner obtains tool schemas and tool instances from Tool Layer's
`ToolRegistry`. It accepts both the current CP1 names (`get_tool`,
`get_tool_schemas`) and the agreed CP2 names (`get`, `to_openai_schemas`) so the
two branches can be merged independently.

Expected Tool Layer interface:

```python
SearchTool().search(
    query=query,
    top_k=top_k,
    mode=retrieval_mode,
    filters=filters,
    min_score=min_score,
    trace_id=trace_id,
)
```

The Agent trust boundary converts Tool Layer `dict` results into
`RetrievalResult` with:

- `doc_id`
- `chunk_id`
- `chunk_index`
- `chunk_text`
- `title`
- `source_url`
- `score`

Full Tool Layer contract is in `docs/cp1/tool_layer_interface.md`.

The retrieval call always receives `standalone_query`, `top_k`,
`retrieval_mode`, hard `filters`, `MIN_RETRIEVAL_SCORE`, and the request
`trace_id`. Tests replace the LLM and search method with deterministic fakes;
production code contains no test-mode switch.

## Not Implemented In Current Version

- Production-level real LLM streaming.
- Cross-process or restart-persistent conversation memory.
- ACL permission filtering.
- Production-level retrieval quality tuning.
- Production secret management.

## Demo SSE Endpoint

`POST /api/chat/stream` is available for Q1 Web demo streaming UI. It returns `text/event-stream` events:

- `token`
- `citations`
- `done`

This endpoint reuses the normal chat response and emits demo streaming events. The stable integration contract remains `POST /api/chat`.

## GET /api/tools

Returns metadata from the Toolset-owned ToolRegistry through the Agent's
read-only adapter:

```json
[
  {
    "name": "search_documents",
    "description": "Search the document database...",
    "parameters": {
      "type": "object",
      "properties": {},
      "required": ["query"]
    },
    "enabled": true
  }
]
```

The OpenAI function-calling representation is available internally through
`registry.to_openai_schemas()` and is intentionally separate from this public
metadata response. See `docs/cp2/tool_registry.md` for the complete contract.

## Service Health And Readiness

`GET /health` remains the lightweight liveness endpoint and returns:

```json
{"status": "ok"}
```

`GET /ready` reports whether the Tool Layer completed retrieval cold-start
loading. Startup invokes `SearchTool.search()` directly, so this internal
preload does not enter intent classification, clarification, query planning, or
answer generation and does not consume a conversation turn.

Ready response:

```json
{
  "status": "ready",
  "retrieval_ready": true,
  "detail": ""
}
```

If local embedding, BM25, or Milvus initialization fails, the service remains
available for diagnostics and returns `status="degraded"`,
`retrieval_ready=false`, and a non-secret error summary in `detail`.

### Original source location (2026-10-20)

Citation, RetrievalResult and Evidence carry optional one-based `page_start` / `page_end`, plus `table_id` / `cell_range`. Values are copied from the indexed chunk, never inferred from the model answer. Missing legacy positions remain null/empty. These fields describe the matched child; expanded parent context may cover other locations.

### Asynchronous upload progress and job access (2026-10-20)

A successful upload response with `job_id` means accepted, not indexed. BFF `/api/jobs/:id` proxies the authenticated Agent job status. Clients wait for `succeeded` before using the document; failed/cancelled/timeout states are explicit. Job status reads require the creator, same-tenant administrator, or current document access; cancellation requires creator or same-tenant administrator. Other users/tenants receive 404.

### Query filter ownership

`doc_id` / `doc_ids` are opaque catalogue identifiers. Query understanding preserves explicit request filters but never promotes LLM-generated identifiers into hard filters. Named companies/documents in natural language are resolved against actual source titles by retrieval and intersected with current ACL. Retrieval adapters preserve the canonical stored chunk ID.

### Table and original-page evidence (2026-10-21)

Financial table evidence carries the original one-based page, table identifier and cell range when available, and includes original page headers so reporting periods and units survive extraction. When PDF table detection omits a row but native page text contains it, search_tables explicitly labels its internal result as native_page_text; the Agent maps it to document_read evidence with a stable page identity and no fabricated table/cell coordinates. Reported values are preferred over arithmetic using rounded narrative totals.


### M1 source catalog and private ingestion (2026-10-21, acceptance in progress)

`KNOWLEDGE_V2_ENABLED=true` enables `/api/knowledge`. Identity and tenant come exclusively from the verified bearer token; a signed BFF session may provision a new principal but never reactivate a disabled principal. Unknown/inactive principals deny knowledge access, including administrators.

- `GET/POST /libraries`: list enterprise libraries and the caller's private libraries; create accepts `name`, `source_scope`, `idempotency_key`, plus a server-minted draft `context_id` and bounded `expires_at_ms` for attachments. Enterprise writes require administrator rights. Administrators cannot read another owner's private library.
- `PATCH /libraries/{id}` renames with `expected_revision`; `DELETE` tombstones the entire library before scheduling resource cleanup.
- `POST /attachment-contexts` mints an owner-bound draft with a 24-hour lifetime. Attachments are not implicitly promoted into personal or enterprise libraries.
- `GET/POST /libraries/{id}/documents`: upload is multipart with `file` and `idempotency_key`. A replacement also requires `document_id` and `expected_version`; equal content without an explicit replacement creates a separate logical document. Keys bind tenant, actor, operation and request digest. Different bytes or parameters under the same key return 409.
- Accepted uploads return HTTP 202 with immutable `document_version_id`, `content_hash`, `version`, `job_id` and `status=queued`. Only a succeeded job with `result.status=active` is queryable. Failed or losing candidates preserve the previous active version. Publication checks job worker/version, cancellation and expected active version under SQL locks.
- `GET /documents/{id}`, `GET /documents/{id}/versions`, and `GET /documents/{id}/versions/{version_id}/source` recheck current owner/ACL/TTL and original/projection hashes. Original bytes are never overwritten. Source downloads use `Cache-Control: no-store`.
- `DELETE /documents/{id}` returns HTTP 202 after a SQL tombstone and invalidation of derived artifacts; retries return the same cleanup job. Physical object, vector and lexical cleanup runs asynchronously.
- `PUT /documents/{id}/acl` is limited to enterprise documents; private owners cannot grant sharing through ACL changes.
- `POST /artifacts/check` accepts existing server-created `artifact_ids`, plus optional `share` / `public_read`. The client cannot create or change dependency records. Every leaf must still be current and readable. Any private leaf blocks public/shared use.

`ChatRequest.source_selection` accepts `enterprise_only`, `personal_only`, `attachment_only`, or explicit `mixed`. Personal KB IDs and attachment document IDs must be supplied explicitly; empty private selection or invalid combinations fail validation. No private query falls back to enterprise retrieval. Unknown request fields are rejected. The old implicit `/documents/upload` endpoint returns 409 in M1; callers must select an explicit library or attachment context.

M1 citations retain old display fields and add `schema_version=knowledge.evidence.v2`, a typed immutable `source`, stable `evidence_id` and leaf `dependency`. The response includes an authorized `source_manifest`. BFF history, favorites, branch/shared promotion and answer persistence validate actual server dependencies against current access; browser-submitted assistant bodies cannot be persisted as verified answers. Unverified legacy history is quarantined.

Private/mixed research sources are explicitly rejected until the later research stage. Enterprise research captures authorized source versions and rechecks them during execution and current reads/approval. Same-tenant administration does not bypass another tenant's research boundary. OCR, vision, image retrieval and Wiki generation remain later-stage work.


### M1 final contract clarifications (2026-10-22)

`KNOWLEDGE_CATALOG_REQUIRED=true` latches catalog enforcement even if the feature switch is rolled back. Agent and distributed research workers must use the same current-source guard. Start the existing Milvus stack and both research Dispatcher/Workers before workflow acceptance.

`ChatResponse.source_manifest` and `QueryPlan.authorized_manifest` are typed `AuthorizedManifest` values containing the verified actor, tenant, expiry and immutable SourceRefs. Citation V2 original links use `/api/knowledge/documents/{document_id}/versions/{document_version_id}/source`; legacy view/source endpoints delegate to the catalog for registered documents. Loaded citation tooltips revalidate dependencies on each hover/focus.

Unversioned long-term memory profiles/facts are quarantined (HTTP 409) while the M1 catalog guard is active. Owned short-term conversations retain server-created source proofs and are checked again on retrieval. Private content is redacted from shared logs.

`POST /topics/summarize` requires a trusted service role and nonempty existing `source_artifact_ids`; every parent must have current enterprise-only dependencies. Its metadata response uses `soulContent`. English discussions produce English metadata. English research reports preserve the input language; deterministic fallback explicitly identifies itself as an evidence extract. Generated reports must cite known evidence IDs.

M1 acceptance has an independent entry point: `python deploy/upgrade_acceptance.py --stage M1`. Missing final candidate, review or workflow evidence returns exit 2 and never releases M1. M0 snapshots are not regenerated.

### M2 parse quality and original locations (2026-10-23)

With `KNOWLEDGE_PARSE_V2_ENABLED=true`, the common ingestion Worker produces immutable ParseResult V2, page previews, native/normalized cell values and location-bearing chunks. PDF, DOCX, XLSX and text remain supported; PNG/JPEG/WebP uploads additionally require matching signatures and pixel budgets. Existing published M1 projections retain their original lineage and may have unavailable region locations.

- `GET /api/knowledge/documents/{did}/versions/{vid}/parse?chunk_id=...` returns the authorized parse result, server-selected chunk regions, projection hash, review audit and `can_approve`. It does not accept client-generated boxes or object keys.
- `GET /api/knowledge/documents/{did}/versions/{vid}/previews/{page}` returns a hash-verified PNG with `Cache-Control: private, no-store`; authorization is rechecked after object loading.
- `POST /api/knowledge/documents/{did}/versions/{vid}/review` accepts `run_id`, `expected_projection_hash`, `decision` (`approve`/`reject`), a substantive reason, explicit table decisions and optional bounded cell corrections. Approval requires owner or enterprise administrator access, complete page coverage and the expected active version. Invalid spans cannot be approved. Corrected cells preserve original text and review ID; original projection bytes remain immutable.

An ingestion job can succeed with `result.status=needs_review`; this does not mean published. The previous active version remains usable. Approved candidates rebuild version-local indexes before publication. Source updates, deletion, ACL revocation and attachment expiry invalidate parse/preview access through the same catalog boundary. Physical cleanup covers original and corrected projections and preview receipts. Failed object writes retain a durable audit receipt; only an identical retry by the same actor can recover it.

Citation/Evidence/RetrievalResult add optional `source_regions` and `location_status`. Normalized boxes use the rotated/cropped preview frame; native PDF coordinates retain pt units. Non-paginated formats use paragraph/cell anchors. Unknown locations never receive guessed coordinates. `/source-viewer` obtains highlighted regions from the server chunk and checks artifact dependencies on focus. A dated financial answer cannot silently replace the requested date with a different explicit date. Both document and table searches retain the canonical user query (entity, period and reporting basis); model-generated table queries cannot drop those constraints. Enterprise catalog cards link to `/parse-review?document={did}`; the same review component is available for enterprise administrators and private owners, with approval authority always returned by the server.

M2 acceptance: `python deploy/upgrade_acceptance.py --stage M2 --live-report <report> ...`. Missing review, real-service, current-runtime or matched-model performance evidence blocks release. Vision interpretation and deterministic cell-query/calculation tools remain M3 work.

### M3 region interpretation and evidence calculations

The M3 override enables `KNOWLEDGE_MULTIMODAL_ENABLED=true`. Visual understanding uses the explicitly configured `VISION_MODEL`; it does not replace the text model. Ordinary text policies exclude visual tools. Explicit chart/region requests can expose `inspect_document_region`; explicit accepted-cell requests can expose `query_table_cells` and `calculate_from_evidence`.

- `POST /api/knowledge/documents/{did}/inspect`: `question`, `page`, normalized displayed-page `bbox`, and `idempotency_key` only. The server selects the current active immutable version, scope, model and fixed resource budget. Only PDF/PNG/JPEG/WebP are supported in this phase. Returns 202 with `analysis_id` and `job_id`; no synchronous model call or silent backend fallback.
- `GET|PUT /api/knowledge/libraries/{kid}/vision-policy`: remote transfer is denied by default for every library. Only its private owner or an enterprise administrator can update `remote_allowed` with `expected_revision`. Upload permission alone never grants remote transfer permission.
- `GET /api/knowledge/derived/{artifact_id}`: owner-bound derived artifact, revalidated against every current original dependency. Administrators cannot bypass private ownership. `vision_analysis` jobs use the same owner and source checks.
- `POST /api/knowledge/documents/{did}/cells`: `metric`, optional `table_id`, `period`, `entity`, `limit`. Returns all matching accepted numeric candidates up to the explicit bounded limit, total count, truncation, missing/ambiguous status, raw values, normalized values, headers, units, source region and immutable source. Legacy M1 projections return 409 until they acquire a reviewed M2 cell projection.
- `POST /api/knowledge/calculations`: enum operation, server-issued `evidence_ids`, optional canonical money `output_unit`, `decimal_places`. Raw operands, expressions and client authority are forbidden. Decimal arithmetic preserves the operands, source units, conversions, formula, rounding and complete leaf dependencies. Unknown units, incompatible currencies/bases, duplicate operands and zero denominators are rejected.

`VisionResult` is always `needs_review`, `evidence_kind=vision_analysis`, `citation_authority=false`, `extracted_values=[]`. Its model observations are interpretation only and are never published into original document indexes. Exact cell and derived calculation evidence have separate typed tool-result channels. Vision requests reserve calls/output tokens/pixels atomically with the job/outbox; actual usage is separately recorded. Failed or interrupted remote calls retain reservations because provider-side charging cannot be guaranteed to stop. The process deadline is 90 seconds, raster cap 4 million pixels, output cap 700 tokens. User/day reservations: 20 calls, 14,000 output tokens, 80 million pixels; tenant/day: 200 calls, 140,000 output tokens, 800 million pixels. Queue caps are 4 per user and 16 per tenant. One database resource lease spans the real subprocess lifetime; cancellation/revocation kills that subprocess. The remote profile uses zero local GPU capacity. Local GPU model loading is not enabled by this profile.

Cache keys include actor/tenant, full source version, region, question, model, prompt, policy revision and rendering limits. Source deletion/expiry and ACL changes revoke all original-dependent artifacts. Physical deletion and periodic reconciliation cover active, abandoned-writing and late-write receipts. `/source-viewer` offers pointer selection plus keyboard-accessible numeric region inputs, explicit remote consent, job progress/cancel, ambiguous-cell selection and auditable results.

### M4 offline Wiki build and review

`KNOWLEDGE_WIKI_BUILD_ENABLED=true` enables offline API workflows; it does not register Wiki tools in the Agent. Enterprise and personal builds have independent, actor-bound partitions. Enterprise build/review/publication requires administrator authority; private administration never bypasses ownership. Attachment/mixed builds are rejected. M5 remains responsible for shared online discovery and Agent routing.

- `POST /api/wiki/builds`: `knowledge_base_id`, `idempotency_key`, explicit `remote_processing_allowed=true`, optional `trigger`, `complete_source_list=true`, `max_pages` (3–21, default12), `max_output_tokens` (500–4000, default3500). No client tenant, owner, source manifest, paths or model accepted. The server enumerates the complete current library; inaccessible/not-ready sources prevent a partial build. Returns202 with build/job identifiers. Identical immutable input reuses an existing valid draft/publication without a model request. Failed/stale request IDs require a new request.
- `GET /api/wiki/builds/{bid}`: owner-bound review data, three page types, candidates/skips/repairs, evidence-bound claims, dependencies, model/prompt/scope/revision/status and usage. Every read rechecks all sources. Responses are `private, no-store`.
- `POST .../{bid}/review`: expected input hash, approve/reject and substantive reason. Recompiles exact evidence bindings before recording the review. A changed compiler requires a new compilation; it cannot silently approve an old one.
- `POST .../{bid}/publish`: `expected_generation`. Approval plus a fresh complete manifest are required. Source locks, publication pointer and revision search projection commit together. Old revision content is retained; active pointer changes by CAS.
- `GET /api/wiki/search?knowledge_base_id=...&query=...`: offline scoped title/alias lookup. Revalidates every source before counts/titles/links are returned; an incomplete projection returns409. Wiki remains `citation_authority=false`, `evidence_kind=wiki_navigation`.
- `GET /api/wiki/builds/{bid}/pages/{pid}/sources`: current original dependencies and exact claim spans, never evidence authority conferred by the Wiki itself.
- `POST .../{bid}/projection/rebuild`: generation CAS; reconstructs the projection from the reviewed immutable revision in one transaction, without calling a model.

Source extraction is bounded discovery: at most8 documents, first12 chunks per document, 4000 Unicode characters per excerpt and48000 per build. This is explicitly not a complete document synopsis. Quote offsets count Unicode codepoints relative to the stored evidence excerpt, with the original chunk identifier retained. Names, qualifiers and aliases must occur inside an exact original quote; facts are extractive and retain historical wording. Same-name entities stay document-local unless future authoritative identity rules are introduced. Directory links are navigation only, flat and source-bound. A single deterministic repair may remove an unbound alias; it cannot rewrite a claim or add a source.

The model adapter sends one request with a60-second timeout and bounded256KB response, no hidden retries. Actual token usage is recorded when returned; unavailable/failed usage is not invented. User/day limit10 builds, tenant/day100, tenant pending queue8; reservations remain counted after failure. Jobs and outbox commit with the frozen input. Lease/version/cancellation guards run before and after generation. Terminal jobs are reconciled to failed builds. Source/configuration events are debounced by the deployed Dispatcher and input fingerprint; recompiled revisions require fresh explicit review, never automatic publication. A failed/partial source listing never implies deletion. Reads revoke immediately even before asynchronous stale marking.

M4 final acceptance (2026-10-23): 334 cumulative checks passed, zero failed. Source deletion additionally purges Wiki evidence/result/review text and revision search projections while retaining tombstone metadata. Offline enterprise partitions remain actor-bound. See `docs/upgrade/M4_FINAL_ACCEPTANCE_20261023_ZH.md` in the project root for fixture and statistical limits.
# M5 在线知识治理（2026-10-23）

`POST /api/wiki/online/search`、`POST /api/wiki/online/page` 接收严格的 `SourceSelection`。企业/个人线上开关独立；仅当前已发布且完整依赖仍可访问的页面可读。Wiki 返回 `citation_authority=false`，缺失/过期投影退回原文检索，不能充当引用证据。无授权原文返回 409。

`GET/POST /api/memory/items`、`POST /api/memory/items/{id}/decision`、`POST /api/memory/sessions/{id}/invalidate` 只操作当前身份。提案须确认才能进入上下文；确认携带 `expected_revision`。文档事实只能从服务端成功持久化的 `trace_id` 创建，不接收客户端事实正文。Fact/Snapshot/Tail 读取重验来源、会话 epoch 和 revision；旧无来源记忆继续隔离。

Research 请求可携带 `source_selection` 和 `resource_budget`。本轮治理针对本地授权文档；外部网络范围明确拒绝。个人/混合强制本人计划、证据、报告审批，管理员不能代读。`POST /api/research/jobs/{id}/scope-proposal` 只能在非计划审批的暂停节点提出范围和预算变更；批准前冻结来源不变，扩大来源后重跑任务与证据审核。

预算分别记录 searches、ocr_pages、vision_calls、image_pixels、input_tokens、output_tokens。调用前 PostgreSQL 原子预留，不因失败退还；输入为文本请求序列化字节数加 framing 的保守上界，图像输入独立以像素控制。输出含重试上界，视觉单次预留 700 输出 Token / 400 万像素。均非服务商实际账单。研究任务最多 12 个、并行 4 个、单任务 8 次工具、合计 100 次工具上限；模型循环另有限步数。

最终报告决策携带 `expected_version`、`expected_report_version`、`expected_approval_request_id`；旧报告/旧审批请求返回 409。非版本化 `/approve` 不能批准 M5 最终报告。修订排队交给 Worker，在来源与预算上下文内重新生成。数字/单位/引用结构失败禁止发布；语义保持 `pending_review`，经审批人明确复核才记录 `reviewed_by_approver`。视觉观察单独保存在 `vision_observations`，不进入原文证据列表。


M6 离线 Wiki 的服务商请求时限由 `WIKI_LLM_TIMEOUT_SECONDS` 配置，默认 120 秒，允许 1–180 秒；拒绝零、负数、NaN 和无限值。提交时固定到构建 config 的 `provider_timeout_seconds`；旧构建缺失该字段仍按 60 秒执行。没有隐式重试；超时任务失败、不发布，需显式新请求重试。该配置不改变在线问答超时或输出 Token 预算。

M6 另以 `WIKI_LLM_ENABLE_THINKING` 独立控制离线提议的思考模式，未设置时兼容沿用 LLM_ENABLE_THINKING；M6 部署为 false。实际值固定到构建 config.thinking，Worker 按已提交值调用，配置不一致不得静默改变旧任务。Agent、Worker、Dispatcher 的模型与离线配置需一致；在线问答思考模式不受该项影响。
