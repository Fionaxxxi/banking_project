# CP2 Research Graph 优化开发计划

## 1. 文档目的

本文档在《CP2 New Stage Plan：性能优化与研究型 Agent》的基础上，结合后续关于图式工作流、简单任务快速路径、工具层与 Skills 的讨论，形成下一阶段统一开发方案。

本文档描述的是后续目标架构与开发提案。当前已经稳定对外的 `/api/chat`、`ChatResponse` 和 Tool Registry 契约仍以现有 API 文档为准；本文新增的 `/api/research/*` 接口需要在实现阶段单独评审和冻结。

下一阶段的总体目标是将 CP2 从单一 Agent Runner 演进为：

> 分层任务路由 + 轻量 Chat Workflow + 图式 Research Workflow + 共享工具与证据基础设施 + 可配置 Skills。

核心设计原则：

- 简单任务不进入完整 Research Graph，继续保持低延迟。
- 中等复杂任务使用少量子查询和证据融合。
- 长时间、多来源、正式报告类任务进入独立 Research Workflow。
- Research 使用 Job API、状态机、Checkpoint 和事件流。
- Chat 与 Research 共享 LLM、Tool Registry、Retrieval、Evidence、Citation、Memory 和 Trace 等基础设施，但不共享可变运行状态。
- 第一版采用模块化单体，不立即拆成微服务。
- 第一版采用固定主干图、动态任务 DAG 和受限回边，不实现完全自治的 Supervisor。
- Tool 表示原子能力，Skill 表示某类任务的方法，Graph 负责执行顺序与状态控制。

---

## 2. 总体架构决策

产品层仍表现为同一个 AI 助手，系统内部根据任务复杂度进入不同执行链路：

```mermaid
flowchart TB
    U["用户输入"] --> API["统一 API / BFF"]
    API --> ROUTER["Task Router"]

    ROUTER -->|"L0 固定响应"| DIRECT["Direct Response"]
    ROUTER -->|"L1 简单问答"| FAST["Fast Chat Workflow"]
    ROUTER -->|"L2 中等复杂任务"| STANDARD["Standard Chat Workflow"]
    ROUTER -->|"L3 研究任务"| RESEARCH_API["Research Job API"]

    subgraph FastPath["简单任务"]
        FAST --> FA["规则或一次结构化分析"]
        FA --> FT{"是否需要工具"}
        FT -->|"否"| FG["直接生成回答"]
        FT -->|"是"| FR["最多一次检索"]
        FR --> FE["Evidence Gate"]
        FE --> FG
    end

    subgraph StandardPath["中等复杂任务"]
        STANDARD --> SA["Unified Query Analyzer"]
        SA --> SP["轻量 QueryPlan"]
        SP --> SS["少量并行子查询"]
        SS --> SM["Evidence Merge"]
        SM --> SE["Evidence Gate"]
        SE --> SG["Answer Generator"]
        SG --> SC["Citation Checker"]
    end

    subgraph ResearchPath["研究任务"]
        RESEARCH_API --> JOB["Research Job Manager"]
        JOB --> BRIEF["Research Brief"]
        BRIEF --> PLAN["Planner"]
        PLAN --> VALIDATE["Plan Validator"]
        VALIDATE --> APPROVAL{"需要用户确认？"}
        APPROVAL -->|"是"| WAIT["等待批准或修改"]
        WAIT --> PLAN
        APPROVAL -->|"否或已批准"| SCHEDULER["DAG Scheduler"]

        SCHEDULER --> W1["Research Worker A"]
        SCHEDULER --> W2["Research Worker B"]
        SCHEDULER --> WN["Research Worker N"]

        W1 --> STORE["Evidence Store"]
        W2 --> STORE
        WN --> STORE

        STORE --> COVERAGE{"Coverage Gate"}
        COVERAGE -->|"证据不足且未重规划"| REPLAN["最多一次 Replan"]
        REPLAN --> SCHEDULER
        COVERAGE -->|"充分"| WRITER["Report Writer"]
        WRITER --> VERIFY["Claim / Citation Verifier"]
        VERIFY -->|"报告可修复，最多一次"| WRITER
        VERIFY -->|"通过"| REPORT["Markdown / Word / PDF Report"]
    end

    subgraph Shared["共享基础设施"]
        LLM["LLM Gateway / Model Router"]
        TOOLS["Tool Registry / Executor"]
        RETRIEVAL["Retrieval Gateway"]
        EVIDENCE["Evidence Contract"]
        MEMORY["Memory / State Store"]
        OBS["Trace / Metrics / Audit"]
        BUDGET["Budget / Rate Limit"]
        SECURITY["Permission / Content Security"]
    end

    FAST --> Shared
    STANDARD --> Shared
    JOB --> Shared
```

### 2.1 四级任务路由

| 等级 | 典型任务 | 执行方式 | 默认预算 |
|---|---|---|---|
| L0 Direct | 闲聊、系统帮助、固定说明 | 规则路由后直接回答 | 不调用检索 |
| L1 Fast Chat | 单一、明确的知识问题 | 一次分析、最多一次检索 | 1 次检索 |
| L2 Standard Chat | 比较、摘要、少量子问题 | 轻量计划、少量并行、证据融合 | 2～4 个子查询 |
| L3 Research | 多来源调研、技术选型、正式报告 | Job + DAG + 并行研究 + 报告校验 | 默认最长 5 分钟 |

路由主要判断：

- 是否只有一个明确目标；
- 是否需要多个数据源；
- 是否存在前后依赖；
- 是否需要正式计划或报告；
- 是否要求比较多个对象；
- 是否预计需要多次搜索；
- 是否需要用户审批；
- 是否属于长时间运行任务。

任务可以逐级升级：

```text
Direct
→ 发现需要证据
→ Fast Chat
→ 单次检索仍不足
→ Standard Chat
→ 需要正式研究
→ 提示用户切换 Research
```

不建议未经用户确认，自动把普通问题升级成高成本 Research Job。

---

## 3. Research Graph 完整执行流程

```mermaid
flowchart TD
    START(["Research Job Created"]) --> INIT["初始化 Job、预算和 Trace"]
    INIT --> BRIEF["生成 Research Brief"]
    BRIEF --> PLAN["生成 ResearchPlan"]
    PLAN --> VALIDATE{"Plan Validator"}

    VALIDATE -->|"空任务、重复或循环依赖"| REPAIR["修复计划"]
    REPAIR --> PLAN

    VALIDATE -->|"合法"| APPROVE{"需要审批？"}
    APPROVE -->|"是"| WAIT["awaiting_approval"]
    WAIT -->|"用户修改"| PLAN
    WAIT -->|"用户批准"| READY["ready"]
    APPROVE -->|"否"| READY

    READY --> SCHEDULE["计算 Ready Tasks"]
    SCHEDULE --> LIMIT{"是否有可执行任务？"}
    LIMIT -->|"有"| EXECUTE["受限并行执行：最多 3 个"]
    EXECUTE --> NORMALIZE["Evidence Normalizer"]
    NORMALIZE --> DEDUP["来源去重、排序和存储"]
    DEDUP --> SNAPSHOT["保存 Checkpoint"]
    SNAPSHOT --> SCHEDULE

    LIMIT -->|"全部结束"| COVERAGE{"Coverage Gate"}
    COVERAGE -->|"不足且 replan_count = 0"| REPLAN["定向补充任务"]
    REPLAN --> VALIDATE

    COVERAGE -->|"不足且不能重规划"| DEGRADED{"能否降级交付？"}
    DEGRADED -->|"否"| FAILED(["Failed"])
    DEGRADED -->|"是"| OUTLINE["生成报告大纲"]

    COVERAGE -->|"充分"| OUTLINE
    OUTLINE --> WRITE["Report Writer"]
    WRITE --> CLAIMS["提取 Claim–Evidence Map"]
    CLAIMS --> VERIFY{"Verifier"}

    VERIFY -->|"引用或表达可修复"| REWRITE["最多一次报告修复"]
    REWRITE --> VERIFY
    VERIFY -->|"严重缺少证据"| FAILED
    VERIFY -->|"通过"| COMPLETE["保存报告与最终 Snapshot"]
    COMPLETE --> DONE(["Completed"])
```

### 3.1 Graph Runtime 与业务节点边界

```text
Graph Definition
负责节点、边、条件路由和允许的回边

Graph Runtime
负责状态推进、Checkpoint、恢复和事件发布

Task Scheduler
负责解析 ResearchTask 依赖和选择 Ready Tasks

Executor
负责并发、超时、重试、取消和资源隔离

Business Node
负责 Brief、Plan、Research、Coverage、Writer、Verifier

Tool Layer
负责搜索、读取、查询、计算等原子能力
```

模型不能自由决定任意跳转。模型只能输出结构化判断，由代码和策略完成最终路由。

第一版只允许以下受限回边：

```text
Plan Validator → Planner：计划修复，最多 2 次
Coverage Gate → Scheduler：Replan，最多 1 次
Verifier → Writer：报告修复，最多 1 次
```

---

## 4. 核心领域契约

现有 `QueryPlan` 继续服务 Chat。Research 建立独立契约，避免为了兼容长任务而不断扩张 Chat 契约。

```python
class ResearchJob:
    research_id: str
    user_id: str | None
    session_id: str | None
    request: ResearchRequest
    plan: ResearchPlan | None
    status: ResearchStatus
    budget: ResearchBudget
    report_id: str | None
    version: int


class ResearchPlan:
    research_id: str
    objective: str
    report_spec: ReportSpec
    tasks: list[ResearchTask]
    source_scope: list[str]
    max_total_searches: int
    max_parallel_tasks: int
    status: str


class ResearchTask:
    task_id: str
    question: str
    purpose: str
    dependencies: list[str]
    source_scope: list[str]
    acceptance_criteria: list[str]
    max_searches: int
    status: str
    evidence_ids: list[str]
    attempts: int


class Evidence:
    evidence_id: str
    research_id: str
    task_id: str
    source_type: str
    canonical_uri: str
    title: str
    excerpt: str
    content_ref: str
    published_at: datetime | None
    retrieved_at: datetime
    tool_name: str
    relevance_score: float
    quality_score: float | None
    trust_level: str
    metadata: dict
```

建议补充两个关键契约：

- `AcceptanceCriteria`：使 Coverage Gate 能基于明确标准判断任务是否完成。
- `ClaimEvidenceMap`：使 Verifier 能判断引用是否真正支持结论，而不只是检查引用是否存在。

Graph Context 只保存 `plan_id`、`evidence_ids`、`report_id` 和 `checkpoint_id` 等引用。网页全文、文档正文和报告正文放入 Evidence Store 或对象存储，避免状态对象持续膨胀。

---

## 5. 新增及调整模块

### 5.1 建议目录结构

```text
agent/agent/
├── api/
│   ├── chat_routes.py
│   └── research_routes.py
├── routing/
│   ├── task_router.py
│   ├── complexity.py
│   └── schemas.py
├── chat/
│   ├── application.py
│   ├── fast_workflow.py
│   └── standard_workflow.py
├── workflow/
│   ├── definition.py
│   ├── graph.py
│   ├── runtime.py
│   ├── executor.py
│   ├── checkpoint.py
│   ├── router.py
│   └── errors.py
├── research/
│   ├── application.py
│   ├── schemas.py
│   ├── context.py
│   ├── graph_definition.py
│   ├── state_machine.py
│   ├── events.py
│   ├── planner.py
│   ├── plan_validator.py
│   ├── scheduler.py
│   ├── coverage.py
│   ├── writer.py
│   ├── verifier.py
│   ├── nodes/
│   └── repositories/
├── evidence/
│   ├── schemas.py
│   ├── normalizer.py
│   ├── store.py
│   ├── deduplicator.py
│   ├── ranker.py
│   ├── gate.py
│   └── citation.py
├── skills/
│   ├── registry.py
│   ├── loader.py
│   ├── schemas.py
│   └── builtin/
├── runtime/
│   ├── runner.py
│   ├── budget.py
│   ├── cancellation.py
│   └── lifecycle.py
├── tools/
├── retrieval/
├── llm/
├── memory/
├── trace/
└── bootstrap.py
```

### 5.2 模块说明

#### Task Router

统一判断任务执行等级，优先使用确定性规则，边界不清时才调用轻量模型。

```python
class TaskRoute:
    level: Literal["direct", "fast_chat", "standard_chat", "research"]
    needs_clarification: bool
    reason: str
    estimated_searches: int
```

#### Research Job Manager

负责创建、读取、审批、取消、重试和恢复研究任务；聚合 Job 与 Task 状态；管理 Snapshot；发布 SSE 事件。

#### Graph Runtime

负责读取 Graph Definition、执行节点和条件边、保存节点输入输出、创建 Checkpoint、从 Checkpoint 恢复、防止非法循环、传播取消信号和记录节点级 Trace。第一版使用代码定义图，不开发拖拽编辑器。

#### Research Planner

产出结构化 `ResearchPlan`，明确每个子任务的目的、依赖、来源范围、搜索预算和验收条件。

#### Plan Validator

通过确定性规则检查空任务、明显重复、循环依赖、不可达任务、任务数量、验收条件、工具权限和总预算。

#### Scheduler 与 Executor

Scheduler 决定哪些任务现在可以执行；Executor 负责如何执行，包括并发、超时、重试、取消和资源隔离。

默认限制：

```text
max_tasks = 6
max_parallel_tasks = 3
max_searches_per_task = 3
max_retries_per_task = 1
max_replan = 1
max_report_repair = 1
max_total_runtime = 5 minutes
```

#### Evidence Store

Evidence 成为跨阶段的权威数据。工具结果必须经过规范化、来源身份统一、去重和存储后，才能进入 Coverage 和 Writer。

#### Coverage Gate

结合任务验收条件、来源数量、来源多样性、对象对称覆盖、时效性和关键证据缺口判断是否完成，不能只让模型凭感觉返回“充分”。

#### Claim–Evidence Verifier

检查事实型 Claim 是否有 Evidence、引用是否真正支持 Claim、链接是否可访问、是否使用了 Evidence Store 以外的来源，以及报告是否披露证据不足和研究局限。

#### Budget Manager

统一管理 LLM Token、搜索次数、抓取次数、节点运行时间、并发、重试、Replan 和用户级配额。并行 Worker 必须从同一个 Job 预算原子扣减。

#### Bootstrap / Application Lifecycle

在 FastAPI lifespan 中初始化并复用 LLM Client、Tool Registry、Tool Executor、HTTP/Search Client、数据库连接池、ChatApplication 和 ResearchApplication，解决每个请求重复初始化资源的问题。

#### Skill Registry

Skill 是 Research Graph 的任务方法配置包，可以定义适用条件、必要输入、Planner 配置、允许工具、Coverage Policy、报告模板、默认预算、专项验证器和评测集，但不能绕过 Tool Registry、Budget Manager 或 Citation Gate。

---

## 6. Research 状态机与接口提案

### 6.1 Job 状态

```text
queued
planning
awaiting_approval
ready
researching
coverage_check
synthesizing
verifying
paused
completed
failed
cancelled
```

### 6.2 Task 状态

```text
pending → ready → running → succeeded
                    ├→ retrying
                    ├→ failed
                    └→ cancelled
```

单个非关键 Worker 失败不应立即导致 Job 失败。Scheduler 应根据任务重要性和现有证据选择重试、降级、跳过非关键任务、带局限性继续生成报告或终止任务。

### 6.3 API 提案

```text
POST /api/research/jobs
GET  /api/research/jobs/{research_id}
POST /api/research/jobs/{research_id}/approve
POST /api/research/jobs/{research_id}/cancel
POST /api/research/jobs/{research_id}/retry
GET  /api/research/jobs/{research_id}/events
GET  /api/research/jobs/{research_id}/report
```

Research 使用异步 Job 模式：创建任务后立即返回 `research_id`，后台执行，通过查询接口和 SSE 获取进度。不得依赖一个持续数分钟的同步 HTTP 请求。

---

## 7. 四阶段完整开发计划

建议继续由两名成员协作：

- 成员 A：研究逻辑、Research API 业务层、图业务节点、Skill 和输出质量。
- 成员 B：图运行时、工具契约、Evidence 存储、持久化和可观测性。

两人共同冻结跨模块契约，避免各自实现完成后再被动联调。每个阶段都以“A 提供确定性业务节点和 Mock，B 接入运行时，两人共同完成 E2E”作为共同交付点。

### 阶段一：Chat 基线优化与统一契约

建议周期：第 1 周。

#### 阶段目标

保证现有 Chat 快、稳、可测，并冻结 Research 开发所需的公共契约。

#### 成员 A

- 合并 Intent、Clarification、Rewrite、Planning 为一次结构化 `UnifiedQueryAnalyzer` 调用。
- 增加 L0/L1/L2/L3 `TaskRouter`。
- 增加 Direct 与 Fast Chat 快速路径。
- 修复 QueryPlan 参数被模型 Tool Call 覆盖的问题。
- 修复空 Evidence 仍返回 `success` 的问题。
- 定义 `ResearchRequest`、`ResearchBrief`、`ResearchPlan`、`ResearchTask`、`ReportSpec` 和 `AcceptanceCriteria`。
- 建立任务路由和复杂度测试集。

#### 成员 B

- 建立 Chat 性能基线：P50/P95、各阶段耗时、LLM 调用数、Token 和工具耗时。
- 将 Agent、ToolRegistry、SearchTool 和 LLM Client 改为应用生命周期复用。
- 实现 `bootstrap.py` 和 FastAPI lifespan 初始化。
- 统一 Tool Contract、Evidence Contract 和错误结构。
- 增加 readiness、Mock Runtime 和稳定验收脚本。
- 建立 Trace 阶段计时和调用成本记录。

#### 共同任务

- 冻结 Tool、Evidence、ResearchPlan 基础契约。
- 明确 Agent、Toolset、Persistence 的模块边界。
- 完成 Chat 回归测试和接口兼容检查。

#### 验收标准

- 当前 Agent 测试全部通过。
- 普通问题进入检索前最多一次 LLM 调用。
- 简单任务不进入 Research Workflow。
- 标题生成移出关键回答路径。
- 单次请求不重新初始化工具和模型客户端。
- 同环境 Chat P95 相对基线降低至少 40%。
- TaskRouter 在测试集中不存在明显的高成本误升级。

### 阶段二：Research Graph、Job 状态与 Local Research MVP

建议周期：第 2～3 周。

#### 阶段目标

建立可运行、可查询、可取消、可恢复的图式研究骨架，完成单 Worker 的本地文档研究闭环。

#### 成员 A

- 实现 Research Brief Generator。
- 实现 Research Planner：目标拆分、去重、依赖、数据源范围、任务预算和 Acceptance Criteria。
- 实现 Plan Validator。
- 实现 Research Graph Definition。
- 实现 Brief、Planner、Approval、Local Research Worker、Coverage、Writer 和 Verifier 节点。
- 支持用户批准或修改研究计划。
- 实现 Research Job API 业务层，包括请求响应、审批和状态转换规则。
- 定义 SSE 业务事件及各节点的事件触发时机。
- 实现第一个 `document_summary` Skill。
- 实现 Skill Registry、Skill Loader 和配置校验。
- 为 Planner、Worker、Writer 和 Verifier 提供确定性 Mock 与测试夹具。

#### 成员 B

- 实现 Graph Runtime：节点执行、条件边、最大跳转次数、Checkpoint 和恢复。
- 实现 Research Job 状态机和 Repository。
- 实现 Job、Task、Event 和 Snapshot 持久化。
- 实现 Cancel、Retry、Timeout 和 Budget Manager。
- 实现 Evidence Store 和 Evidence Normalizer。
- 实现 SSE 事件传输通道和事件持久化，承载 `job_created`、`plan_ready`、`awaiting_approval`、`task_started`、`source_found`、`task_completed`、`report_started`、`job_completed` 和 `job_failed` 等业务事件。
- 建立 Graph Runtime、状态机和恢复测试。

#### 阶段产物

- Research Job API 提案落地并完成接口评审。
- Local Research Mock Demo。
- Research Graph 与状态机测试。
- 文档总结 Skill 初版。

#### 验收标准

- Local Research 可基于知识库和指定文档完成报告。
- Job 创建后立即返回 `research_id`。
- 研究计划可以批准、修改或取消。
- 每个节点拥有独立状态、事件和 Trace。
- 服务中断后可从最后一个成功 Checkpoint 恢复。
- Writer 只能消费 Evidence Store。
- Mock E2E 不依赖真实 LLM、Milvus 或 Web Search。
- 单 Worker 失败不会丢失已经保存的 Evidence。

### 阶段三：动态任务 DAG、受限并行与严格证据门禁

建议周期：第 4 周。

#### 阶段目标

让 ResearchPlan 真正并行执行，并建立可交付报告需要的严格证据和引用质量控制。

#### 成员 A

- 实现 Scheduler 业务规则：解析 dependencies、选择 Ready Tasks、识别阻塞任务和允许非关键任务降级。
- 实现任务级 Research Worker Prompt 和上下文隔离。
- 实现 Coverage Policy：子问题覆盖、对象对称覆盖、来源数量、来源多样性和时效性。
- 实现最多一次定向 Replan。
- 实现 Claim 提取、Claim–Evidence 映射和匹配策略。
- 实现总结型、比较型和调研/技术选型型三类报告模板。
- 实现 `multi_entity_comparison` 和 `technology_selection` Skills。

#### 成员 B

- 实现带 Semaphore 的 Async Executor。
- 实现取消信号向 Worker、Tool Executor 和外部请求传播。
- 实现总预算原子扣减。
- 实现 URL 规范化、来源去重、内容指纹、Evidence 排序和 Evidence Merge。
- 为 Claim–Evidence Map 提供存储查询和确定性一致性检查。
- 将 Citation Checker 升级为严格出口门禁，负责引用存在性、可访问性和来源一致性校验。
- 实现来源质量、失效链接和重复引用检查。
- 完成并发、部分失败、超时、取消和恢复测试。

#### 验收标准

- 独立任务可在并发上限内执行。
- 有依赖任务严格按 DAG 顺序执行。
- 不允许任务依赖环。
- 最大并发、搜索、重试和 Replan 均受硬限制。
- 单个 Worker 失败不会立即导致整个 Job 失败。
- 所有事实型报告 Claim 均能映射到 Evidence。
- Writer 无权创建新来源。
- Coverage 不足时只补充缺失任务，不全量重跑。
- 报告能明确披露来源不足和研究局限。

### 阶段四：Web Research、Skills、评测与生产化准备

建议周期：第 5～6 周。

#### 阶段目标

接入互联网研究能力，完成可量化评测与联调，并形成可持续扩展的 Tool + Skill 体系。

#### 成员 A

- 完成 Web Research Planner 和来源选择策略。
- 完善 `document_summary`、`multi_entity_comparison` 和 `technology_selection` 三个内置 Skills。
- 建立 15～20 个研究任务数据集，覆盖文档总结、现状调研、多对象比较、技术选型和项目分析。
- 评估 Plan 合法率、子问题覆盖率、报告完整性、Skill 匹配准确率和不必要 Research 升级率。
- 负责 Research API、流程图、Web 联调和使用说明。

#### 成员 B

- 接入 `web_search` 和 `fetch_url`。
- 实现网页正文提取、URL Canonicalization、内容缓存、来源质量判断、不可信内容隔离和 Prompt Injection 扫描。
- 建立 citation correctness、claim support、source diversity、evidence coverage 和 unsupported claim rate 指标。
- 记录 Token、LLM 调用次数、搜索和抓取次数、P50/P95、Job 总耗时以及失败与恢复原因。
- 将 Chat 回归、Research Mock E2E、Graph 恢复和性能基线加入 CI。
- 完成鉴权、用户隔离、限流、数据权限、告警以及 Redis/PostgreSQL 迁移的生产化差距清单。

#### 共同任务

- 完成 Toolset 联调和 Research Web Demo。
- 完成 Skill 版本与 Tool 版本兼容测试。
- 完成最终验收和交接文档。
- 评估是否需要将 Research Worker 拆成独立进程。

#### 验收标准

- Chat 性能不因 Research 功能下降。
- Local Research 与 Web Research 均能完整执行。
- Research Job 可以查询、取消和失败恢复。
- 所有工具调用受权限、预算和 Trace 控制。
- 外部内容不能修改系统指令和工具权限。
- 三个内置 Skill 均有独立评测集。
- Mock E2E 在无真实外部依赖的环境中稳定运行。
- 真实 Web Research 能输出可访问、可验证的引用。
- CI 能检测 Graph、Evidence、Citation 和性能回归。

---

## 8. A/B 长期分工

### 8.1 成员 A：研究逻辑与产品能力负责人

长期负责：

- Task Router 业务规则；
- Unified Query Analyzer；
- Research Brief；
- Planner；
- Plan Validator；
- Scheduler 业务规则；
- Coverage Policy；
- Replan；
- Report Outline；
- Report Writer；
- Research Job API 业务契约和状态转换规则；
- SSE 业务事件定义与节点触发规则；
- Claim 提取与 Claim–Evidence 映射策略；
- Skill 设计、Registry、Loader 和配置校验；
- 业务节点 Mock 与测试夹具；
- 研究任务数据集；
- 报告质量评测。

核心目标：

> 保证系统知道为什么研究、研究什么、如何拆分、何时完成以及如何表达结果。

### 8.2 成员 B：运行时、工具、证据与质量负责人

长期负责：

- 性能 Benchmark；
- 应用生命周期和资源复用；
- Graph Runtime；
- Async Executor；
- Job State；
- Checkpoint；
- Cancel、Retry 和 Resume；
- Budget Manager；
- Evidence Store；
- Tool Contract；
- Job、Task、Event 和 Snapshot Repository；
- SSE 传输通道与事件持久化；
- Claim–Evidence 存储查询和确定性一致性检查；
- Citation Verifier；
- Trace、Metrics 和 CI；
- 故障、并发与安全测试。

核心目标：

> 保证任务跑得动、跑得快、不会失控、可以恢复并且结果可追踪。

### 8.3 共同负责与冻结契约

以下契约不能由单人单方面修改：

- `ResearchPlan`
- `ResearchTask`
- `AcceptanceCriteria`
- `Evidence`
- `ToolResult`
- `ClaimEvidenceMap`
- Graph Node 输入输出
- Job/Event API
- Skill Manifest

建议为这些契约增加版本号，并在 CI 中执行兼容性测试。

### 8.4 工作协作方式




每个阶段使用相同的协作闭环：

```text
成员 A 提供结构化业务契约、确定性节点和 Mock
→ 成员 B 接入 Graph Runtime、Repository 和外部能力
→ 两人共同完成阶段 E2E、故障回归和验收
```

A 的主要风险来自模型效果、Prompt 和评测反馈；B 的主要风险来自并发、持久化、恢复和外部系统联调。因此阶段验收必须以可运行的纵向闭环为单位，不能只按模块数量判断完成度。

---

## 9. Skills 建设方案

Skills 建议开发，但从阶段二后半段开始，不应阻塞 Tool 和 Graph 基础能力。

```text
Tool：系统能执行什么原子动作
Skill：如何组合工具完成某类任务
Graph：何时执行、如何流转、如何恢复
Runtime：并发、预算、取消和状态
```

Skill 推荐结构：

```text
skill.yaml
prompts/
schemas/
templates/
validators/
evals/
README.md
```

第一批 Skills：

1. `document_summary`
2. `multi_entity_comparison`
3. `technology_selection`

Skill 可以配置工具白名单、Planner 策略、Coverage Policy、报告模板和预算，但不能拥有任意代码执行权，不能动态导入未知代码，也不能绕过 Tool Registry、Budget Manager、权限检查或 Citation Gate。

---

## 10. 建议工具层开发的工具

### 10.1 P0：Local Research 基础工具

| 工具 | 作用 | 备注 |
|---|---|---|
| `search_documents` | 检索本地知识库 | 返回统一 Evidence |
| `get_document` | 按文档 ID 获取内容 | 支持分页或片段 |
| `search_within_document` | 在指定文档内搜索 | 适合定向研究 |
| `list_topic_documents` | 列出主题下可用文档 | 支持权限过滤 |
| `get_document_outline` | 获取章节、页码和结构 | 支持分章节研究 |
| `calculate` | 执行确定性计算 | 比率、增长率、汇总 |

### 10.2 P0：Web Research 工具

| 工具 | 作用 | 备注 |
|---|---|---|
| `web_search` | 搜索并发现候选来源 | 不直接返回完整正文 |
| `fetch_url` | 获取网页正文和元数据 | 与搜索能力分离 |
| `check_url_access` | 检查链接是否可访问 | 用于引用验证 |
| `extract_web_metadata` | 提取作者、日期和站点 | 支持来源质量判断 |

### 10.3 P0：Evidence 内部组件

这些能力通常作为工具层或 Evidence 层内部组件，不直接暴露给模型：

| 组件 | 作用 |
|---|---|
| `normalize_evidence` | 统一不同工具输出 |
| `canonicalize_source` | 规范化 URL 和文档身份 |
| `deduplicate_sources` | 来源和内容指纹去重 |
| `extract_passages` | 提取相关证据片段 |
| `rank_evidence` | 按相关性、质量和时效排序 |
| `merge_evidence` | 合并多个任务的证据 |
| `assess_source_quality` | 评估来源质量 |
| `verify_claim_support` | 验证 Claim 是否被 Evidence 支持 |
| `verify_citations` | 验证引用存在性和完整性 |

### 10.4 P1：文档分析工具

| 工具 | 作用 |
|---|---|
| `parse_document` | 解析 PDF、Word、PPT 和 Excel |
| `extract_table` | 提取表格并保留页码和来源 |
| `extract_document_metadata` | 提取作者、版本和日期 |
| `get_page_content` | 获取指定页或区域内容 |
| `render_report` | 导出 Word/PDF |
| `export_citations` | 生成统一参考文献格式 |

### 10.5 P1：结构化业务数据工具

| 工具 | 作用 |
|---|---|
| `query_dataset` | 查询经过批准的数据集 |
| `get_metric` | 获取定义明确的业务指标 |
| `get_timeseries` | 获取时间序列 |
| `compare_entities` | 以统一字段读取多个对象 |
| `run_readonly_query` | 执行校验后的只读查询 |

首版不建议直接提供任意 SQL。应先校验数据集、字段、权限、过滤条件和查询成本。

### 10.6 P1：安全与运行控制组件

| 组件 | 作用 |
|---|---|
| `scan_untrusted_content` | 检查网页和文档提示注入 |
| `check_source_permission` | 检查用户是否有权访问来源 |
| `get_job_status` | 查询 Job 状态 |
| `cancel_job` | 请求取消任务 |
| `get_budget` | 查询剩余预算 |
| `check_data_classification` | 检查数据安全级别 |

Job、预算和取消能力应主要由 Graph Runtime 使用，不开放给普通 Research Worker 自由调用。

### 10.7 工具统一契约建议

```python
class ToolRequest:
    tool_call_id: str
    research_id: str | None
    task_id: str | None
    arguments: dict
    timeout_ms: int
    trace_id: str


class ToolResult:
    tool_call_id: str
    status: str
    data: object | None
    evidence: list[Evidence]
    error: ToolError | None
    usage: ToolUsage
```

每个工具还应声明版本、输入输出 Schema、风险等级、默认超时、并发上限、权限、幂等性、成本等级、数据分类和是否支持取消。

---

## 11. 推荐实施顺序与最终验收

推荐实施顺序：

```text
Chat 性能与统一契约
→ Local Research 工具
→ Research Graph 和持久化
→ Evidence/Citation 严格门禁
→ 动态 DAG 和受限并行
→ Web Research 工具
→ 三个高价值 Skills
→ 评测、CI 和生产化
```

最终验收应满足：

- 普通 Chat 性能不因 Research 功能下降；
- 简单任务不会错误进入高成本 Research Graph；
- Planner 产出的任务没有循环依赖和明显重复；
- 独立任务可受限并行，有依赖任务严格按 DAG 执行；
- Research Job 可查询、审批、取消、重试和恢复；
- 单个 Worker 失败不会导致已保存的研究结果丢失；
- 所有事实型报告 Claim 都能映射到 Evidence；
- Writer 不能自行检索或创建新来源；
- 外部网页和文档不能改变系统指令、权限和预算；
- Mock E2E 可在无真实 LLM、Milvus 和 Web Search 的环境中稳定运行；
- 三个首批 Skill 均具备版本化配置和独立评测集。

在两名开发成员的现实配置下，建议总周期为 6 周。若必须压缩到 5 周，应缩小阶段二的功能范围，先完成单 Worker Local Research，避免牺牲 Checkpoint、Evidence 门禁和 Mock E2E 等决定系统可靠性的能力。
