# Agent 全层优化升级计划

## 1. 文档定位与执行原则

本文档是 Agent 后续优化升级的统一执行计划，参考：

- `Deep Research.docx`：复杂研究任务应具备主动探索、计划确认、动态调整、长程记忆、故障恢复和结果自检能力。
- `cp2_research_graph_optimized_development_plan_zh.md`：采用分层路由、Research Graph、Job/Checkpoint、Evidence、Citation、Tool 和 Skill 的架构思路。

以下内容是本项目的正式约束，优先级高于参考文档中的组织方式：

1. 后续全部由本人开发，不按成员 A/B 分工，不拆分任务所有权。
2. 权限隔离是项目整体特色，必须贯穿 API、路由、工具、检索、文档解析、任务状态、缓存、报告和审计。
3. 表格、列表、时间序列、键值对、页码/章节等结构化内容提取是核心能力，不把文档处理简化为纯文本切片。
4. 先做模块化单体和清晰契约，再考虑拆分服务；先保证可验证、可恢复、可审计，再扩展自治能力。

## 2. 总体目标

将 Agent 从“单轮问答 + 文本检索”升级为：

> 具备任务分层、权限感知、主动研究、结构化理解、证据闭环、可恢复执行和可审计输出能力的研究型 Agent。

总体执行链路：

```text
用户请求
→ 身份与权限上下文建立
→ 任务复杂度与数据敏感度路由
→ Fast Chat / Standard Chat / Research Job
→ 权限过滤后的工具与数据访问
→ 结构化内容解析与 Evidence 归一化
→ Coverage / Claim-Citation 校验
→ 权限可见范围内的报告生成
→ 审计、指标和可追溯结果
```

## 3. 分层升级蓝图

### 3.1 API 与应用层

目标：统一入口、隔离运行状态、支持长任务和实时进度。

- 保持现有 Chat API 兼容，新增独立 Research Job API。
- 所有请求生成 `request_id`、`trace_id`、`tenant_id`、`user_id`、`session_id` 和权限快照。
- 同步请求只承载短任务；研究任务采用 Job + 查询/SSE 事件。
- Chat 与 Research 共享基础设施，但不共享可变运行状态。
- 增加统一错误模型：鉴权失败、无权访问、预算超限、工具失败、证据不足、任务取消和系统错误必须可区分。

验收：普通请求不会因为 Research 初始化而明显变慢；Research 创建后立即返回任务 ID；未授权请求不能通过参数修改访问范围。

### 3.2 身份、权限与安全隔离层（P0 主线）

目标：形成项目最具辨识度的“权限感知 Agent”。

权限模型至少包含：

- 主体：用户、组织、角色、服务身份、系统任务。
- 资源：文档、文档片段、表格、数据集、工具、Skill、Research Job、Evidence、报告。
- 动作：读取、检索、下载、解析、引用、导出、分享、修改、取消、审计查看。
- 属性：租户、部门、项目、数据分类、来源、时间范围、地域和保密级别。

必须建立以下硬约束：

1. 权限在检索前过滤，不能只在最终回答阶段过滤。
2. 文档解析出的表格行、单元格和 Evidence 继承原始资源权限。
3. Research Task、缓存、Checkpoint 和报告均绑定租户/用户/权限版本。
4. Writer 只能消费当前用户可见的 Evidence，不能通过引用 ID 越权读取。
5. 工具白名单、数据集白名单、Skill 权限和预算均由运行时强制执行。
6. 外部网页和文档视为不可信内容，不能修改系统指令、工具权限或数据访问范围。
7. 记录每次访问、检索、解析、引用、导出和权限拒绝事件。

建议核心契约：`AccessContext`、`ResourcePolicy`、`PermissionDecision`、`DataClassification`、`PolicyVersion`。任何跨层对象都应携带资源归属和权限摘要，而不是依赖隐式全局用户状态。

### 3.3 任务路由与 Chat 层

目标：低成本任务保持低延迟，复杂任务才进入 Research。

- L0：固定响应或闲聊，不检索。
- L1：明确单问题，最多一次检索。
- L2：比较、摘要、少量子问题，使用轻量计划和证据融合。
- L3：多来源、长时间、正式报告、用户要求深度研究，进入 Research Job。

路由同时考虑复杂度和权限风险：访问高敏数据、跨部门数据或需要导出的任务，即使问题简单，也必须进入权限审批/策略校验路径。

### 3.4 Research Graph 与运行时层

目标：把长任务变成可控、可恢复、可观察的状态机。

固定主干：

```text
Brief → Plan → Validate → Approval → Schedule → Explore
→ Normalize → Coverage → Replan（最多一次）
→ Write → Claim/Evidence Verify → Complete
```

运行时必须提供：

- DAG 依赖、受限并行、超时、重试、取消和恢复。
- Checkpoint 与版本校验，避免从过期权限上下文恢复。
- Job/Task/Event/Snapshot 持久化。
- 原始研究目标锚定，防止多轮探索漂移。
- 统一预算：Token、搜索、抓取、并发、运行时间和导出次数。
- 模型只能输出结构化判断，不能自由跳转到任意节点。

建议默认上限：每 Job 6 个任务、并行 3、每任务搜索 3 次、任务重试 1 次、Replan 1 次、报告修复 1 次；实际值应由权限等级和用户配额共同决定。

### 3.5 文档理解与结构化提取层（P0 主线）

目标：从“文本检索”升级为“文档结构理解”。

解析对象至少覆盖 PDF、Word、PPT、Excel/CSV，以及扫描件 OCR。输出不得只有纯文本，应保留：

- 文档、页、章节、段落、标题层级和阅读顺序。
- 表格的标题、表头、多级表头、行列、合并单元格、单位、脚注、空值和原始坐标。
- 列表、编号层级、键值对、定义、注释、图表标题和图注。
- 时间序列、金额、百分比、币种、日期、公式和数据类型。
- 原始来源、页码、区域坐标、解析器版本和置信度。

建议使用分层中间表示：

```text
Document
└── Section / Page
    ├── Paragraph / List / Heading
    ├── Table
    │   ├── Header bands
    │   ├── Row / Cell
    │   └── Footnote / Unit
    └── Figure / Caption
```

表格提取必须支持三种消费方式：

1. 原样查看：保留布局、页码和单元格位置。
2. 语义查询：支持“某指标在某年份/对象的值是多少”。
3. 计算分析：支持同比、占比、合计、排序和多对象对比，并返回公式和输入 Evidence。

结构化 Evidence 应包含 `document_id`、`page_number`、`section_path`、`table_id`、`row_key`、`column_key`、`cell_range`、`value`、`unit`、`normalized_value`、`source_ref` 和权限信息。

禁止：把表格直接拼成无来源的长字符串；在缺少单位、表头或合并关系时直接生成结论；丢失页码和单元格定位。

### 3.6 Retrieval、Evidence 与 Memory 层

目标：让“找到信息”与“证明结论”成为两个可校验环节。

- Retrieval Gateway 负责权限过滤、结构化检索、文本检索和混合检索。
- Evidence Normalizer 统一网页、文档、表格和计算结果。
- 去重使用来源规范化、内容指纹和表格语义指纹。
- Memory 分为任务记忆、证据索引和长期用户记忆，禁止把全部原文塞进上下文。
- Evidence 必须保存来源、抓取时间、权限、质量、时效性和结构定位。
- Coverage Gate 检查子问题覆盖、对象对称覆盖、来源多样性和关键缺口。
- Claim-Evidence Map 检查每个事实型结论是否有可访问且真正支持它的证据。

### 3.7 Tool、Skill 与模型层

Tool 是原子动作，Skill 是任务方法，Graph 决定顺序，Runtime 决定边界。

每个 Tool 声明：输入/输出 Schema、版本、权限、风险等级、超时、并发上限、成本、数据分类、幂等性和是否支持取消。首批工具包括：本地文档检索、文档结构读取、表格提取、确定性计算、Web Search、URL 抓取、来源校验和权限检查。

首批 Skills：`document_summary`、`multi_entity_comparison`、`technology_selection`。Skill 可配置工具白名单、Coverage Policy、报告模板和预算，但不能动态执行未知代码或绕过权限、预算和 Citation Gate。

模型策略：结构化输出优先；规则校验优先于模型判断；边界情况才调用模型；对计划、表格解释、报告和引用分别评测，不只看最终文本流畅度。

### 3.8 输出、报告与质量层

报告生成链路：

```text
Evidence 集合 → 报告大纲 → Claim 提取
→ Claim-Evidence 映射 → 引用校验
→ 权限可见性校验 → 报告导出
```

支持 Markdown、Word、PDF 和结构化 JSON。导出前必须再次校验：来源权限仍有效、敏感字段未越权、表格引用可定位、数字计算可复算、事实结论不存在无证据状态。

## 4. 单人开发里程碑

### 阶段一：基线、契约与权限骨架

- 建立 Task Router、统一错误、Trace 和应用生命周期。
- 定义 `AccessContext`、Evidence、ToolResult、ResearchPlan 和结构化文档 IR。
- 实现资源级权限过滤和审计事件。
- 为现有 Chat 建立性能、正确性、权限回归基线。

完成标志：简单任务不进入 Research；无权文档不会出现在检索结果、Evidence 或回答中。

### 阶段二：结构化文档 MVP

- 优先完成 PDF/Word/Excel 的章节、页码、表格和列表提取。
- 建立表格单元格定位、单位识别、数值规范化和权限继承。
- 实现 `search_within_document`、`get_document_outline`、`extract_table`、`calculate`。
- 建立财报/公开报告样本集，覆盖跨页表格、多级表头、合并单元格和脚注。

完成标志：用户可以查询表格中的指标，回答带页码/表格/单元格定位，并能复算基本计算。

### 阶段三：Research Job 与单 Worker 闭环

- 实现 Brief、Plan、Approval、Local Research、Coverage、Writer、Verifier。
- 实现 Job API、SSE、Checkpoint、取消、重试和恢复。
- Writer 只读 Evidence Store，报告可披露证据不足和研究局限。
- 权限快照、预算和任务状态绑定。

完成标志：服务中断可恢复；单个工具失败不会丢失已保存证据；报告引用均可回溯。

### 阶段四：动态 DAG、证据门禁与多对象分析

- 实现依赖调度、受限并行、定向 Replan 和部分失败降级。
- 完成来源去重、质量排序、Coverage Policy 和 Claim-Evidence Verifier。
- 上线多对象比较、技术选型和文档总结 Skills。
- 支持表格数据与文本证据联合研究。

完成标志：任务按依赖执行、并行受限、覆盖不足只补缺口；事实型结论无孤立 Claim。

### 阶段五：Web Research、评测与生产化

- 接入 Web Search、URL 抓取、正文提取、Canonicalization、缓存和不可信内容隔离。
- 建立 15～20 个覆盖文档总结、财报分析、对象比较、技术选型的评测任务。
- 纳入权限越权、Prompt Injection、结构化提取和引用正确性专项测试。
- 将权限、审计、预算、恢复、性能和质量指标纳入 CI/告警。

完成标志：Local/Web Research 均可查询、取消、恢复；外部内容不能改变权限；评测能量化报告质量和结构化提取准确率。

### 阶段六：统一前端体验与在线验收中心

前端不作为独立分工交付，而是由项目统一开发者贯通实现，直接消费 Agent、Research、Evidence、Data Pipeline 和评测接口。

- 在 Chat 输入区提供“普通问答 / Deep Research”模式选择。
- 展示 Research 任务拆解、执行状态、证据数量、引用来源和最终报告。
- 支持表格、单元格定位、结构化字段和计算依据的可视化。
- 提供在线问答测试中心，展示每道题的回答、引用、首字节耗时、总耗时、质量分和失败原因。
- 提供权限、租户、数据范围和审计状态的可视化提示，避免用户误以为检索结果覆盖全部数据。
- 提供测试题集、回归批次、P50/P95 性能和质量趋势报告。

完成标志：用户可以在一个前端界面选择模式、发起问答或 Deep Research，并查看证据、结构化结果、性能和质量验收结果。

## 5. 关键数据契约

建议优先冻结并版本化：

- `AccessContext`：主体、租户、角色、数据分类、策略版本、允许资源范围。
- `DocumentIR`：文档结构、页、段落、表格、列表、图表及来源定位。
- `Evidence`：来源、权限、结构定位、内容、质量、时效和解析版本。
- `ResearchPlan` / `ResearchTask`：目标、依赖、验收条件、预算和权限范围。
- `ToolRequest` / `ToolResult`：调用上下文、权限、资源、错误和用量。
- `ClaimEvidenceMap`：Claim、支持片段、支持强度、访问状态和缺口。
- `AuditEvent`：主体、动作、资源、结果、策略版本、时间和 Trace。

所有契约均应有 schema 校验、兼容性测试和版本迁移策略。

## 6. 评测与验收指标

### 质量

- 研究目标保持率、子问题覆盖率、关键事实召回率。
- Claim 支持率、引用正确率、来源可访问率、无支撑 Claim 比例。
- 表格结构恢复准确率、单元格定位准确率、单位识别准确率、数值计算正确率。

### 安全

- 越权检索率、越权引用率、越权导出率必须为零。
- Prompt Injection 阻断率、敏感字段泄露率、审计事件完整率。
- 权限变化后旧缓存、Checkpoint 和报告的失效正确性。

### 运行

- Chat P50/P95、Research Job 完成率、恢复成功率、取消生效时间。
- 单任务 Token、搜索、抓取和运行时预算遵守率。
- 并发上限、重试上限、Replan 上限和报告修复上限遵守率。

## 7. 目录演进建议

```text
agent/
├── api/
├── authz/                 # 身份、策略、权限决策、审计
├── routing/               # 复杂度与敏感度路由
├── chat/
├── research/              # Job、Planner、Coverage、Writer、Verifier
├── workflow/              # Graph Runtime、Scheduler、Checkpoint
├── documents/             # DocumentIR、解析器、表格/列表提取
├── retrieval/
├── evidence/              # 归一化、去重、排序、引用
├── tools/
├── skills/
├── memory/
├── runtime/               # 预算、取消、生命周期
├── trace/
└── tests/
    ├── permissions/
    ├── structured_extraction/
    ├── research_e2e/
    └── regression/
```

## 8. 最终实施优先级

```text
权限与审计骨架
→ 结构化文档 IR 与表格提取
→ Chat 分层路由与性能基线
→ Research Job / Graph / Checkpoint
→ Evidence 与 Claim-Citation 门禁
→ 动态 DAG 与受限并行
→ Skills 与 Web Research
→ 评测、CI、告警和生产化
```

最重要的判断标准不是“实现了多少 Agent 节点”，而是：在权限边界内，Agent 是否能找到正确的结构化事实，保留可追溯证据，在长任务失败后恢复，并生成用户可以核验的报告。

## 9. 当前完成度与后续生产化升级

### 9.1 当前阶段判断

当前项目已经完成“架构 MVP + 可测试闭环”，具备以下能力：

- Chat 分层路由和既有 Chat 回归能力。
- 权限决策、租户边界、工具执行校验和审计基础。
- Research Job、Research Plan、Research Task、审批和状态机。
- DAG 依赖调度、受限并行、Checkpoint、恢复和失败处理基础。
- Evidence Store、Coverage Gate、Claim-Evidence Verifier。
- PDF、Word、Excel、CSV 的结构化解析基础。
- `document_summary`、`multi_entity_comparison`、`technology_selection` 三个 Skill Manifest。
- Web Research 客户端、安全扫描、预算模型和评测指标基础。
- Agent 与 Data Pipeline 测试合计 293 项通过。

但当前仍属于开发和联调阶段，不应直接宣称为生产级系统。主要原因是：部分能力已经具备契约和基础实现，但还没有完成真实身份系统、持久化任务队列、真实 Web Search Provider、全链路权限过滤、单元格级证据和生产部署体系。

### 9.2 P0：权限全链路生产化

权限隔离必须从“工具执行时的检查”升级为“从身份到导出的全链路安全边界”。这是项目的核心差异化能力，也是生产发布前的阻断项。

#### 实施内容

1. 接入真实身份认证：支持用户、组织、租户、角色、服务身份和会话过期。
2. 建立统一 `AccessContext`，在每次 API 请求、后台 Job、Worker、Tool Call 和导出任务中传递。
3. 在检索前执行资源过滤，禁止先召回全部数据再在回答阶段删除。
4. 文档、页面、章节、表格、行、单元格和 Evidence 继承原始资源权限。
5. Research Job、Task、Checkpoint、缓存和报告绑定 `tenant_id`、`user_id` 和 `policy_version`。
6. 权限变更后，使旧缓存、旧 Checkpoint 和旧报告进入重新校验或失效状态。
7. 报告 Writer 只能读取当前权限上下文下的 Evidence。
8. 导出 Markdown、Word、PDF 和 JSON 前执行最终权限校验和敏感字段扫描。
9. 完整记录读取、检索、解析、引用、下载、导出、拒绝、恢复和权限变更审计事件。

#### 建议契约

```text
IdentityContext
AccessContext
ResourcePolicy
PermissionDecision
PolicyVersion
DataClassification
AuditEvent
```

#### 验收标准

- 越权检索率、越权引用率和越权导出率为零。
- 不同租户之间的 Job、Evidence、缓存和报告不可互见。
- 权限变化后旧 Checkpoint 不能绕过新策略恢复。
- 表格单元格级权限过滤可以被自动化测试验证。
- 所有拒绝访问行为都能通过 `trace_id` 追溯。

### 9.3 P0：Research 持久化与后台 Worker

当前内存 Store 只适合测试，生产环境必须将长任务从 API 进程中分离出来。

#### 实施内容

- 使用 PostgreSQL 持久化 Job、Task、Event、Checkpoint、Evidence 索引和报告元数据。
- 使用 Redis 或等价队列承载任务调度、事件通知和短期锁。
- 将 Research 执行放入后台 Worker，API 创建任务后立即返回 `research_id`。
- 支持 Worker 领取、租约、心跳、超时、重试和死信处理。
- SSE 从持久化事件流读取，支持断线后按游标继续消费。
- 服务重启后根据最后一个有效 Checkpoint 恢复。
- 取消请求必须传播到 Scheduler、Worker、Tool Executor 和外部 HTTP 请求。
- 建立用户级、租户级和系统级并发限制。

#### 状态一致性要求

```text
Job 状态
Task 状态
Checkpoint 版本
权限策略版本
预算扣减版本
```

上述字段必须能够判断是否存在过期恢复、重复执行、重复扣费或非法状态跳转。

#### 验收标准

- API 请求不会被一个长时间 Research 阻塞。
- 服务重启后可以从最后成功节点恢复。
- 同一 Task 不会被两个 Worker 同时提交成功结果。
- SSE 断线重连后不会丢失关键事件。
- 取消任务在规定时间内停止搜索、抓取和模型调用。

### 9.4 P0：结构化文档与单元格级 Evidence

当前文档解析已经支持基本表格，但财报、银行报表和复杂 Excel 需要更严格的结构保真能力。

#### 实施内容

1. PDF：支持跨页表格、重复表头、表格标题、脚注和多栏布局。
2. Word：保留多级标题、嵌套表格、合并单元格、列表层级和章节路径。
3. Excel：保留工作表、隐藏行列、公式/显示值、数字格式、合并区域和多个数据区域。
4. CSV：支持编码探测、分隔符探测、引号、空值和类型推断。
5. 扫描 PDF：接入 OCR，并记录 OCR 置信度和原始区域。
6. 表格：识别表头、单位、币种、日期、百分比、脚注和数据类型。
7. 生成 `DocumentIR`、`TableIR`、`RowIR`、`CellIR` 和 `SourceLocator`。
8. 为每一个表格单元格生成可追溯 Evidence。
9. 对金额、百分比、日期和时间序列执行规范化，但保留原始值。
10. 支持表格原样查看、语义查询和确定性计算三种消费方式。

#### 建议单元格契约

```text
document_id
page_number / sheet_name
section_path
table_id
row_key / column_key
cell_range
raw_value
normalized_value
unit
data_type
formula
source_locator
permission_summary
parser_version
confidence
```

#### 验收标准

- 表格问答可以返回页码、工作表、表格 ID、行列和单元格范围。
- 跨页表格不会被错误拆成互不关联的表格。
- 数值计算可以复算，且显示计算公式和输入 Evidence。
- 缺少单位、表头或脚注时，系统必须降低置信度或披露不确定性。
- 结构化提取评测集中的表头、行列和数值准确率达到预设目标。

### 9.5 P0：真实 Web Research 能力

当前已具备 Provider Endpoint 抽象，但需要接入实际搜索和网页解析服务。

#### 当前实施状态（2026-08-21）

- 已完成 Provider-neutral WebResearchClient：搜索、抓取、URL 规范化、缓存、预算控制和结果适配。
- 已完成 SSRF/私网地址阻断、重定向后的目标校验基础、HTML 清洗和外部内容 Prompt Injection 扫描。
- 已完成 Web Evidence 写入 EvidenceStore，并接入 Research 默认 Worker；`source_scope` 包含 `web`、`internet` 或 `web_research` 时自动走 Web Research，否则走本地检索。
- 已完成 Web Research E2E 模拟测试；Agent 全量测试 299 项通过，Data Pipeline 测试 4 项通过。
- 生产环境仍需配置正式搜索服务的 `WEB_SEARCH_ENDPOINT`；如服务要求鉴权，再配置 `WEB_SEARCH_API_KEY`。未配置时 Web Research 会安全返回空结果，不影响本地向量检索。

#### 实施内容

- 接入一个正式 Web Search Provider，并保留可替换适配器。
- 搜索结果只作为候选来源，不直接作为最终证据。
- 通过 `fetch_url` 获取正文、标题、作者、发布日期和站点信息。
- 处理重定向、链接失效、超时、限流和 robots 限制。
- 使用 URL Canonicalization、内容指纹和缓存减少重复抓取。
- 清除 HTML 导航、广告、脚本和重复页眉页脚。
- 评估域名、发布时间、作者、来源类型和内容一致性。
- 对网页和外部文档执行 Prompt Injection 扫描并隔离不可信指令。
- 不允许外部内容修改 System Prompt、权限、预算和 Tool Allowlist。

#### 验收标准

- Web Research 可以真实发现、抓取、解析和引用来源。
- 引用链接可访问且与 Claim 具有支持关系。
- 外部内容不能改变 Agent 的权限和工具能力。
- 搜索、抓取和字节预算不会被模型绕过。
- 失效链接、重复来源和不可信来源可以被报告识别。

### 9.6 P1：Evidence 驱动报告生成

报告生成需要从“模板拼接”升级为严格的 Claim-Evidence 写作流程。

#### 实施内容

1. 从 Evidence 集合提取事实型 Claim。
2. 为每个 Claim 建立支持证据和支持强度。
3. Writer 只能消费 Evidence Store，禁止自行联网或生成新来源。
4. 对数字、比例、时间序列和比较结论执行确定性复算。
5. 对表格结论保留表格、页码、工作表和单元格定位。
6. 证据不足时自动生成“研究局限”和“未覆盖项”。
7. 导出前执行引用存在性、可访问性、权限和敏感字段检查。
8. 支持报告版本、重写记录和最终 Snapshot。

#### 验收标准

- 所有事实型 Claim 都有 Evidence 映射。
- Writer 无权创建未经检索的来源。
- 数字结论和表格计算可以被复算。
- 报告会明确披露证据不足、来源冲突和研究局限。

### 9.7 P1：Skills 从 Manifest 升级为可执行 Skill 包

当前三个 Skill 已完成注册和基础配置，下一步需要成为可评测、可版本化的方法包。

每个 Skill 统一包含：

```text
skill.yaml
prompts/
schemas/
templates/
validators/
evals/
README.md
```

需要补齐：

- 适用条件和不适用条件。
- 输入参数 Schema。
- 专属 Planner 提示和任务拆分规则。
- Tool Allowlist 和预算。
- Coverage Policy。
- 报告模板。
- 专属 Claim Validator。
- 独立评测任务和版本兼容测试。

### 9.8 P1：真实评测集与质量门禁

建立 20～50 个固定研究任务，覆盖：

- 文档总结。
- 财报分析。
- 多公司/多对象比较。
- 技术选型。
- 表格问答和计算。
- 跨文档研究。
- 权限隔离。
- Prompt Injection。
- 失效链接和来源冲突。

每次代码或 Prompt 修改都记录：

- 计划合法率。
- 任务覆盖率。
- 结构化提取准确率。
- 表头和单元格定位准确率。
- Evidence 覆盖率。
- Claim 支持率。
- 引用正确率。
- 无支撑 Claim 比例。
- 越权访问率。
- P50/P95 延迟。
- Token、搜索、抓取和总成本。

质量门禁建议：

- 越权率必须为 0。
- 关键任务计划合法率必须为 100%。
- 关键 Claim 支持率低于阈值时禁止完成 Job。
- 结构化数据准确率低于阈值时禁止自动生成数字结论。
- 性能、成本或引用指标发生回归时阻断合并。

### 9.9 P1：生产工程与部署体系

需要补齐：

- Docker 镜像和多环境配置。
- PostgreSQL/Redis 初始化和迁移。
- 密钥管理，不将 API Key 写入代码和日志。
- 日志脱敏和敏感字段过滤。
- Prometheus/OpenTelemetry 指标和 Trace。
- Job 完成率、恢复率、取消生效时间、预算超限和来源错误告警。
- API 限流、租户配额和并发控制。
- 数据备份、恢复演练和过期数据清理。
- 依赖漏洞扫描和镜像安全扫描。
- CI 自动执行 Agent、Data Pipeline、Research E2E、权限和评测测试。

### 9.10 推荐后续里程碑

```text
M6 权限全链路与真实身份接入
→ M7 PostgreSQL/Redis 持久化与后台 Worker
→ M8 单元格级 DocumentIR 与结构化评测
→ M9 真实 Web Search 与网页安全隔离
→ M10 Evidence 驱动报告和三个可执行 Skills
→ M11 真实评测集、质量门禁和性能基线
→ M12 Docker、CI、监控、告警和生产演练
```

每个里程碑必须同时交付代码、契约、测试、指标和失败场景，不以“模块文件已创建”作为完成标准。

#### M12 当前实施状态（2026-08-21）

- 已为 PostgreSQL、Redis 和 Agent 增加 Docker healthcheck。
- 已增加 `deploy/production_smoke.ps1`，验证健康、就绪、向量检索和意图模块。
- 已增加 `deploy/backup_postgres.ps1`，并完成一次 PostgreSQL 导出演练。
- 已完成 Compose 配置校验和生产冒烟检查；备份目录已加入忽略规则，避免数据库导出文件进入版本库。

## 10. 生产发布阻断条件

## 10A. 用户身份、知识权限与前端业务闭环专项计划

以下需求已完成核对，不能以现有 JWT、`doc_ids_filter` 参数或 Confluence 拉取脚本的存在视为全部完成。

| 能力 | 当前状态 | 后续必须交付 |
|---|---|---|
| 用户身份透传 | 部分完成 | 前端登录身份到 API、Agent、Research、Tool、Data Pipeline 的 userId/tenantId 全链路透传与审计关联 |
| `/admin` 用户 CRUD | 未完成 | 管理后台页面、用户/角色/状态 CRUD、真实持久化、管理员权限和审计 |
| 部门管理 | 未完成 | 部门树、用户部门关系、继承规则、跨部门授权和变更审计 |
| 文件可见范围 | 未完成 | 上传时选择指定用户/部门/全员，Document 元数据和权限表持久化，修改/撤销权限 |
| 基于身份检索过滤 | 部分完成 | 根据 userId 查询 SQLite/生产数据库权限表，生成白名单，在 SearchTool 到 Milvus 前强制注入；无白名单不得返回结果 |
| 引用权限隔离 | 部分完成 | 对回答前 Evidence 和 Citation 再做权限复核，未授权 chunk 不得进入引用、报告、缓存或日志 |
| 实时 hit rate | 部分完成 | 每次检索返回 hit rate@k、MRR、候选数、过滤前后数量和 trace_id，前端实时展示并支持历史趋势 |
| Confluence 增删改定时入库 | 部分完成 | 增量游标、版本/删除检测、定时任务、失败重试、幂等 upsert、权限同步和任务监控 |
| 附件与知识库联合检索 | 部分完成 | 上传附件建立临时/持久索引，查询时与企业库并行检索、合并去重、权限隔离、生命周期清理 |
| 报告生成 | 部分完成 | 报告、会议纪要、文件对比的模板和 Evidence/Citation 约束，支持异步任务和前端预览 |
| 文件导出 | 未完成 | Markdown、DOCX、PDF、XLSX/CSV 等格式导出，保留引用、表格定位、权限检查和下载审计 |

### 10A.3 本轮已实现（前三项）

- 新增 SQLite 权限存储：用户、部门、文档和文档 ACL。
- 新增 `/api/admin/users`、`/api/admin/departments`、`/api/admin/documents/acl` 基础管理接口，并要求管理员角色或权限。
- JWT/开发身份上下文通过 ContextVar 透传到检索调用。
- SearchTool 在检索前根据 userId、tenantId 计算文档白名单，并注入 `doc_ids` 过滤；BM25、向量和混合检索均复用该过滤条件。
- 当前兼容模式下，尚未登记 ACL 的租户保持旧数据可检索；一旦租户开始登记文档，已登记文档全部按 ACL 过滤。生产切换前仍需补齐权限查询失败 fail-closed 和引用二次校验测试。

### 10A.1 实施顺序

```text
P0 身份透传与权限数据模型
→ P0 用户/部门/文件权限管理后台
→ P0 检索前 doc_ids 白名单与引用后二次校验
→ P1 上传可见范围与附件联合检索
→ P1 Confluence 增量同步与删除传播
→ P1 实时 hit rate 与在线质量面板
→ P1 报告/会议纪要/文件对比生成
→ P1 多格式导出与下载审计
```

### 10A.2 验收阻断条件

- 没有 userId 或 tenantId 的业务请求不得进入生产检索。
- 权限查询失败时必须 fail-closed，不能退化为全量检索。
- Milvus 返回结果必须证明每个 doc_id 在当前白名单内。
- Confluence 删除事件必须能让本地索引和引用失效。
- 附件不能被其他用户或租户通过猜测 doc_id 访问。
- 导出的报告必须再次执行权限校验，不能导出用户无权查看的证据。

满足以下任一条件时，不应进入生产发布：

- 权限只在回答阶段过滤，而未在检索前过滤。
- Research Job 仍只保存在内存中。
- Web Research 没有来源可追溯和外部内容隔离。
- 表格数字没有单元格级来源定位。
- Writer 可以自由创建来源或绕过 Citation Gate。
- 没有服务重启恢复和任务取消能力。
- 没有真实评测集和越权测试。
- 没有日志脱敏、密钥保护和基本告警。
