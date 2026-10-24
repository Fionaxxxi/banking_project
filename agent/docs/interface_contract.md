# Web-Agent Interface Contract

M6 adds optional `performance_metrics.llm_provider_usage` containing numeric
provider counters and response coverage. Null means unavailable. Existing Web
clients can ignore this field; no prompts, credentials or endpoints are included.

M2 adds authorized parse/review/preview routes documented in API_CONTRACT.md. `needs_review` is a terminal ingestion-job result that holds publication, not a successful active version. BFF forwards the server chunk identifier for original-region selection and preserves optional `source_regions` / `location_status` in persisted citations. The browser never supplies authoritative coordinates, correction actor, source hash or dependency proofs. Re-review conflicts return409, unknown targets422, and inaccessible sources404. Preview responses are private/no-store. Existing M1 citations without regions retain canonical original links.

Hard resource scope filters come from explicit request selection. Model-generated
company/topic names cannot become `space`, `doc_id`, `doc_ids` or tenant filters;
only canonical physical file-format hints may be inferred. Caller-selected filters
remain authoritative and are intersected with current access checks.
Reported-basis worksheet answers must cite the corresponding reported section;
same-valued constant-currency rows do not establish reported provenance.

## POST `/api/chat`

Request:

```json
{
  "query": "What features are required for project Q1?",
  "session_id": "optional-session-id",
  "top_k": 5,
  "filters": null,
  "stream": false,
  "retrieval_mode": "hybrid"
}
```

Fields:

- `query`: required user query.
- `session_id`: optional conversation identifier.
- `top_k`: number of retrieval results; defaults to `5`.
- `filters`: optional retrieval constraints.
- `stream`: whether streaming output is requested.
- `retrieval_mode`: `vector`, `bm25`, or `hybrid`; defaults to `hybrid`.

## ChatResponse

```json
{
  "trace_id": "trace-xxxxxxxx",
  "status": "success",
  "answer": "Answer content [1]",
  "message": "",
  "citations": []
}
```

The public response remains limited to these five fields in CP2. Iteration
counts and tool traces stay in Agent logs and internal run summaries until a
separate Web contract revision approves an optional `run` field.

## Citation Fields

For citation-required knowledge requests, a provider's direct answer is not
proof of evidence. The Agent first uses its bounded, scoped search fallback or
returns the existing `no_relevant_context`/tool-error status. Repeated-tool
fallback cannot produce a successful fact answer with no accepted evidence.
This repair adds no request or response fields.

- `citation_id`: citation number starting from `1`.
- `title`: document title.
- `source_url`: optional source link.
- `doc_id`: document identifier.
- `chunk_id`: chunk identifier.
- `score`: retrieval score.
- `snippet`: document excerpt, defaulting to the first 120 characters of
  `chunk_text`.

## Status Values

- `success`：成功。
- `clarification_required`：问题存在歧义，`message` 中返回 Agent 的澄清问题。
- `agent_limit_reached`：达到最大迭代数或重复工具调用阈值后安全停止。
- `tool_error`：非检索工具不存在、参数无效或执行失败。
- `invalid_query`：问题为空或无效。
- `no_relevant_context`：知识库没有足够上下文。
- `retrieval_error`：检索服务异常。
- `llm_error`：模型服务异常。

- `success`: request completed successfully.
- `clarification_required`: the query is ambiguous; `message` contains the
  Agent's clarification question.
- `agent_limit_reached`: execution stopped safely after reaching an iteration
  or repeated-call limit.
- `tool_error`: a non-retrieval tool is missing, receives invalid arguments, or
  fails during execution.
- `unsupported`: the request is outside the current capability boundary.
- `invalid_query`: the query is empty or invalid.
- `no_relevant_context`: the knowledge base contains insufficient context.
- `retrieval_error`: the retrieval service failed.
- `llm_error`: the model service failed.

## Error Response

```json
{
  "trace_id": "trace-xxxxxxxx",
  "status": "invalid_query",
  "answer": "",
  "message": "Please enter a valid question.",
  "citations": []
}
```

## Web Handling

- For `status == success`, display `answer` and `citations`.
- For `status == clarification_required`, display `message` and allow the user
  to reply under the same `session_id`.
- For other non-success statuses, display `message` and do not display the empty
  `answer`.
- Include `trace_id` in logs and issue reports.
- Match citation markers such as `[1]` and `[2]` by `citation_id`.

## CP2 Conversation Rules

- Web must pass the same `session_id` throughout one conversation when
  multi-turn context is enabled.
- An empty `session_id` produces a stateless single-turn request.
- Current memory is short-term, in-process Agent memory and is not shared across
  restarts or multiple workers.
- Agent public response fields remain unchanged. Iteration counts and tool
  traces stay in internal Agent run summaries and logs.

### Original source location (2026-10-20)

Citation, RetrievalResult and Evidence carry optional one-based `page_start` / `page_end`, plus `table_id` / `cell_range`. Values are copied from the indexed chunk, never inferred from the model answer. Missing legacy positions remain null/empty. These fields describe the matched child; expanded parent context may cover other locations.

### Asynchronous upload progress and job access (2026-10-20)

A successful upload response with `job_id` means accepted, not indexed. BFF `/api/jobs/:id` proxies the authenticated Agent job status. Clients wait for `succeeded` before using the document; failed/cancelled/timeout states are explicit. Job status reads require the creator, same-tenant administrator, or current document access; cancellation requires creator or same-tenant administrator. Other users/tenants receive 404.

Original table evidence also propagates page_number to optional Citation page_start/page_end and retains original page date/unit headers. An explicitly labelled native_page_text fallback becomes document_read evidence, with no detected-table or cell claim.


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

M1 final acceptance (2026-10-22): 261 checks passed, zero failed. See `docs/upgrade/M1_FINAL_ACCEPTANCE_20261022_ZH.md`. Runtime `LLM_ENABLE_THINKING` is optional: unset preserves the provider default; an explicit per-stage setting takes precedence. The standalone query preparation bypass accepts up to 512 characters while retaining history/reference/complexity guards. Financial answers preserve reported row operands and final requested precision; positive percentage decline uses `(old-new)/old*100`.
# M3 additions (2026-10-23)

M3 APIs and fixed ownership/budget fields are specified in `API_CONTRACT.md` under “M3 region interpretation and evidence calculations”. Public inspection accepts source identifiers and regions, never object paths, source versions, model credentials or numeric operands. Three optional registered tools reuse these services and require the active authorized manifest. Structured cell evidence and derived calculation evidence are separate from ordinary retrieved passages. Visual interpretations remain non-authoritative and require review. Private Research remains gated until M5; existing approval semantics are preserved.

# M4 additions (2026-10-23)

Offline Wiki APIs and resource bounds are specified in `API_CONTRACT.md` under “M4 offline Wiki build and review”. PostgreSQL owns build revisions, audit events, publication generation and rebuildable search projections. Enterprise/personal partitions remain separate and actor-bound. Every claim/title/alias/navigation entry has complete original dependencies; Wiki is never original citation evidence. Generation nominates candidates, while exact quote binding and explicit review govern publication. Model, prompt, parser/projection/source versions and compiler hash participate in input fingerprints. Input changes cannot overwrite prior revision content. No M5 Agent navigation tools, shared private Wiki, Research or memory integration are enabled by M4.
# M5 跨层增量契约

- Toolset 注册 `wiki_search / wiki_read_page / wiki_read_sources / wiki_search_evidence`。前三者只返回导航，最后一项重新检索原件才生成 Evidence；完整 SourceRef 贯通全文/表格读取。
- Research 原始 Evidence、结构化单元格、带叶子依赖的计算、待复核视觉观察分别保留；禁止模型自造 operands。允许工具在计划审批前具体化；任务执行不会添加计划外的默认工具。
- BFF 为 Wiki/Memory 提供有限路径授权代理，浏览器不传身份。私人分支保留 owner 且不自动创建 Topic；公开化与挂入 Topic 继续拒绝私人依赖。
- 编辑、重新生成、删消息、删会话先成功失效 Agent epoch，再修改 Web 持久化消息；失效失败返回错误，不静默继续。生成途中会话 epoch 改变时拒绝旧结果。来源检查与流式释放仍有已发送内容不可撤回的边界。
- `deploy/docker-compose.m5.yml` 与启动脚本 `-Stage M5` 启用治理；`-Stage M4` 为功能开关回退，007 为保留的非破坏性表。代码回退使用阶段源归档，前端旧镜像继续保留。


M6 离线 Wiki 的服务商请求时限由 `WIKI_LLM_TIMEOUT_SECONDS` 配置，默认 120 秒，允许 1–180 秒；拒绝零、负数、NaN 和无限值。提交时固定到构建 config 的 `provider_timeout_seconds`；旧构建缺失该字段仍按 60 秒执行。没有隐式重试；超时任务失败、不发布，需显式新请求重试。该配置不改变在线问答超时或输出 Token 预算。

M6 另以 `WIKI_LLM_ENABLE_THINKING` 独立控制离线提议的思考模式，未设置时兼容沿用 LLM_ENABLE_THINKING；M6 部署为 false。实际值固定到构建 config.thinking，Worker 按已提交值调用，配置不一致不得静默改变旧任务。Agent、Worker、Dispatcher 的模型与离线配置需一致；在线问答思考模式不受该项影响。
