# Bank Agent 完整架构、能力设计、测试结果与迭代流程

> 文档版本：2026-08-31
> 适用目录：`D:\bank_agent`  
> 当前结论：核心业务、生产部署、权限隔离、附件入库、在线问答、异步 Deep Research、报告导出、结构化提取、Confluence/飞书连接器与自动化验收已形成闭环。

## 1. 项目定位与核心特色

本项目是一套面向企业知识场景的全栈研究问答系统。它不只提供大模型对话，还将用户身份、文档权限、结构化文档解析、混合检索、证据引用、深度研究、报告导出、数据同步和生产测试统一在同一架构内。

核心特色如下：

1. **权限隔离贯穿检索链路**：用户身份由 Web 服务签发并透传至 Agent；Agent 根据租户、用户、部门和文档 ACL 生成可访问文档白名单；BM25、向量和混合检索均在返回证据前执行权限过滤，未授权分块不能进入答案和引用。
2. **Chat 与 Deep Research 是用户主动选择的两种模式**：普通问答强调即时响应；Deep Research 采用异步任务、状态事件、证据沉淀、取消和报告导出，不再阻塞成一次超长 HTTP 请求。
3. **附件与企业知识库联合检索**：用户可在聊天页上传附件并选择仅自己、本部门或全员可见。附件解析、切片、嵌入、Milvus 入库、BM25 重建和 ACL 写入一次完成，之后与原知识库统一检索。
4. **结构化内容优先保真**：PDF、Word、PowerPoint、Excel、CSV、HTML、Markdown、TXT、JSON 均进入统一 Document IR；表格保留行列、公式、工作表、页码、坐标和单元格来源，可计算结构质量评分。
5. **证据化回答与质量观测**：回答包含文档、分块、来源链接、分数和片段；系统记录检索模式、候选、耗时、LLM 阶段指标、引用数量和在线负载指标。
6. **可生产运行**：Web、Agent、PostgreSQL、Redis 使用生产 Compose；Milvus、etcd、MinIO 提供向量基础设施；健康检查、就绪检查、离线模型缓存、自动重启和一键验收均已具备。

### 1.1 Agent 八工具体系

普通问答并不是固定只调用一次 RAG 检索。系统通过统一 ToolRegistry 向模型提供八个生产工具，再由“意图策略裁剪 + LLM Function Calling + 服务端权限校验”共同决定本轮实际调用。工具不会全部无条件塞入每次请求；不同问题只开放必要集合，从而减少选错工具、无效循环和 Token 消耗。

| 工具 | 解决的问题与典型触发场景 | 主要输入 | 结构化输出 | 安全与质量边界 |
| --- | --- | --- | --- | --- |
| `search_documents` | 用户询问制度、报告、定义、原因或跨文档事实时，从企业知识库召回证据 | query、top_k、BM25/vector/hybrid 模式；ACL 过滤由服务端注入 | 文档、分块、标题、正文、来源、分数和检索轨迹 | BM25 与 Milvus 都先按授权 doc_ids 过滤；RRF、重排、Parent-Child 聚合后生成 Evidence |
| `get_document` | 已定位文档后，需要读取指定章节、页码或更完整上下文 | doc_id、section、page_start/page_end、max_chars | 授权原文、命中块数、页码范围和截断状态 | 每次读取重新检查租户、用户、部门和文档 ACL；限制最大正文长度 |
| `search_tables` | 查询 LCR、NSFR、资本充足率、年份或金额等表格指标 | query、metrics、years、top_k | 表头、数据行、单位、页码、单元格范围、doc_id 和分数 | 只扫描已授权文档中的 Table IR；重复表头并保留原始定位信息 |
| `calculate` | 对已检索数值计算差额、比例、增速或单位换算 | expression、数值 variables、precision、unit | 公式、变量、结果、精度和单位 | AST 运算白名单，不使用 `eval`，禁止属性访问、导入和任意代码执行 |
| `compare_evidence` | 对比两家机构、两份报告或多个时期，避免只找到一侧就强行下结论 | entities、dimensions、已检索 evidence | 对称矩阵、缺失项、冲突项和来源编号 | 只整理已有证据；缺失值返回 null，冲突值并列展示，不补造事实 |
| `recall_memory` | 根据当前用户岗位、偏好和常用指标做个性化回答 | query、top_k、categories | 当前用户画像、相关长期事实和记忆等级 | tenant_id + user_id 命名空间隔离；记忆只用于个性化，不能替代金融证据 |
| `web_research` | Deep Research 需要补充公开资料，或本地知识库没有足够证据 | query、allowed_domains、max_results | 标题、URL、摘要、来源质量和状态 | 域名白名单、数量限制和质量标签；未配置搜索服务时明确返回 `not_configured` |
| `generate_report` | 证据已经确认，需要形成可审阅的研究报告草稿 | title、sections、带 evidence_id 的证据、format | Markdown 草稿、使用的证据编号、缺失章节和审批状态 | 只生成 draft；正式 DOCX/PDF 导出仍受 Deep Research 最终审批门禁控制 |

一次典型工具调用链如下：

```text
用户问题
  -> 意图识别与查询计划
  -> IntentPolicy 裁剪候选工具和调用预算
  -> LLM 选择 search_documents / search_tables / get_document / recall_memory
  -> ToolExecutor 校验 JSON Schema、执行权限、超时和审计
  -> 证据型结果统一转换为 Evidence
  -> Evidence Gate 检查来源、覆盖、冲突和 ACL
  -> 可选 calculate / compare_evidence / generate_report 后处理（最多一次）
  -> 最终答案、引用、Hit Rate 与脱敏工具执行轨迹
```

例如“从 ECB 年报查找重要机构 LCR、NSFR，并计算 LCR 高于 100% 要求多少”会优先开放 `search_tables`、`search_documents`、`get_document` 和 `calculate`。模型先从表格证据取得 157% 与 126%，再计算 `(157-100)/100×100=57%`；最终回答引用原始 PDF 页码和分块，并在 `performance_metrics` 中返回工具名和成功状态。详细实现、权限边界和在线测试结果见第 22 节。

### 1.2 知识库文档浏览页面

左侧导航的 `Knowledge base` 进入统一知识库目录页 `/knowledge-base`。该页面用于回答“知识库里到底有哪些文档”，而不是让用户只能通过问答结果被动发现资料。

页面能力包括：

1. 按标题、文件名或文档 ID 搜索，并按本地、上传附件、Confluence、飞书来源筛选。
2. 普通用户只收到当前 tenant、user、department 和文档 ACL 共同允许的文档；页面不会先拿全量数据再在浏览器隐藏。
3. 用户上传文件默认写入本人 ACL，列表中显示“我上传的”，并可单独筛选；管理员调整 ACL 后，最终访问仍以当前权限表为准。
4. 管理员看到当前租户全部已注册文档，并额外看到可见范围、上传人和 `all/user/department` ACL 条目。
5. 每篇文档展示来源类型、知识分块数、结构块数和当前用户获得访问权的原因，例如全员可见、指定给我、部门共享或本人上传。
6. “查看内容”通过 Agent 的 `GET /api/documents/{doc_id}` 获取解析正文；“源文件”通过 `GET /api/documents/{doc_id}/source` 打开原始 PDF/Word/Excel。两条路径都会重新执行 ACL，而不是信任列表页状态。
7. 未授权文档统一返回 404，既拒绝正文和源文件，也避免通过 403 暴露某个 doc_id 确实存在。

```text
知识库页面请求
  -> Web BFF 从当前会话签发短期 JWT
  -> Agent 读取 tenant_id / user_id / roles
  -> 管理员：查询当前租户全部 documents
     普通用户：计算 all + user + department ACL 的 doc_ids
  -> 加载允许范围内的 Document Store 元数据
  -> 搜索、来源和“我上传的”过滤
  -> 分页返回文档摘要
  -> 用户打开正文或源文件时再次执行同一权限判断
```

2026-08-31 验收结果：后端 ACL/正文专项测试 5/5 通过，前端 `vue-tsc` 和生产构建通过；真实 API 中管理员可见 7 篇、普通用户可见 3 篇，普通用户访问管理员专属文档正文返回 404；浏览器实测导航、3 篇授权文档、来源标签、分块统计、正文弹窗和源文件入口均正常。

## 2. 完整架构示意图

```text
┌──────────────────────────────────────────────────────────────────────┐
│                         用户与前端展示层                              │
│                                                                      │
│  浏览器                                                             │
│    ├─ 普通问答 / Deep Research 模式选择                              │
│    ├─ 文件上传与可见范围选择                                         │
│    ├─ 划词提问、引用溯源、Hit Rate 展示                              │
│    └─ 管理后台：用户、部门、文档权限                                 │
│                         │                                            │
│                         ▼                                            │
│  Vue 3 + TypeScript Web ── Nitro BFF                                │
│    ├─ 会话与消息持久化                                               │
│    ├─ Cookie / CSRF                                                  │
│    └─ 把 userId、tenantId、角色和权限签入 JWT                        │
└─────────────────────────┬────────────────────────────────────────────┘
                          │ HTTP / SSE / JWT
                          ▼
┌──────────────────────────────────────────────────────────────────────┐
│                         Agent 应用与编排层                            │
│                                                                      │
│  FastAPI API                                                        │
│    ├─ 身份认证与请求上下文                                           │
│    ├─ Chat API / 流式进度                                            │
│    ├─ Deep Research Job API                                          │
│    └─ 文件上传、权限管理、报告导出 API                               │
│                          │                                           │
│              ┌───────────┴───────────┐                               │
│              ▼                       ▼                               │
│       普通在线问答               Deep Research                       │
│       ├─ 意图识别                ├─ 研究计划                         │
│       ├─ 澄清与查询规划          ├─ DAG 子任务调度                   │
│       ├─ Agent 循环              ├─ 本地/在线证据采集                │
│       ├─ 工具选择与执行          ├─ Evidence Store                   │
│       ├─ 证据门                  ├─ 报告合成与验证                   │
│       └─ 答案与引用              └─ MD/JSON/DOCX/PDF 导出            │
└─────────────────────────┬────────────────────────────────────────────┘
                          │ 工具调用
                          ▼
┌──────────────────────────────────────────────────────────────────────┐
│                         权限与检索工具层                              │
│                                                                      │
│  权限服务                                                           │
│    └─ tenant + user + department + ACL → 可访问 doc_ids 白名单       │
│                          │                                           │
│                          ▼                                           │
│  ToolRegistry：八个生产工具                                         │
│    ├─ search_documents：BM25 / Milvus / RRF / 重排 / Parent-Child   │
│    ├─ get_document：按授权 doc_id、章节和页码读取原文                │
│    ├─ search_tables：按指标、年份检索表头、行、单位和页码            │
│    ├─ calculate：AST 白名单金融计算                                  │
│    ├─ compare_evidence：证据对称比较、缺失和冲突检查                 │
│    ├─ recall_memory：当前用户画像与跨会话事实召回                    │
│    ├─ web_research：受控公开网络搜索                                 │
│    └─ generate_report：带证据编号的可审批报告草稿                    │
│                                                                      │
│  ToolExecutor                                                       │
│    └─ Schema 校验 → ACL/命名空间 → 超时 → Evidence → 审计           │
│                          │                                           │
│                          ▼                                           │
│  证据去重与覆盖检查 → 引用校验 → LLM 生成 → 回答/来源/Hit Rate       │
└─────────────────────────┬────────────────────────────────────────────┘
                          ▲
                          │ 统一索引与文档数据
┌─────────────────────────┴────────────────────────────────────────────┐
│                         数据接入与处理层                              │
│                                                                      │
│  数据源                                                             │
│    ├─ 本地文件目录                                                   │
│    ├─ 用户上传附件                                                   │
│    ├─ Confluence 增量同步                                            │
│    └─ 飞书知识库增量同步                                             │
│                          │                                           │
│                          ▼                                           │
│  多格式解析 → Document/Block/Table/Cell IR → 结构切片 → Embedding    │
│                          │                                           │
│              ┌───────────┼───────────┐                               │
│              ▼           ▼           ▼                               │
│       Document Store   BM25 索引   Milvus 向量库                     │
│              └───────────┬───────────┘                               │
│                          └─ 同步写入文档 ACL                          │
└──────────────────────────────────────────────────────────────────────┘

基础设施：PostgreSQL 保存生产业务数据；Redis 提供缓存、队列和任务协调；
Docker Compose 负责 Web、Agent、PostgreSQL 和 Redis 的生产编排，Milvus
及其 etcd、MinIO 组件提供向量检索基础设施。
```

## 3. 关键业务流程

### 3.1 普通在线问答

```text
用户
 │
 │ 1. 输入问题，主动选择普通 Chat 模式和检索方式
 │    （BM25 / Vector / Hybrid）
 ▼
Web 页面
 │
 │ 2. 整理问题、会话 ID、附件上下文和模式参数
 ▼
Nitro BFF
 │
 │ 3. 验证会话和 CSRF，读取当前用户身份
 │ 4. 生成包含 userId、tenantId、roles、permissions 的短期 JWT
 ▼
FastAPI Agent
 │
 │ 5. 验证 JWT，建立不可由前端任意覆盖的请求上下文
 ▼
权限服务
 │
 │ 6. 根据租户、用户、部门和文档 ACL 查询权限表
 │ 7. 生成当前请求可访问的 doc_ids 白名单
 ▼
Agent 查询理解与工具路由
 │
 │ 8. 识别知识问答、文档查找、总结等意图
 │ 9. 判断是否需要澄清、查询分解或查询改写
│ 10. IntentPolicy 先裁剪候选工具、调用预算和证据策略
│ 11. LLM 在候选集合中选择工具；后端覆盖检索参数和权限过滤
 ▼
ToolRegistry / ToolExecutor
 │
│ 12. 通用问答调用 search_documents；指定原文调用 get_document
│ 13. 指标表格调用 search_tables；个性化问题调用 recall_memory
│ 14. 将 doc_ids_filter 强制注入知识库检索和文档读取
│ 15. 工具输出统一为 ToolExecutionResult，证据型结果转为 Evidence
 ▼
证据门
 │
│ 16. 检查来源、有效性、问题覆盖程度和最低证据数量
│ 17. 证据不足时进行纠正检索；仍不足则明确告知限制
│ 18. 证据通过后关闭检索工具，只允许一次计算、比较或报告后处理
 ▼
LLM 答案生成
 │
│ 19. 只接收合格 Evidence 和已校验的后处理结果
│ 20. 生成正文，并把事实关联到 citation/doc_id/chunk_id
 ▼
Agent 响应整理
 │
│ 21. 校验引用，计算检索数量、来源分布和 Hit Rate
│ 22. 返回进度、答案、引用、traceId、retrieval_metrics
 ▼
Nitro BFF / Web 页面
 │
│ 23. 保存消息、工具调用和结构化 UI parts
│ 24. 实时展示回答、溯源卡片、Hit Rate 和来源分布
 ▼
用户看到最终回答，并可打开原文、划词追问或继续多轮对话
```

安全不变量：没有通过 ACL 的 `doc_id` 不得进入候选、证据、提示词、答案引用或主题文档池。

### 3.2 Deep Research

Deep Research 不是一次阻塞式大模型调用，而是“计划—审批—分批执行—证据复核—报告审批—导出”的持久状态机。

```text
用户主动选择 Deep Research
  -> 提交研究问题、来源范围、报告格式和审批选项
  -> BFF 使用当前登录身份创建 Research Job
  -> Agent 覆盖请求中的 user/tenant，生成 research_id
  -> Planner 生成目标、报告章节和带依赖关系的任务 DAG
  -> Validator 检查循环依赖、任务数量、来源和搜索预算
  -> 保存 Job + Plan v1 + plan_ready 事件
  -> 状态切换为 awaiting_approval(plan)
       |-- 修改计划：携带 expected_version，成功后生成新版本
       |-- 重新规划：保留审批审计并生成新 DAG
       |-- 拒绝：任务终止，不产生检索费用
       `-- 批准：记录审批人、角色、部门、意见和批准版本
  -> 状态切换为 ready，后台 Worker 领取执行权
  -> Redis SET NX EX 获取 research_id Lease
       |-- 未取得：说明其他实例正在执行，本实例退出
       `-- 已取得：周期续租，避免多副本重复搜索和重复计费
  -> Scheduler 计算依赖已满足的 ready tasks
  -> 在 max_parallel_tasks 范围内并行执行同一批任务
       |-- 本地/附件/Confluence/飞书：权限化混合检索
       `-- Web：WebResearchClient 搜索、抓取、安全扫描和来源评级
  -> 每个任务写 task_started / task_completed / task_failed 事件
  -> Evidence Store 保存 canonical URI、摘录、任务、来源和可信等级
  -> 每批任务后保存 Job、Evidence 快照和 checkpoint
  -> 检查下一批来源和累计搜索次数
       |-- 未扩大范围：继续执行
       `-- 新增来源或超预算：暂停并请求 scope_change 审批
  -> 全部任务结束后计算关键任务覆盖、来源分布和冲突
  -> 状态切换为 awaiting_approval(evidence_review)
       |-- 排除证据：同步从任务和报告上下文移除
       |-- 局部重跑：选定 task 回到 pending，不重算无关任务
       |-- 带缺口继续：记录明确决定
       `-- 接受证据：进入报告合成
  -> Report Builder 只根据保留的 Evidence 生成 draft vN
  -> 状态切换为 awaiting_approval(final_report)
       |-- 章节反馈/修订：更新 report version，再次审批
       |-- 拒绝：停止发布
       `-- 批准：approved_report_version = report_version
  -> 状态 completed
  -> 允许导出 Markdown / JSON / DOCX / PDF
```

#### 3.2.1 状态、事件与断点恢复

Research Job 持久化保存计划版本、任务状态、证据 ID、Evidence 快照、预算使用、审批阶段、审批历史、报告版本、已处理幂等键和 checkpoint ID。关键状态包括：

```text
queued -> planning -> awaiting_approval(plan) -> ready -> researching
   -> awaiting_approval(scope_change) -> researching
   -> coverage_check -> awaiting_approval(evidence_review)
   -> synthesizing -> awaiting_approval(final_report) -> completed

任意执行阶段还可以进入 paused / failed / cancelled。
```

事件先写入持久化 `research_events`，再由 `/events?cursor=N` 或 SSE 推送。浏览器断线后携带最后 cursor 重连，从数据库补发遗漏事件，而不是依赖原连接仍然存活。Agent 重启时扫描 `ready/researching` Job，结合 checkpoint 恢复未完成任务；已成功任务及证据不会无条件重跑。审批请求使用 `expected_version` 防止并发覆盖，`idempotency_key` 防止重复点击造成两次状态迁移。

#### 3.2.2 人工审批与权限边界

- 计划未批准时，检索调用数必须为零。
- 来源或预算超出已批准范围时，在工具执行前暂停，而不是执行后补审批。
- 审批权限由租户策略、部门、审批阶段和指定审批人共同决定；可要求最终报告由非创建人审批。
- 等待审批不占用 LLM 或 Worker 并发槽；后台扫描器处理超时等待或取消策略。
- 普通用户只能读取本人同租户任务；越权访问返回 404，避免泄露任务存在性。
- 正式导出同时要求 Job 已完成，且最终批准版本与当前报告版本一致。

#### 3.2.3 工具体系与 Research Worker 的关系

八工具用于普通 Agent 的 Function Calling；Deep Research 采用专用 Scheduler/Worker 调用相同底层检索、网络安全和 Evidence 服务。这样可以复用能力，但不会让模型绕过 DAG、预算、审批和 checkpoint。`web_research` 未配置时，互联网来源明确标记为未启用，本地知识库研究仍可独立运行。

### 3.2.4 普通 Agent 的工具选择与受控 Agent Loop

```text
QueryPlan
  -> IntentPolicy 按意图生成候选工具和预算
       |-- knowledge_qa：search / get / tables / calculate / memory
       |-- document_search：search / get
       |-- summarization：search / get / tables / report
       `-- comparison：search / get / tables / calculate / compare
  -> LLM Function Calling
  -> ToolExecutor 校验名称、JSON Schema、超时和结构化输出
  -> 身份敏感工具读取服务端 AccessContext
  -> Evidence Gate
       |-- 不足：有限纠正检索
       `-- 通过：关闭所有检索工具
  -> 至多一次 calculate / compare_evidence / generate_report
  -> 强制最终答案与引用检查
```

这里的模型负责语义选择，代码负责工具白名单、调用上限、权限、数据边界和停止条件。即使模型生成其他用户的 `doc_id`，`get_document` 和 `search_tables` 仍会按当前 JWT 身份重新授权。

### 3.3 附件与知识库联合检索

1. 聊天页选择文件及可见范围：仅自己、本部门或全员。
2. BFF 以 multipart 方式转发文件，同时透传当前登录身份。
3. Agent 校验大小、扩展名和权限范围，普通用户不能替其他用户或其他部门授权。
4. Parser 输出统一 Document IR；结构化切片后生成向量。
5. 文档写入 Document Store、Milvus 和 BM25，并写入 ACL。
6. 后续提问时，该附件与企业知识库走同一检索器；是否可见仍由当前用户白名单决定。

### 3.4 Confluence 增量同步

Confluence 同步解决的是在线页面“新增、修改、删除和权限变化”持续进入企业知识库，而不是一次性下载页面。

```text
PowerShell 单次或定时任务
  -> 读取本地 .confluence.env（凭据不进入 Git）
  -> 使用邮箱 + Atlassian API Token 建立 Session
  -> 创建 SPACE_KEY.lock
       |-- 锁已存在：拒绝同一空间重复同步
       `-- 创建成功：开始本轮运行
  -> REST API 按 50 条分页枚举 Space 页面
  -> 读取 page_id、version、更新时间和历史信息
  -> 加载 SPACE_KEY.json 上次同步状态
  -> 计算增量集合
       |-- page_id 不在旧状态：新增
       |-- version 与旧状态不同：修改
       |-- version 相同：跳过正文下载和向量化
       `-- 旧状态存在但本轮不存在：删除
  -> 对新增/修改页面读取 body.view、version、history
  -> 解析 HTML 标题、段落、列表、宏、表格和附件
  -> 生成稳定 Document IR、source_url 和 page_id 元数据
  -> 根据标题/结构进行语义切分和 Parent-Child 构建
  -> BGE 批量生成 Embedding
  -> 按稳定 doc_id/chunk_id 写入 Milvus chunks
  -> 保存 Document Store JSON
  -> 读取页面 read restrictions（可选权限同步）
       |-- 无限制：映射为 all
       |-- 用户/用户组可映射：写入项目 user/department ACL
       `-- 受限主体无法映射：fail closed，不扩大可见范围
  -> 对删除页面取得历史关联 doc_ids
  -> 删除 Milvus chunks + Document JSON + 文档 ACL
  -> 基于当前 Document Store 重建 BM25
  -> 原子写入 SPACE_KEY.json
       |-- pages：版本、doc_ids、synced_at
       |-- last_run：本轮结果
       `-- runs：最近 100 次成功/失败审计
  -> finally 删除空间锁
```

API 遇到 429 时按 1、2、4、8、16 秒指数退避，最多五次；其他 HTTP 错误或解析/入库失败会写入 `failed` 运行记录并抛出异常。定时模式不会把失败伪装成成功，下一周期根据最后成功状态重新计算增量。回答阶段引用保留 Confluence 原页面 URL，Hit Rate 归入 Confluence；是否能够命中仍取决于当前登录用户的本地 ACL 白名单。

运行一次：

```powershell
.\deploy\confluence_sync.ps1 -Space "test"
```

持续运行（示例：每 15 分钟）：

```powershell
.\deploy\confluence_sync.ps1 -Space "test" -IntervalSeconds 900
```

### 3.5 飞书知识库增量同步

飞书连接器使用企业自建应用身份同步 Wiki 节点和新版文档块。它与 Confluence 共用 Document IR 和下游索引，但鉴权、树遍历和增量键不同。

```text
PowerShell 单次或定时任务
  -> 读取本地 .feishu.env
  -> 使用 app_id + app_secret 换取 tenant_access_token
  -> Token 保存在进程内并按 expires_in 提前 60 秒刷新
  -> 创建 SPACE_ID.lock，阻止同一知识空间并发同步
  -> 从 Wiki 根节点开始广度优先遍历
       -> 每页最多 50 个节点
       -> has_child 节点继续加入队列
       -> node_token 去重，避免异常树结构重复访问
  -> 按 obj_type 分类
       |-- docx：进入文档同步
       `-- sheet/bitable/file 等：记录 unsupported_nodes，不静默丢失
  -> 对每个 docx 读取 document meta
  -> 比较 revision_id 与 SPACE_ID.json 的历史版本
       |-- 未出现或 revision 变化：下载并重建
       `-- revision 相同：复用历史 doc_id，跳过处理
  -> 分页读取全部新版文档 blocks（每页最多 500）
  -> 把标题、段落、列表、代码和表格块转换为 Markdown + ContentBlock
  -> 使用 obj_token 生成稳定 doc_id 和企业飞书 source_url
  -> 语义切分、Embedding、Document Store、Milvus 入库
  -> 权限处理
       |-- permission_sync=false：使用 all/users/departments 静态配置
       `-- permission_sync=true：分页读取文档成员并通过映射表生成 ACL
  -> 计算历史节点与当前节点差集
  -> 删除失效节点对应的 Milvus chunks、Document JSON 和 ACL
  -> 全部变化处理完成后重建 BM25
  -> 原子写入 SPACE_ID.json
       |-- nodes：obj_token、doc_id、revision、title、synced_at
       |-- last_run：节点总数、docx 数、变化、删除和新增 chunks
       `-- runs：最近 100 次运行审计
  -> finally 删除空间锁
```

飞书 API 的 GET 请求遇到 429 时最多指数退避五次；平台业务 `code != 0`、鉴权失败和入库异常都会形成失败审计。只申请 API Scope 并不足以读取知识库，应用还必须被加入目标空间或文档权限成员。在线回答时，飞书文档与本地、附件和 Confluence 共用 BM25/Milvus 检索与 ACL 过滤，引用跳回企业飞书页面，Hit Rate 归入飞书来源。

当前边界是：连接器已实现 `docx` 文档块，其他 Wiki 对象会进入 `unsupported_nodes`；如需支持电子表格或多维表格，应新增对应平台解析器，不能把它们错误当作普通文本。

### 3.6 知识库数据源接入与管理

当前知识库数据源不是由 Agent 临时读取文件，而是全部经过“数据源连接器 → 统一 Document IR → 结构化切片 → Document Store/BM25/Milvus → ACL”的正式入库流程。

| 来源 | 当前能力 | 主要入口 | 更新方式 |
|---|---|---|---|
| 本地目录 | PDF、Word、PPT、Excel、CSV、HTML、Markdown、TXT 等解析入库 | `data-persistence/data/raws` | 手动或计划任务扫描 |
| 用户附件 | 聊天页上传并选择本人/部门/全员可见 | `/api/documents/upload` | 上传时即时入库 |
| Confluence | 页面、宏和附件解析；版本增量与删除传播 | `deploy/confluence_sync.ps1` | 单次或定时同步 |
| 飞书 | Wiki 节点和新版文档块；revision 增量与删除传播 | `deploy/feishu_sync.ps1` | 单次或定时同步 |
| Web Search | Deep Research 外部证据接口 | `WEB_SEARCH_ENDPOINT` | 查询时获取，当前未配置供应商 |

截至 2026-08-22，本地原始目录已有 14 个文件，Document Store 已生成 31 份处理后 JSON，BM25 索引存在。Confluence 和飞书连接器代码已经完成，但是否有真实在线内容取决于企业凭据和目标空间配置；`WEB_SEARCH_ENDPOINT` 为空时不启用互联网搜索。

#### 3.6.1 数据进入知识库后的统一处理流程

```text
数据源
 ├─ 本地文件目录
 ├─ 用户上传附件
 ├─ Confluence 页面与附件
 └─ 飞书 Wiki 与文档块
          │
          ▼
数据源适配器
 ├─ 读取原始内容和来源地址
 ├─ 识别新增、修改和删除
 ├─ 生成稳定 doc_id
 └─ 映射租户、用户和部门权限
          │
          ▼
多格式解析器
 └─ 统一转换为 Document / Block / Table / Cell IR
          │
          ▼
结构感知切片
 ├─ 保留标题、页码、表格和单元格来源
 ├─ 生成 chunk_id、chunk_text 和 source_url
 └─ 生成 Embedding 向量
          │
          ├──────────────┬──────────────┐
          ▼              ▼              ▼
 Document Store       BM25 索引      Milvus 向量库
 正文和结构元数据      关键词检索      语义检索
          └──────────────┼──────────────┘
                         │
文档 ACL ──→ 当前用户 doc_ids 白名单
                         │
                         ▼
                    统一 SearchTool
                         │
                         ▼
              已授权证据 → 回答 → 引用 → Hit Rate
```

不同平台的原始数据最终都转换为统一 `Document`，至少包含稳定 `doc_id`、标题、正文、内容块、表格、来源 URL、来源类型、更新时间和分块。检索时先根据 JWT 中的租户、用户和部门生成可访问 `doc_ids`，再执行关键词、向量或混合检索。未授权内容不得进入候选、提示词、回答、引用或 Hit Rate。

#### 3.6.2 本地文件接入

支持 PDF、DOC/DOCX、PPTX、XLS/XLSX、CSV、HTML、TXT、Markdown 和 JSON 等格式。结构化解析会尽量保留标题层级、页码、工作表、表格行列、公式和单元格来源；扫描型 PDF 如果没有 OCR，可能只能提取少量文字。

把文件放入以下目录，可以按部门或知识域建立子目录：

```text
D:\bank_agent\data-persistence\data\raws
```

目录只用于文件管理，不能代替权限控制。正式可见范围仍由文档 ACL 决定。

执行入库前确认 Milvus 正常：

```powershell
docker start milvus-etcd milvus-minio milvus-standalone
docker ps --filter "name=milvus"
```

运行本地入库：

```powershell
cd D:\bank_agent
conda activate htc_project
$env:PYTHONPATH = "D:\bank_agent\data-pipeline;D:\bank_agent\data-persistence;D:\bank_agent\toolset"

& D:\miniconda3\envs\htc_project\python.exe `
  D:\bank_agent\data-pipeline\pipeline\process.py `
  D:\bank_agent\data-persistence\data\raws `
  --milvus-host localhost `
  --milvus-port 19530
```

无结构纯文本使用 500 字符、100 字符重叠的兼容回退；结构化文档使用标题章节树、相邻段落 Embedding 相似度和 700 字符上限确定边界，不再以固定长度作为首要切分依据。处理结果写入：

```text
D:\bank_agent\data-persistence\data\documents
D:\bank_agent\data-persistence\data\bm25_index.pkl
Milvus: localhost:19530
```

新增文件后重新执行即可入库。文件修改后应以稳定 `doc_id` 覆盖旧分块；删除原文件时还必须同步删除 Document Store、Milvus 分块和 ACL，并重建 BM25，不能只删除 `raws` 中的源文件。入库完成后在 `/admin` 为文档设置全员、指定用户或指定部门可见。

#### 3.6.3 聊天附件接入

用户在聊天页面上传文件时选择仅本人、本部门或全员可见。Web/BFF 透传登录身份，Agent 生成 `upload-<uuid>` 文档 ID，并完成解析、切片、向量化、Document Store、Milvus、BM25 和 ACL 写入。附件随后与本地及在线知识库进入同一 SearchTool，引用使用 `upload://...` 来源，Hit Rate 计入“上传附件”。

权限验收必须使用两个用户：用户 A 上传仅本人可见文件后能够提问并引用；用户 B 不得检索到该文件的 `doc_id`、分块、摘要或引用。当前附件链路要求 Milvus 可连接，若 `localhost:19530` 未启动，上传可能返回错误。

#### 3.6.4 Confluence 接入

复制并编辑凭据模板：

```powershell
cd D:\bank_agent
Copy-Item .\data-pipeline\.confluence.env.example .\data-pipeline\.confluence.env
notepad .\data-pipeline\.confluence.env
```

填写：

```dotenv
CONFLUENCE_BASE=https://your-domain.atlassian.net/wiki
CONFLUENCE_EMAIL=your_email@domain.com
CONFLUENCE_TOKEN=your_api_token
CONFLUENCE_TENANT_ID=default
CONFLUENCE_VISIBILITY=all
CONFLUENCE_SUBJECT_IDS=
```

`CONFLUENCE_TOKEN` 是 Atlassian API Token，不是登录密码。`CONFLUENCE_VISIBILITY` 可设置为 `all`、`users` 或 `departments`；后两者通过逗号分隔的 `CONFLUENCE_SUBJECT_IDS` 指定用户或部门。生产环境应进一步把 Confluence 页面/空间权限映射为本项目 ACL，不能把原平台私有页面统一设置为全员可见。

单次与定时同步：

```powershell
.\deploy\confluence_sync.ps1 -Space "SPACE_KEY"
.\deploy\confluence_sync.ps1 -Space "SPACE_KEY" -IntervalSeconds 900
```

连接器分页读取页面、宏和附件，比较页面版本，只处理新增或变更页面；页面删除后同步清理 Document Store、Milvus 和 ACL并重建 BM25。同步状态和最近运行审计位于 `data-pipeline/data/confluence-sync`。回答引用跳回 Confluence 原页面，Hit Rate 计入“Confluence”。

#### 3.6.5 飞书知识库接入

先在飞书开放平台创建企业自建应用，获得 App ID 和 App Secret，开通知识库、Wiki 节点和文档读取权限，并把应用加入目标知识空间或对目标文档授权。

开放平台侧需要完成以下步骤：

1. 创建“企业自建应用”；
2. 申请读取知识空间节点、新版文档元数据和全部文档块所需的只读权限；
3. 发布应用版本并由企业管理员审核；
4. 将应用或应用机器人加入目标知识库成员并授予阅读权限，仅申请 API scope 但未加入知识库仍可能返回无权限；
5. 从“凭证与基础信息”复制 App ID 和 App Secret；
6. 在 API 调试台调用“获取知识空间列表”，取得真正的 `space_id`，不能用空间名称代替。

复制并编辑配置：

```powershell
Copy-Item .\data-pipeline\.feishu.env.example .\data-pipeline\.feishu.env
notepad .\data-pipeline\.feishu.env
```

填写：

```dotenv
FEISHU_APP_ID=cli_xxxxxxxxxxxxxxxx
FEISHU_APP_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
FEISHU_BASE_URL=https://open.feishu.cn
FEISHU_WEB_BASE_URL=https://your-company.feishu.cn
FEISHU_TENANT_ID=default
FEISHU_VISIBILITY=all
FEISHU_SUBJECT_IDS=
```

国际版 Lark 使用 `https://open.larksuite.com`。权限范围同样支持 `all`、`users` 和 `departments`。

单次与定时同步：

```powershell
.\deploy\feishu_sync.ps1 -SpaceId "SPACE_ID"
.\deploy\feishu_sync.ps1 -SpaceId "SPACE_ID" -IntervalSeconds 900
```

连接器递归读取 Wiki 节点和新版文档块，通过 `revision_id` 判断变化；删除节点同步清理 Document Store、Milvus 和 ACL并重建 BM25。同步状态位于 `data-pipeline/data/feishu-sync`，回答引用跳回企业飞书页面，Hit Rate 计入“飞书”。

首次运行会处理空间内全部 `docx`，之后只处理 `revision_id` 变化的文档。非 `docx` 节点不会静默跳过，而是写入状态文件的 `unsupported_nodes`。查看最近一次同步审计：

```powershell
$state = Get-Content ".\data-pipeline\data\feishu-sync\SPACE_ID.json" -Raw | ConvertFrom-Json
$state.last_run | ConvertTo-Json -Depth 10
```

`.feishu.env` 已被 Git 忽略，不得提交 App Secret。`FEISHU_VISIBILITY=all` 表示当前租户全员可见；设为 `users` 或 `departments` 时，必须在 `FEISHU_SUBJECT_IDS` 中填写逗号分隔的项目用户或部门 ID。生产环境建议启用远端权限映射；无法映射的受限主体按拒绝访问处理。

#### 3.6.6 Web Search 与其他在线平台

Deep Research 提供 provider-neutral 的 `WEB_SEARCH_ENDPOINT`，但当前生产配置为空，因此互联网搜索不是当前默认可用数据源。启用供应商后，网页内容在研究任务中形成 Evidence 和引用，默认不会永久进入企业知识库。

如果后续接入 SharePoint、OneDrive、Google Drive、Notion、企业网盘或数据库，连接器必须实现：最小权限认证、目录/文档枚举、稳定外部 ID、增删改检测、平台权限到本项目 ACL 的映射、正文与附件读取、统一 Document IR、幂等入库、同步锁与重试、删除传播、来源 URL 和自动验收。不能只实现“下载内容并写入向量库”，否则权限变化和原文删除后会遗留越权数据。

#### 3.6.7 数据源验收标准

每个数据源接入后必须验证：

1. 新增文档能被 BM25、向量和混合检索命中；
2. 修改后旧内容不再返回，新内容可检索；
3. 删除后 Document Store、Milvus、BM25 和 ACL 均不再保留；
4. 用户 A/B 权限隔离有效，未授权分块不出现在答案和引用中；
5. 表格、页码、标题、附件和在线原文均可溯源；
6. Hit Rate 的本地、附件、Confluence、飞书和互联网分类正确；
7. 同步失败可以重试且不会重复写入；
8. API Token、App Secret 等凭据不进入 Git、日志或测试报告；
9. Milvus 不可用时明确区分“问答降级”和“入库失败”。

## 4. 分层完整设计

### 4.1 Web 展示层

技术：Vue 3、TypeScript、Vite、Nitro、Drizzle、SQLite。

#### 交互与视觉设计

前端采用低干扰的“香槟金证据工作台”结构：首页打开即进入问答，不经过功能门户或数据看板；固定侧栏只保留新建问答、历史会话、话题、知识库、收藏和研究审批等高频入口，主体区域把注意力集中在输入、回答、证据与审批动作上。整体使用暖纸色、墨色和古金强调色，浅色模式采用深古金保证文字与按钮对比度，深色模式采用亮香槟金。回答气泡、主输入区和侧栏使用克制的 Web 磨砂玻璃近似效果，通过半透明叠层、背景模糊、内高光和柔和环境阴影表达 iOS 式空间层级；不支持模糊或启用降低透明度时自动回退为实色。玻璃只服务于回答、输入和导航层级，不扩散成彩色卡片墙。输入聚焦、模式切换、示例问题进入和按钮按压使用 100–480ms 的轻量动效，并统一遵守 `prefers-reduced-motion`。

输入区将两个会改变执行链路的决策显式放在发送按钮旁：用户可直接切换“普通问答 / Deep Research”，也可选择“混合检索 / 向量检索 / 关键词检索”。Deep Research 不再藏在附件菜单内；进入会话后仍保留当前选择，并随每次消息传给服务端。混合检索用于默认的语义与术语兼顾场景，向量检索适合概念性表达，关键词检索适合指标名、法规编号和精确术语。移动端将这些控件换行排列，保持可触达且不挤压文本输入。

知识库页面延续同一信息层级：普通用户只看到本人上传或 ACL 授权的文档，管理员可查看全部文档；页面提供来源与可见范围筛选、知识分块/结构块统计、正文查看和源文件入口。研究审批页把计划、范围预算、证据和最终报告审批统一为任务状态与明确动作，避免用颜色代替状态文字。

导航栏提供全局显示设置，用户可选择紧凑（15px）、标准（16px）或大字（18px）。设置立即作用于根字号，使所有 `rem` 尺寸的正文、标题与控件同步缩放，并通过浏览器本地存储跨刷新保留，不进入用户业务数据或服务端权限域。

主要职责：

- 首页即问答；Chat/Deep Research 与 Hybrid/Vector/BM25 均由用户显式选择。
- 流式 UI 消息协议、研究进度、引用标记和来源面板。
- 附件上传及可见范围选择。
- `/admin` 用户、部门、文档权限管理。
- 会话、主题空间、主题文档池、收藏和反馈持久化。
- CSRF 防护、会话 Cookie 和 Agent JWT 桥接。

关键模块：

- `web/src/pages/chat/[id].vue`：主问答页、模式选择和附件上传。
- `web/src/components/chat/AnswerModeSwitch.vue`：普通问答与 Deep Research 的显式模式开关。
- `web/src/components/chat/RetrievalModeSelect.vue`：混合、向量和关键词检索模式选择。
- `web/src/components/DisplaySettings.vue`：全局字体大小选择和本地持久化。
- `web/src/pages/admin/index.vue`：权限管理后台。
- `web/server/routes/api/chats/[id].post.ts`：问答 BFF、异步研究状态、引用和消息持久化。
- `web/server/routes/api/documents/upload.post.ts`：附件上传代理。
- `web/server/utils/agentClient.ts`：受控生成 Agent 请求头和身份透传。
- `web/server/utils/session.ts`：用户会话。
- `web/server/utils/metrics.ts`：在线调用指标。

### 4.2 Agent 应用层

技术：FastAPI、Pydantic、可插拔 LLM、异步任务。

主要职责：

- API Contract、认证中间件、上下文注入和健康状态。
- 意图识别、澄清、查询规划、Agent 循环、工具调用、证据门和引用校验。
- 普通问答和 Deep Research 两类执行模型。
- 流式 SSE 进度；耗时操作在线程任务中运行，避免阻塞事件循环。
- LLM 网络错误、429 和 5xx 指数退避重试。
- 首轮标题采用确定性生成，避免额外 LLM 网络调用造成十几秒延迟。

关键模块：

- `agent/agent/agent.py`：问答主入口、结果映射、引用检查、会话保存。
- `agent/agent/orchestration/orchestrator.py`：从问题到运行结果的编排。
- `agent/agent/runtime/runner.py`：Agent 状态机、工具执行和答案生成。
- `agent/agent/llm/llm_client.py`：兼容 OpenAI API 的模型客户端与重试。
- `agent/agent/api/chat_routes.py`：问答、历史、工具目录和 SSE。
- `agent/agent/research/application.py`：Research Job 生命周期、DAG 调度、取消和报告合成。
- `agent/agent/api/research_routes.py`：任务、事件、证据和导出接口。
- `agent/agent/research/exporter.py`：四格式报告导出。
- `agent/agent/service/document_ingestion.py`：附件解析到多索引入库的事务链路。

### 4.3 权限与安全层

权限模型包含：

- 租户：`tenant_id` 是最外层隔离边界。
- 用户：文件可直接授权给一个或多个用户。
- 部门：用户属于部门，文档可授权给部门。
- 全员：仅在同一租户范围内公开。
- 角色：管理员可管理用户、部门和 ACL；普通用户仅能按业务权限操作。
- 资源：ACL 以 `doc_id` 为检索过滤最小资源键。

关键模块：

- `agent/agent/authz/context.py`：每个请求的访问上下文。
- `agent/agent/authz/store.py`：用户、部门、ACL 和白名单计算。
- `agent/agent/api/admin_routes.py`：管理接口。
- `agent/agent/api/document_routes.py`：上传权限约束。
- `toolset/tool_layer/search_tool.py`：检索时注入允许文档集合。
- `data-persistence/storage/milvus_store.py`：向量查询过滤与按文档删除。

### 4.4 工具与检索层

检索支持：

- BM25：适合精确术语、接口名和关键词。
- Vector：适合语义相似表达。
- Hybrid：融合两路结果，兼顾召回与准确性。
- 中英混合 BM25：中文使用 jieba 与字符二元组，英文使用正则、停用词和 Snowball 词干；文档标题与章节标题获得字段权重。
- 语义重排默认启用：使用项目本地 BGE Embedding 对候选重新评分，并融合原始召回分；表格型问题对表格 Chunk 增加有限奖励。可选 CrossEncoder，但不再依赖其在线下载才能重排。
- Parent-Child 检索：Child 用于精确召回，命中后展开有界 Parent 章节上下文；同一 Parent 最多占用两个结果，避免一个章节挤满 Top K。
- 查询改写、意图路由、重排和回退均保留配置开关。
- 检索日志输出模式、得分、候选数、路径、回退原因和总耗时。

关键模块：

- `toolset/tool_layer/registry.py`：工具注册和公开元数据。
- `toolset/tool_layer/executor.py`：工具调用、超时和错误封装。
- `toolset/tool_layer/search_tool.py`：统一检索入口和 ACL 过滤。
- `toolset/retrieval/bm25_index.py`：词法索引。
- `toolset/retrieval/vector_retriever.py`：Milvus 向量检索。
- `toolset/retrieval/hybrid_retriever.py`：融合排序。
- `toolset/retrieval/reranker.py`：离线 Embedding 重排与可选 CrossEncoder 重排。

### 4.5 数据处理层

统一数据模型：

- `Document`：文档级标题、来源、更新时间、分类、权限资源 ID。
- `ContentBlock`：标题、段落、列表、键值、表格和图形。
- `TableIR`：表头、单元格、质量分和警告。
- `CellIR`：行列键、原值、归一值、单位、公式、工作表、页码、来源和置信度。
- `Chunk`：包含稳定 `chunk_id`、`parent_id`、Parent 正文、章节路径、标题、前后邻居、页码、Token 数、Chunk 类型、表格 ID 和单元格范围。

解析器：PDF、DOCX、DOC、PPTX、HTML、XLSX、CSV、TXT、Markdown、JSON。

结构化增强：

- Excel 同时读取计算值和公式工作簿。
- PDF 表格记录页码与边界框。
- `PDF_OCR_ENABLED=true` 时，对无文本页启用 PyMuPDF/Tesseract OCR 回退；OCR 不可用时记录错误而不破坏普通解析。
- `pipeline/structured_quality.py` 检查空表、参差行、空表头和缺失单元格溯源，并生成确定性质量分。
- `pipeline/chunker.py` 先按 Heading 构建 Section/Parent，再按段落语义相似度生成 Child；长度只作为硬上限。
- 大表格按“重复表头 + 行组”生成多个表格 Child，保留 `table_id` 和 `cell_range`，避免整张大表作为一个模糊向量。
- 无标题纯文本继续使用滑动窗口作为兼容回退；旧 Document JSON 可被新模型读取。

层级索引升级与恢复：

```powershell
# 重建 Parent-Child、BM25，并在 Milvus 可用时同步重建向量
.\deploy\rebuild_hierarchical_index.ps1

# Milvus 暂不可用时只重建文档与 BM25
.\deploy\rebuild_hierarchical_index.ps1 -SkipMilvus

# 只重建 BM25
.\deploy\rebuild_hierarchical_index.ps1 -Bm25Only -SkipMilvus
```

每次重建前，现有 Document JSON 自动备份到 `deploy/index-backups/<timestamp>`，报告写入 `deploy/test-reports/hierarchical-index-rebuild-latest.json`。2026-08-23 已将 31/31 文档成功迁移为层级 Chunk，共生成 416 个 Child；31/31 文档的新向量已写入 Milvus，失败数为 0，备份位于 `deploy/index-backups/20260823-143746`。

### 4.6 持久化与基础设施层

- PostgreSQL：生产级研究、审计或扩展业务状态。
- Redis：缓存、协调和后续分布式任务基础。
- SQLite：Web 会话/业务数据和当前权限表。
- Document Store：解析后 Document JSON。
- Milvus：384 维文档分块向量及元数据。
- etcd/MinIO：Milvus 元数据和对象存储依赖。
- Docker Volume：数据库、缓存、Web 数据和 Hugging Face 模型缓存持久化。

## 5. API 能力总览

| 领域 | 代表接口 | 能力 |
| --- | --- | --- |
| 健康 | `/health`、`/ready` | 进程与检索/意图就绪状态 |
| 问答 | `/api/chat`、`/api/chat/stream` | 普通问答、SSE 进度、答案与引用 |
| 研究 | `/api/research/jobs` | 异步创建任务 |
| 研究事件 | `/api/research/jobs/{id}/events` | 游标事件或 SSE |
| 研究证据 | `/api/research/jobs/{id}/evidence` | 当前任务证据集合 |
| 研究控制 | `approve/run/cancel` | 审批、执行与取消 |
| 导出 | `/api/research/jobs/{id}/export` | Markdown/JSON/DOCX/PDF |
| 附件 | `/api/documents/upload` | 解析、入库、索引和 ACL |
| 权限 | `/api/access/documents` | 当前用户可访问文档集合 |
| 管理 | `/api/admin/*` | 用户、部门和文档 ACL CRUD |
| 工具 | `/api/tools` | 可用工具元数据 |

## 6. 测试体系与当前结果

### 6.1 静态与构建验证

| 范围 | 命令/方式 | 结果 |
| --- | --- | --- |
| Web 类型检查 | `pnpm --dir web typecheck` | 通过 |
| Web 代码规范 | `pnpm --dir web lint` | 通过 |
| Web 生产构建 | `pnpm --dir web build` | 通过，1535 个客户端模块、535 个服务端模块 |
| Python 编译检查 | 新增同步、权限、研究模块 | 通过 |

### 6.2 自动化单元与集成测试

| 层 | 最近执行结果 | 覆盖重点 |
| --- | ---: | --- |
| 数据处理层 | 9/9 | 多格式解析、表格质量、结构化 IR、飞书认证/遍历/块渲染 |
| 持久化层 | 4/4 | 文档与存储行为 |
| 工具层 | 4/4 | 工具注册、执行、检索契约 |
| Research 定向测试 | 5/5 | 异步生命周期、证据、导出、Web Research |
| Agent 测试集合 | 322/322 | 认证、权限、编排、检索、记忆、研究和 API，耗时 52.53 秒 |

### 6.3 生产 E2E

最新全量报告：

- `deploy/test-reports/production-e2e-20260822-171636.json`
- `deploy/test-reports/production-e2e-20260822-171636.html`

结果：14/15。唯一失败项是容器刚重建后 Web 首页连接被 Windows 主机中止；其余 14 项全部通过，包括：

- Agent 健康与检索就绪。
- JWT 缺失与伪造拒绝。
- 普通用户/管理员角色边界。
- 用户、部门和文档 ACL 建立。
- 用户 A、用户 B 的隔离集合精确匹配。
- 附件上传、切片、向量/BM25 入库和本人 ACL。
- 异步 Research Job、事件、证据和四格式导出。
- BM25、Vector、Hybrid 和 Deep Research 真实在线问答。

服务稳定后的复验报告：

- `deploy/test-reports/production-e2e-20260822-171719.json`
- `deploy/test-reports/production-e2e-20260822-171719.html`
- 结果：11/11，全通过。

全量测试 P50 为 68.9 ms，P95 为 14857.6 ms。这里的低延迟项主要是健康、认证与 ACL API；真实问答延迟由意图模型、Agent 工具循环、答案模型及完整性检查共同构成，日志中单次问答约 14–20 秒。

### 6.4 并发性能验收

最近完整负载报告：

- `deploy/test-reports/online-load-20260822-162417.json`
- `deploy/test-reports/online-load-20260822-162417.html`

该轮覆盖 10、50、100 并发，共 160 个真实在线问答请求，160/160 成功。负载测试同时记录每阶段成功率、吞吐、P50、P95、P99、最大耗时、回答长度、引用数和错误聚合。

一键运行：

```powershell
.\deploy\online_load_test.ps1
```

### 6.5 层级 RAG 固定评测集

固定检索评测集位于 `evals/retrieval_quality.json`，当前覆盖 API Contract、Query Understanding、ToolExecutor、Evidence Gate 和 Intent Classifier。评测程序记录 Recall@K、MRR、单题延迟、命中排名和 Parent 多样性，不以“接口返回 200”代替检索质量。

一键执行：

```powershell
.\deploy\retrieval_eval.ps1 -Mode bm25 -TopK 5
```

2026-08-23 当前 Hybrid 结果：Recall@5 100%、MRR 0.74、5/5 通过。新增层级切片、表格行组、父级展开、中英分析器和权限映射相关回归测试，与既有检索/权限测试合计 32/32 通过；Agent 全量测试同步提升为 323/323 通过。

#### FinanceBench 金融检索基准

为了避免仅使用项目内部5条技术文档问题得出过度乐观结论，项目已接入 Patronus AI 发布的 FinanceBench 开源子集。数据位于 `evals/financebench_open_source.jsonl`，包含150条金融问答、标准答案和证据页，许可为 CC BY-NC 4.0。

当前评测严格定义为“在官方开放证据页语料上的检索评测”：共150个问题、168个去重证据页；它不等价于完整年报语料检索，也不等价于端到端答案准确率。评测将证据页作为 Parent，以子块召回后按 Parent 聚合，只有正确的文档与证据页进入 Top K 才算命中。

一键执行：

```powershell
.\deploy\financebench_retrieval_eval.ps1 -TopK 5
```

2026-08-23 全量150题结果：

| 方案 | Recall@5 | MRR |
| --- | ---: | ---: |
| 定长切分 + 纯向量基线 | 75.33% | 0.5713 |
| 定长切分 + Hybrid 基线 | 84.00% | 0.7009 |
| 语义切分 + Parent 聚合 + Hybrid | 84.00% | 0.6708 |
| 语义切分 + Parent 聚合 + Hybrid + 受限重排 | 84.00% | 0.6856 |

与“定长切分 + 纯向量”的朴素基线相比，完整链路 Recall@5 提升8.67个百分点，MRR提升0.1143；其中信息抽取类 Recall@5 为90.32%，数值推理类为90.70%。但相较“定长切分 + Hybrid”，高级链路 Recall@5持平、MRR低0.0153，因此当前证据只能证明混合检索相对纯向量有明确收益，不能声称语义切分和 Parent-Child 已独立带来总体提升。该失败结论将作为后续优化依据，而不是删除或隐藏。

完整明细保存在 `deploy/test-reports/financebench-retrieval-latest.json`，逐题记录期望证据页、召回页、命中排名和问题推理类型。首次运行会生成向量与语义分块缓存，后续运行直接复用。

### 6.6 测试结果解读

- 权限隔离已经由“接口可见”升级为“检索候选不可见”，满足回答和引用不泄露的要求。
- Deep Research 已从同步接口升级为真实后台任务，短时间内能看到任务状态和证据增长。
- 标题生成移除第二次模型调用后，首轮问答减少一段不必要网络等待。
- 当前主要性能成本仍是外部 LLM 多阶段调用，而不是 BM25/Milvus 检索；检索通常为几十到数百毫秒，复杂问答的模型阶段可达到十几秒。

## 7. 生产部署与运行

首次部署前根据 `agent/.env.production.example` 准备本地生产配置，并执行 `deploy/production_check.ps1` 检查必填项。真实数据库密码、Redis 密码、JWT 密钥和模型 API Key 只能保存在本地环境或密钥管理系统中，不得提交到 Git。当前 JWT 验证支持 HS256；若企业身份平台签发 RS256/OIDC Token，必须先接入 JWKS 公钥验证，不能拿 HS256 密钥验证 RS256 Token。

启动：

```powershell
cd D:\bank_agent
docker compose -f deploy\docker-compose.production.yml up -d
```

检查：

```powershell
docker compose -f deploy\docker-compose.production.yml ps
Invoke-RestMethod http://localhost:8000/health
Invoke-RestMethod http://localhost:8000/ready
```

综合在线验收：

```powershell
& D:\miniconda3\envs\htc_project\python.exe deploy\production_e2e_eval.py
```

当前部署说明：Agent 新能力已通过 `deploy/Dockerfile.incremental` 基于已验证模型运行时做增量构建，避免每次重新下载体积巨大的 Torch/CUDA 依赖；标准 `deploy/Dockerfile` 仍可用于干净环境全量构建。

正式生产还应配置反向代理、TLS、域名、日志采集、告警、PostgreSQL 备份恢复、Redis 持久化和网络访问控制。使用外部 PostgreSQL 或 Redis 时，只需在本地生产配置中填写连接串并从 Compose 启动范围中排除对应基础服务。

## 8. 配置边界

代码已经完成，但以下外部服务仍需要真实凭据才能执行现场验收：

- Confluence：`CONFLUENCE_BASE`、`CONFLUENCE_EMAIL`、`CONFLUENCE_TOKEN`、空间 Key。
- 外部 LLM：`LLM_API_BASE`、`LLM_API_KEY`、`LLM_MODEL`。
- 飞书：`FEISHU_APP_ID`、`FEISHU_APP_SECRET`、企业域名和知识库 `space_id`。
- OCR：当前已有可选 Tesseract 回退；后续推荐接入 OCR/视觉大模型 API 作为默认通道，本地 OCR 作为敏感数据和 API 故障兜底。

这些属于运行环境接入，不是业务代码缺失。Confluence 同步器在无凭据环境下不会伪造在线成功记录。

Confluence 和飞书现在支持可选的远端权限同步。复制 `data-pipeline/permission-map.example.json` 为 `permission-map.json`，把 Atlassian account/group 或飞书 member/group ID 映射为本项目 user/department ID，再启用 `CONFLUENCE_PERMISSION_SYNC=true` 或 `FEISHU_PERMISSION_SYNC=true`。远端受限但无法映射的主体默认不写入 ACL，即拒绝访问；未启用时继续使用各平台配置中的静态 `VISIBILITY/SUBJECT_IDS`。

## 9. 开发迭代流程

```text
需求与验收标准
  │
  ├─ 明确用户价值、允许行为和拒绝行为
  └─ 明确功能、权限、性能和数据验收指标
  ▼
架构、数据与权限设计
  │
  ├─ 更新统一数据模型和 API Contract
  ├─ 确认 Web / Agent / Tool / Data 各层边界
  └─ 确认数据迁移、权限过滤和回滚方案
  ▼
分层实现
  ▼
单元测试
  ▼
跨层集成测试
  ▼
前端类型检查 + Agent 检查 + 生产构建
  ▼
Docker 生产端到端测试
  ▼
权限隔离验收 + 在线问答质量验收 + 并发负载测试
  ▼
生产部署与可观测
  │
  ├─ 健康/就绪状态
  ├─ 延迟、成功率、引用率和 Hit Rate
  └─ 错误、权限拒绝和同步审计
  ▼
收集用户反馈、线上指标和失败样本
  │
  └──────────────────────────→ 进入下一轮需求与验收标准
```

每轮迭代建议执行：

1. 将需求写成可观察的验收项，权限需求必须包含允许与拒绝两个方向。
2. 先更新统一数据模型/API Contract，再实现具体层，避免 Web、Agent 和检索参数漂移。
3. 新功能必须至少有单元测试；跨层能力必须加入生产 E2E。
4. 数据权限变更必须验证候选、证据、答案和引用四处均无越权。
5. 生产构建通过后再更新容器；等待 `/ready` 后开始在线测试。
6. 性能回归同时比较检索耗时、TTFT、总耗时、P95/P99、吞吐、成功率和引用率。
7. 将失败样本保留为后续固定评测集，避免只优化平均指标。

## 10. 后续可持续优化方向

当前项目已具备完整可运行闭环，后续属于规模化和体验优化，不是上线前硬缺口：

- 将进程内 Research Task 升级为 Redis/Celery 或独立 Worker，实现跨容器恢复和水平扩展。
- 将研究状态与证据全部迁移至 PostgreSQL，支持多副本一致性。
- 对最终答案生成接入模型原生 token streaming；当前 SSE 已能立即回传工作进度，并在完成后快速推送文本块。
- 使用 CPU-only Torch 锁定文件重构基础镜像，进一步缩小镜像体积和构建时间。
- 为 Confluence 配置生产凭据后执行真实增删改演练，并接入告警。
- 接入 OCR/视觉大模型 API，并按文档密级决定使用云端 OCR 或本地 Tesseract。

### 10.1 Deep Research 人机协同审批优化计划

#### 第一批实施结果（已完成）

第一批“研究计划审批闭环”已经落地，不再只是设计方案。用户主动选择 Deep Research 并提交问题后，系统只生成研究目标、子任务、知识来源和搜索预算，任务进入 `awaiting_approval`，不会在未批准时调用检索工具或生成证据。消息流中的审批卡允许用户直接修改目标、子任务、来源、总搜索预算和并行度，也可以选择批准并开始、要求重新规划或拒绝任务。

本批新增计划版本与乐观锁：客户端提交 `expected_version`，修改成功后计划版本递增；过期页面提交会收到 409，防止旧计划覆盖新计划或重复启动。每一次修改、批准、重新规划和拒绝都会追加审批记录。审批接口继续使用服务端 JWT 中的用户和租户身份检查所有权，前端不能提交另一个 userId 绕过隔离。

页面刷新后，审批卡通过 Research Job API 恢复当前状态和最新计划，不依赖 Vue 页面内的临时变量。批准后任务在后台执行，卡片轮询研究状态并在完成后展示报告；拒绝后任务进入取消态。旧 `/approve` 入口保留兼容，但内部已经进入统一决策服务。

本批验证结果如下：

| 验证范围 | 结果 |
| --- | --- |
| Research 状态机、计划修改、重规划、拒绝、版本冲突 | 8/8 定向测试通过 |
| Agent 全量自动化测试 | 372/372 通过 |
| 前端 TypeScript 类型检查 | 通过 |
| 前端 ESLint | 0 error；仅保留既有非阻断 warning |
| 前端生产构建与 Docker Web 构建 | 通过 |
| 真实在线 API | 未审批零证据、计划 v1→v2、拒绝、批准后完成并产生 3 条证据均通过 |
| 真实浏览器 E2E | 模式切换、审批卡展示、计划修改、刷新恢复、拒绝分支均通过 |

第一批边界：当前完成的是“执行前计划审批”。Worker 持久化 checkpoint、范围/成本变更审批、证据检查点和最终报告审批属于后续 B/C/D 批次，不能把第一批的页面刷新恢复等同于容器重启后的任务恢复。

#### 第二批实施结果（已完成）

第二批“可恢复执行与范围/成本审批”已经落地。Research Job、事件和 checkpoint 现在写入挂载磁盘上的 `research.sqlite3`，不再只保存在 Python 进程内存中。每完成一批子任务即保存任务状态、证据 ID、预算使用量和计划版本；Agent 启动时扫描 `ready/researching` 任务，把中断时的 `running` 子任务安全还原为 `pending` 并重新调度。处于审批等待态的任务不占用 Worker、检索或 LLM 并发槽。

执行器会按实际任务扣减搜索预算，并对当前批次即将使用的来源和检索次数与已批准范围做差异检查。新增来源或下一批检索将超过已批准预算时，任务在工具调用前进入 `scope_change` 审批，保存 `pending_change`，包括触发原因、新增来源、当前预算、请求预算和剩余子任务。用户可以批准扩展并继续、不扩展而使用现有证据生成，或终止研究；未经批准不会产生超预算调用。

后台启动增加了同进程幂等保护和 `run_generation` 记录；重复点击批准时，计划版本乐观锁与运行任务表共同阻止重复启动。Docker Web 构建增加 pnpm 持久化缓存和更稳健的网络超时配置，依赖下载失败后只补齐缺失包，不再重新下载全部依赖；运行镜像直接调用已安装的迁移程序，容器启动不再联网下载 pnpm。浏览器 E2E 还发现并修复了 BFF 决策白名单遗漏 `continue_with_gaps` 的问题。

第二批验证结果如下：

| 验证范围 | 结果 |
| --- | --- |
| 第二批专项状态机、持久化、预算与审批测试 | 15/15 通过 |
| Agent 全量自动化测试 | 375/375 通过 |
| 前端类型检查、Lint、生产构建 | 类型检查通过；Lint 0 error；生产构建通过 |
| Docker Agent/Web 镜像 | Linux 生产镜像构建并部署成功 |
| 容器重启恢复 | 重启前消费 3 次并等待预算审批；重启后同一 research_id 和 checkpoint 可读取 |
| 恢复后继续执行 | 批准预算 3→6 后完成，累计 6 次检索并生成 6 条证据 |
| 浏览器 E2E | 范围与预算审批卡、预算 Diff 和三种决策均通过；选择不扩展后以 3 条证据完成并取消剩余任务 |

第二批边界：当前恢复调度适用于单 Agent 实例和挂载磁盘 SQLite。多副本部署时应切换为 PostgreSQL 原子领取与 Redis Lease；证据冲突审批、草稿报告审批和章节级重跑属于第三批。

#### 第三批实施结果（已完成）

第三批“证据审查与最终报告审批”已经落地。在线 Deep Research 在完成计划内检索后进入 `evidence_review`，不再直接合成正式报告。系统按子任务计算证据覆盖情况，汇总本地文档和 Web 等来源分布，并支持通过证据元数据中的 `claim_key + claim_value` 识别同一指标的冲突取值。证据卡展示来源、摘要、覆盖缺口和冲突组；用户可排除低质量或不相关证据、接受现有证据、带缺口继续、选择一个或多个子任务补充检索，或终止研究。排除动作会同时从任务证据、报告上下文和最终引用集合中移除对应证据，并立即重算覆盖结果。

证据通过后，Research 状态机进入 `synthesis`，只生成 `draft_report`，正式 `report` 仍为空。草稿进入 `final_report` 审批卡后，用户可以批准最终报告、按章节填写修改意见、选择指定子任务/章节重新检索，或拒绝报告。纯文本修改意见会生成新草稿版本并继续等待批准；局部重跑只把所选任务重置为 `pending`，保留其他已成功任务及其证据，不重复执行整个研究计划。最终批准后才复制草稿为正式报告、记录批准版本并进入 `completed`；导出接口同时检查完成态和批准版本一致性，未经最终批准的草稿无法导出。

Evidence 快照现在随 Research Job 一起写入持久化存储。即使 Agent 容器重启、进程内 EvidenceStore 清空，审批页仍可从 `evidence_payloads` 恢复证据标题、摘要、来源和元数据，不会出现“任务存在但证据卡为空”。每次证据排除、草稿修改、局部重跑和最终批准都进入审批历史或 Research 事件，原有 `tenant_id + user_id` 所有权检查继续作用于审批读取、决策、证据列表和导出接口。

第三批验证结果如下：

| 验证范围 | 结果 |
| --- | --- |
| 第三批定向状态机、证据、报告与 API 测试 | 17/17 通过 |
| Agent 全量自动化测试 | 379/379 通过 |
| 前端 Vue TypeScript 类型检查 | 通过 |
| 证据排除 | 被排除证据不再进入任务证据、草稿正文或导出内容 |
| 冲突检测 | 同一 `claim_key` 的不同 `claim_value` 被聚合为冲突组 |
| 最终导出门禁 | `final_report` 审批前导出返回冲突；批准版本一致后允许导出 |
| 章节级重跑 | 仅所选任务重新进入检索，未选择任务保持成功状态和原证据 |
| 重启恢复 | 新 Application 实例可从 SQLite Job 快照恢复 Evidence 内容 |

第三批边界：当前冲突识别使用结构化 claim 元数据，适合由抽取器或工具明确提供指标名与值的证据；下一步可接入 NLI/LLM Claim Normalization，识别自然语言中语义等价但表述不同的冲突。企业审批角色、创建人与发布人职责分离、审批通知和超时策略属于第四批。

#### 第四批实施结果（已完成）

第四批“企业审批策略”已经落地。权限数据库新增租户级 Research 审批策略和审批人委派表。管理员可分别控制创建人是否允许审批计划、证据和最终报告，也可强制最终报告由另一名人员复核。审批人可按“租户全部部门”或“指定部门”授权，并进一步限制到计划、范围/预算、证据审查、最终报告或全部阶段。授权判断同时匹配租户、任务创建人所属部门、当前审批阶段和审批人身份，跨租户、跨部门或跨阶段授权不会生效。

服务端在每一次审批决策前重新计算资格，不能依赖前端隐藏按钮。启用最终报告双人复核后，创建人直接调用 API 仍会被拒绝，只有指定复核人或租户管理员能够完成发布。审批记录新增操作者部门、角色和授权依据，可区分创建人策略授权、部门委派和管理员授权。新增待审批任务查询与完整审批审计接口，审批人可以只看到自己有权处理的任务；任务创建人没有审批权时仍能查看进度，但不能提交决策。

审批策略支持 60 秒到 30 天的截止时间，以及“继续等待”或“自动取消”两种超时动作。系统绝不支持超时自动批准：继续等待会标记 `approval_overdue`，任务保持暂停；自动取消会进入 `cancelled` 并记录 `approval_timeout` 事件。管理后台新增“研究审批”页，可配置自审、双人复核、超时动作和部门审批人；审批卡展示当前用户是否可审批、无权原因、审批截止时间、超时策略和审批时间线。

第四批验证结果：企业策略专项测试 6/6 通过，覆盖创建人自审拦截、同部门复核、跨部门拒绝、阶段级委派、管理员授权、超时等待、超时取消和授权审计；Agent 全量自动化测试 385/385 通过，前端 TypeScript 类型检查与生产构建通过。

#### 第五批实施结果（已完成）

第五批完成审批生产化与多实例安全。Agent 生命周期启动独立审批超时扫描器，默认每 15 秒检查所有等待审批的任务，因此超时处理不再依赖用户打开审批页。扫描结果沿用“继续等待或取消、绝不自动批准”的租户策略，并写入 Research Event。Web 新增 `/approvals` 审批待办中心，按当前 JWT 身份获取服务端过滤后的可审批任务；侧边栏每 15 秒刷新待办数量，用户可展开任务并直接使用原有审批卡处理。

审批决策新增 `idempotency_key`。前端按 `approval_request_id + decision + plan_version` 生成稳定键，服务端在 Research Job 中保留最近 100 个已处理键；浏览器重复点击、网关重试或响应丢失后再次提交同一决策，只返回已有状态，不重复追加审批记录、不重复增加计划版本，也不重复启动 Worker。重复响应仍执行租户与参与者身份校验，不能借已知幂等键读取其他用户任务。

多实例执行接入 Redis 原子 Lease。每个 Agent 实例使用独立 worker ID，在运行 Research 前通过 `SET NX EX` 领取 `research_id`，执行中周期续租，完成、暂停、失败或取消后以校验 owner 的 Lua 脚本安全释放。多个实例同时执行启动恢复时，只有 Lease 持有者运行工具链，其他实例记录竞争事件并退出，避免重复搜索和重复模型费用。Redis 客户端不可用的本地单机环境会降级为进程内保护；Docker 生产环境通过 `REDIS_URL` 默认启用分布式 Lease。

第五批验证结果：审批生产化与原 Research 状态机专项测试 21/21 通过，覆盖幂等重复提交、页面外超时扫描和双实例竞争；Agent 全量自动化测试 388/388 通过，前端 TypeScript 类型检查通过。

#### 当前问题与优化原则

计划审批、范围/预算审批、证据审查和最终报告审批均已进入在线 Deep Research 默认链路，原先“一口气执行到完成”的问题已经解决。当前待增强重点转为企业级审批策略：指定部门审批人、创建人与发布人职责分离、通知与超时、跨实例原子领取，以及自然语言 Claim 冲突归一化。

优化原则不是在每个子任务后都打断用户，而是在目标、成本、权限或最终交付可能发生明显变化的关键节点设置审批。低风险、计划内且证据充分的步骤应继续自动运行，避免审批疲劳。

#### 目标交互流程

~~~text
用户选择 Deep Research 并提交问题
  -> Agent 生成研究目标、子任务 DAG、来源范围、预算和报告结构
  -> [必须审批 1：研究计划]
       同意：开始执行
       修改后同意：更新计划版本，再开始执行
       要求重做：重新规划并再次等待审批
       拒绝：终止任务
  -> 按已批准计划并行检索与收集证据
  -> 计划内、预算内、权限内：自动继续
  -> 需要新增来源 / 访问互联网 / 超预算 / 大幅重规划
  -> [条件审批 2：范围与成本变更]
       同意扩展 / 限制扩展 / 保持现状生成 / 终止
  -> 完成覆盖率检查
  -> 证据冲突、关键结论证据不足或存在高风险来源
  -> [条件审批 3：证据检查点]
       继续补证 / 排除来源 / 接受不确定性 / 终止
  -> 生成带引用的报告草稿并执行完整性校验
  -> [必须审批 4：最终报告]
       接受并完成 / 提出修改意见 / 重新研究指定章节 / 放弃
  -> 完成态报告允许导出，保存全量审批审计
~~~

#### 四类审批节点

| 审批节点 | 是否默认启用 | 用户看到的内容 | 可执行决策 |
| --- | --- | --- | --- |
| 研究计划审批 | 必须 | 研究目标、子任务、依赖关系、知识源、预计搜索次数、报告目录 | 同意、编辑后同意、重新规划、拒绝 |
| 范围与成本变更 | 条件触发 | 新增来源、联网原因、预算变化、预计新增耗时、触发原因 | 同意扩展、限制范围、按现有证据继续、终止 |
| 证据检查点 | 风险触发 | 各子任务覆盖率、来源分布、冲突证据、缺失事实、低可信来源 | 补充检索、排除证据、接受不确定性、终止 |
| 最终报告审批 | 必须 | 报告草稿、结论、引用、未解决问题、质量检查结果 | 接受、修改报告、重跑章节、拒绝 |

范围审批建议在以下条件之一满足时触发：首次启用互联网或外部平台；新增未在计划中批准的数据源；预计搜索次数超过批准预算；Replan 改变关键目标或新增关键子任务；预计成本或耗时超过用户设置阈值。证据审批建议在关键任务无证据、来源相互冲突、引用覆盖率未达门槛、只命中单一来源或使用低可信网页时触发。

#### 状态机与数据模型

保留兼容的 `AWAITING_APPROVAL` 总状态，在 Job 中新增结构化字段，而不是为每个审批点无限增加状态枚举：

- `approval_stage`：`plan`、`scope_change`、`evidence_review`、`final_report`；
- `approval_request_id`：当前待处理审批的唯一 ID；
- `approval_policy`：审批策略、风险阈值、超时策略、是否允许创建人自审；
- `approved_plan_version`：最后获批的计划版本；
- `budget` / `budget_used`：搜索次数、外部调用次数、预计成本和最长运行时间；
- `pending_change`：Agent 请求批准的计划差异、来源变化和理由；
- `draft_report`：待审批报告，不与正式 `report` 混用；
- `approval_history`：只追加的审批记录，生产环境落 PostgreSQL 独立表。

新增 `ResearchApproval`：包含审批 ID、research_id、stage、requester、approver、decision、comment、proposed_patch、before_version、after_version、created_at、decided_at 和 trace_id。审批写入采用乐观锁，客户端必须提交 `expected_version`；旧页面或重复点击返回 409，避免同一个计划被两次审批后重复启动。相同 `Idempotency-Key` 只生效一次。

#### 后端改造

1. 将 `ResearchApplication.run()` 改造成可恢复状态机，每个审批门调用统一 `request_approval()`，保存 checkpoint 后退出 Worker，不占用线程、LLM 并发槽或用户并发租约。
2. 把“审批”和“启动”解耦：审批接口只记录决策并推进状态；队列调度器根据新状态恢复任务，不能在 HTTP 请求线程中直接跑完整 Research。
3. 支持计划补丁：用户可以编辑 objective、task question、依赖关系、source_scope、max_searches、并发度和报告章节；服务端重新执行 DAG、预算和权限校验。
4. 增加范围变更检测器，对比 `approved_plan_version` 与新计划，只有新增来源、预算或关键目标变化时才暂停。
5. Coverage Check 输出结构化缺口与冲突，不只返回通过/失败；风险策略决定自动补检索还是请求用户决策。
6. 报告先写入 `draft_report`，只有最终审批通过后状态才进入 `COMPLETED`，导出接口仍只允许已完成版本。
7. 超时默认保持等待或取消，绝不能自动视为同意；用户可稍后从 Research 列表恢复处理。

建议 API：

| 方法 | 接口 | 作用 |
| --- | --- | --- |
| GET | `/api/research/jobs/{id}/approval` | 获取当前审批卡片、版本、原因和可选动作 |
| POST | `/api/research/jobs/{id}/approval/decisions` | 提交 approve、revise、replan、reject 或 continue_with_gaps |
| PATCH | `/api/research/jobs/{id}/plan` | 在计划审批期间修改计划，必须携带 expected_version |
| GET | `/api/research/jobs/{id}/approvals` | 查询该任务完整审批审计 |
| POST | `/api/research/jobs/{id}/resume` | 审批通过后由调度层幂等恢复任务 |

现有 `/approve` 可保留一个版本作为兼容入口，但内部必须转到统一 decision service，之后再标记废弃。`/api/chat` 的 Deep Research 分支不再同步等待报告，而是返回 `research_id`、当前状态和审批卡片事件。

#### 前端交互

1. 用户开启 Deep Research 后可选择“交互审批（推荐）”或“自动执行”；企业策略可以强制交互审批，使前端不能绕过。
2. 消息流中显示研究时间线：规划中、等待计划审批、研究中、等待范围审批、证据检查、等待报告审批、已完成。
3. 计划审批卡支持直接编辑子任务、拖动顺序、启停任务、调整来源和搜索预算，并展示预计耗时与外部调用提示。
4. 范围审批卡必须显示“为什么要扩大范围”和变更前后差异，不能只给一个模糊的继续按钮。
5. 证据审批卡展示来源、摘要、权限类别、冲突组和覆盖缺口；排除证据后立即重算覆盖率。
6. 报告审批支持章节级修改意见，用户可只重跑指定章节，已接受章节和证据不重复执行。
7. 刷新、重新登录或切换设备后，根据 Research Job 状态恢复同一审批卡，不依赖页面内临时状态。

#### 权限与审计

- 所有审批仍绑定 `tenant_id + research_id`，越权查询返回 404；不能信任前端提交的 userId。
- 普通个人研究默认由创建人审批；部门或全员报告可配置 `research:approve` 权限、指定部门审批人或管理员审批。
- 高风险场景支持职责分离：创建人不能审批最终发布，必须由另一个具备权限的用户确认。
- 计划编辑、来源扩展、证据排除、报告修改和审批决策全部写入不可覆盖的事件审计，记录操作者、前后版本、时间和 trace_id，但不在普通日志中写入敏感全文。
- 审批通过不扩大文档 ACL。后续检索仍按执行用户或指定服务主体重新计算白名单；审批人能看审批摘要不代表能读取其无权访问的原文。

#### 实施顺序与验收标准

| 实施批次 | 开发内容 | 完成标准 |
| --- | --- | --- |
| A：计划审批闭环（已完成） | 修复两个 `require_approval=false` 入口；审批数据模型、计划读取/修改/同意/拒绝 API；前端计划卡 | 未审批不产生检索调用；修改后按新计划运行；刷新后审批状态可恢复；372/372 全量测试通过 |
| B：可恢复执行与范围审批（已完成） | 挂载磁盘 checkpoint/resume、统一审批决策、预算计量、范围 Diff、幂等与乐观锁 | 审批等待时不占并发；容器重启状态可恢复；新增来源或超预算必停；375/375 全量测试通过 |
| C：证据与报告审批（已完成） | 覆盖缺口、冲突组、证据排除、草稿报告、章节重跑、最终确认、Evidence 持久快照 | 未最终批准不能导出；章节重跑不重复全部任务；重启后证据可恢复；379/379 全量测试通过 |
| D：企业审批策略（已完成） | 租户策略、部门/阶段审批人、最终报告职责分离、待办、超时、管理配置和授权审计 | 用户/部门/租户隔离通过；服务端不可绕过；超时不自动批准；385/385 全量测试通过 |

必须增加以下测试：状态机单元测试、每种决策分支、计划版本冲突、重复提交幂等、进程重启后恢复、审批期间零 LLM 调用、超时不自动批准、用户 A/B 越权、审批人无文档权限时不泄露证据、章节重跑、最终导出门禁，以及完整浏览器 E2E。

量化验收指标建议为：审批状态恢复成功率 100%；重复审批导致的重复 Job 数为 0；未审批外部调用数为 0；越权审批拦截率 100%；审批等待期间 Worker/LLM 槽占用为 0；计划修改命中执行率 100%；最终报告审批与导出版本一致率 100%。同时记录计划审批耗时、范围审批触发率、用户修改率、驳回率、平均暂停次数和每份报告外部调用预算，后续据此调整审批粒度，防止流程过重。
- 建立人工标注黄金集，持续测量事实准确率、引用正确率、拒答正确率和权限泄漏率。
- 将在线指标接入 Prometheus/Grafana，并按租户、模型和检索路径设定 SLO。

## 11. 完成度结论

项目已经从“可演示问答”升级为“具备企业权限特色的可生产全栈研究系统”：前端、Agent、工具检索、数据处理、持久化、权限、附件、Confluence/飞书增量连接器、研究任务、导出、生产部署和测试入口均已落地。当前需要用户提供的只有真实外部系统凭据；其余功能可以在现有 Docker 环境中直接运行和复验。

## 12. 模块级详细目录

本节按运行职责列出主要模块。测试、缓存、生成物和第三方运行数据不作为业务模块重复说明。

### 12.1 Web 客户端模块

| 模块 | 职责 | 输入 | 输出/副作用 |
| --- | --- | --- | --- |
| `src/pages/index.vue` | 首页和新会话入口 | 用户问题、模式选择 | 创建会话并跳转 Chat |
| `src/pages/chat/[id].vue` | 主问答工作台 | 消息、Chat/Research 模式、附件、可见范围 | 流式消息、研究状态、上传请求 |
| `src/pages/admin/index.vue` | 权限管理后台 | 管理员操作 | 用户、部门、文档 ACL CRUD |
| `src/pages/topics/index.vue` | 主题空间管理 | 主题信息 | 主题知识空间和对话组织 |
| `src/pages/favorites/index.vue` | 收藏管理 | 收藏记录 | 收藏问答展示与维护 |
| `components/chat/MessageContent.vue` | 回答正文渲染 | UI Message parts | Markdown、引用标记、工具结果 |
| `components/chat/CiteMark.vue` | 行内引用 | 引用序号 | 可点击证据标记 |
| `components/chat/tool/Sources.vue` | 来源面板 | ChunkCitation 数组 | 文档级去重来源列表 |
| `components/chat/TopicDocumentPool.vue` | 主题证据池 | 主题文档 | 召回次数、片段、移除操作 |
| `components/chat/WeightModeSelect.vue` | 主题权重策略 | auto 等模式 | 影响 Agent 检索上下文 |
| `composables/useBffChat.ts` | 问答传输封装 | 消息和请求体 | BFF 流消费、错误状态 |
| `composables/useCsrf.ts` | CSRF Token 管理 | Cookie | 写操作请求头 |
| `composables/usePerformanceObserver.ts` | 前端性能观测 | 浏览器 Performance API | 页面/交互指标 |

### 12.2 Web 服务端/BFF 模块

| 模块 | 详细说明 |
| --- | --- |
| `server/routes/api/chats/[id].post.ts` | 验证会话所有权，组装主题上下文；普通模式调用 Agent 问答；Research 模式创建异步任务并持续推送状态；转换引用格式；更新主题文档池；保存最终消息。 |
| `server/routes/api/documents/upload.post.ts` | 读取 multipart 文件，保留文件名和类型，通过受信任 JWT 桥接转发至 Agent。 |
| `server/routes/api/agent-admin.*` | 管理后台到 Agent 权限接口的 BFF 边界。 |
| `server/routes/api/agent-status.get.ts` | 聚合 Agent 健康、就绪和工具状态。 |
| `server/routes/api/topics/**` | 主题 CRUD、对话归属、文档池和主题总结。 |
| `server/database/schema.ts` | 会话、消息、主题、主题文档等 SQLite/Drizzle 模型。 |
| `server/middleware/csrf.ts` | 对状态变更请求执行双提交 Token 校验。 |
| `server/utils/agentClient.ts` | 生成短期 Agent JWT，注入 user、tenant、roles、permissions。浏览器不直接持有 Agent 密钥。 |
| `server/utils/session.ts` | 用户会话 Cookie 和身份解析。 |
| `server/utils/metrics.ts` | AI 调用耗时和服务指标聚合。 |
| `server/utils/topicStorage.ts` | 将主题元数据、Soul 内容和文档证据同步到磁盘目录。 |

### 12.3 Agent API 与核心编排模块

| 模块 | 详细说明 |
| --- | --- |
| `agent/app.py` | FastAPI 装配点；注册中间件和路由，启动时预热检索模型，暴露 health/ready。 |
| `agent/agent.py` | 问答门面；创建 trace、调用 Orchestrator、映射响应、标题处理、引用验证、写入会话记忆和 LLM 指标。 |
| `orchestration/orchestrator.py` | 联结查询理解、检索策略、运行时和引用检查，是业务编排边界。 |
| `runtime/runner.py` | Agent 循环状态机；控制最大迭代、工具调用、证据门、纠错检索、答案生成和停止原因。 |
| `query/*` | 意图分类、澄清、查询准备、查询计划和子问题路由；把自然语言转成可验证执行计划。 |
| `evidence/*` | 证据对象、存储、覆盖判断和引用一致性，避免答案脱离检索材料。 |
| `llm/llm_client.py` | OpenAI-compatible 请求；统一模型、温度、超时和瞬时故障指数退避。 |
| `memory/*` | 会话消息、摘要和持久化记忆，为连续追问提供上下文。 |
| `api/chat_routes.py` | 同步问答、SSE 进度、历史、记忆清理和工具目录。 |
| `api/document_routes.py` | 文件大小/类型/可见范围校验；阻止普通用户给他人或其他部门授权。 |
| `service/document_ingestion.py` | 解析、结构化切片、Embedding、Document Store、Milvus、BM25 和 ACL 的统一附件入库链路。 |
| `toolset/tool_layer/business_tools.py` | 七个领域工具：授权文档读取、表格检索、安全计算、证据比较、用户记忆召回、公开网络研究和可审批报告草稿。 |
| `toolset/tool_layer/registry.py` | 统一注册八个生产工具并生成 OpenAI Function Calling Schema；Agent 只读取注册表，不维护第二份映射。 |

### 12.4 Deep Research 模块

| 模块 | 详细说明 |
| --- | --- |
| `research/schemas.py` | ResearchRequest、Plan、Task、Job、Event 和状态枚举。 |
| `research/planner.py` | 将研究目标拆为带依赖、来源范围和验收条件的任务。 |
| `research/scheduler.py` | 根据 DAG 依赖选择可运行任务并控制并行度。 |
| `research/store.py` | 研究任务、事件和检查点存取。 |
| `research/application.py` | 创建、审批、后台启动、执行、取消、失败恢复边界、证据聚合和报告合成。 |
| `research/exporter.py` | 对已完成且重新校验所有权的任务导出 Markdown、JSON、DOCX、PDF。 |
| `api/research_routes.py` | Job CRUD、事件游标/SSE、证据读取、取消和导出接口；非管理员仅能访问本人同租户任务。 |
| `webresearch/*` | 外部网页搜索与抓取适配，在 Research 来源范围允许时生成标准 Evidence。 |

### 12.5 权限、安全和审计模块

| 模块 | 详细说明 |
| --- | --- |
| `authn/*` | 验证 JWT 签名、issuer、audience、有效期和声明。 |
| `authz/context.py` | 使用请求级 ContextVar 保存 user、tenant、roles、permissions。 |
| `authz/store.py` | 用户、部门、文档和 ACL 数据；计算允许文档集合；数据库错误时 fail closed；删除来源文档时同步删除 ACL。 |
| `api/admin_routes.py` | 管理员用户/部门/ACL API，普通用户返回 403。 |
| `toolset/tool_layer/search_tool.py` | 将 AccessContext 转为 `doc_ids_filter`，并在所有检索路径实施过滤。 |
| `observability/*` | trace_id、结构化日志、阶段耗时和失败原因。 |

### 12.6 工具与检索模块

| 模块 | 详细说明 |
| --- | --- |
| `tool_layer/base_tool.py` | 工具统一接口和元数据契约。 |
| `tool_layer/registry.py` | 工具注册、查找和公开列表。 |
| `tool_layer/search_tool.py` | BM25/Vector/Hybrid 统一入口、权限过滤、检索日志和回退。 |
| `retrieval/english_analyzer.py` | BM25 规范化与分词。 |
| `retrieval/bm25_index.py` | 从 Document chunks 构建、保存和查询词法索引。 |
| `retrieval/query_rewriter.py` | 可选查询变体，提高召回。 |
| `retrieval/query_router.py` | 根据意图选择检索路径。 |
| `retrieval/fusion.py` | 多路候选融合和去重。 |
| `retrieval/reranker.py` | 可选重排并保护原查询高价值结果。 |
| `retrieval/orchestrator.py` | 查询改写、并行召回、融合、重排和回退的检索级编排。 |

### 12.7 数据处理模块

| 模块 | 详细说明 |
| --- | --- |
| `models/document.py` | Document IR、ContentBlock、Chunk、TableIR、CellIR；统一文档、表格和证据溯源语义。 |
| `parsers/registry.py` | 按扩展名选择解析器，并兼容单文档和附件多文档输出。 |
| `parsers/pdf_parser.py` | PyMuPDF 文本/标题/表格/页码/坐标提取；可选 OCR 回退。 |
| `parsers/docx_parser.py` | Word 段落、标题、表格结构提取。 |
| `parsers/doc_parser.py` | 旧版 Word 兼容解析。 |
| `parsers/pptx_parser.py` | 幻灯片文本和表格提取。 |
| `parsers/xlsx_parser.py` | 多工作表、表头、单元格、公式值/公式文本和来源地址。 |
| `parsers/csv_parser.py` | CSV 表格结构提取。 |
| `parsers/html_parser.py` | HTML 正文和 Confluence 附件解析。 |
| `parsers/text_parser.py` | TXT、Markdown、JSON 结构解析。 |
| `pipeline/chunker.py` | 根据 ContentBlock 保留结构地切片，并生成稳定 chunk_id。 |
| `pipeline/embedder.py` | BGE 模型延迟加载、批量编码和维度检查。 |
| `pipeline/structured_quality.py` | 表格空值、参差行、空表头和单元格溯源质量评分。 |
| `pipeline/process.py` | 本地文件完整处理入口。 |

### 12.8 外部知识平台连接器

| 模块 | 详细说明 |
| --- | --- |
| `confluence_pull.py` | Confluence Cloud Basic Auth，分页页面读取，HTML Stream 直连解析和附件处理。 |
| `confluence_sync.py` | 页面版本增量、空间锁、删除传播、状态文件和最近 100 次审计。 |
| `feishu_sync.py` | tenant_access_token 缓存、Wiki 递归、Docx Block 渲染、revision 增量、删除传播、ACL 和审计。 |
| `deploy/confluence_sync.ps1` | Confluence 单次或周期运行入口。 |
| `deploy/feishu_sync.ps1` | 飞书单次或周期运行入口。 |

### 12.9 持久化与部署模块

| 模块 | 详细说明 |
| --- | --- |
| `storage/document_store.py` | Document JSON 保存、读取、枚举和删除。 |
| `storage/milvus_store.py` | Collection 初始化、向量插入、带 ACL 表达式查询、按 doc_id 删除。 |
| `deploy/docker-compose.production.yml` | Agent、Web、PostgreSQL、Redis 生产编排和健康检查。 |
| `data-persistence/docker-compose.yml` | Milvus、etcd、MinIO 向量基础设施。 |
| `deploy/Dockerfile` | 标准 Agent 全量镜像。 |
| `deploy/Dockerfile.incremental` | 基于已验证运行时快速注入新增代码，减少大模型依赖重复下载。 |
| `web/Dockerfile` | Web 构建与 Node 生产运行时。 |
| `deploy/production_e2e_eval.py` | 健康、Web、认证、ACL、上传、Research、导出和真实问答综合验收。 |
| `deploy/online_load_test.py` | 多并发真实问答性能、成功率和延迟分位统计。 |

## 13. 开发迭代流程记录

| 阶段 | 主要目标 | 完成内容 | 验收证据 |
| --- | --- | --- | --- |
| 阶段 1：基础 Agent | 建立可运行问答闭环 | API Contract、查询计划、Agent 循环、工具注册、答案响应 | Agent 单元/集成测试 |
| 阶段 2：检索增强 | 从简单搜索升级为多路径 RAG | BM25、向量、混合融合、查询路由、改写、重排、回退 | 三种检索在线问答 |
| 阶段 3：证据与质量 | 控制幻觉和引用错配 | Evidence Gate、覆盖检查、引用校验、完整性检查、trace | 引用与证据测试 |
| 阶段 4：生产替换 | 替换内存型基础设施 | PostgreSQL、Redis、Milvus、etcd、MinIO、Docker Compose | `/health`、`/ready` |
| 阶段 5：权限特色 | 建立企业隔离能力 | JWT 身份透传、用户/部门/ACL 后台、检索白名单、fail closed | 用户 A/B 隔离验收 |
| 阶段 6：结构化数据 | 提升表格和复杂文档能力 | Document IR、TableIR、CellIR、公式、页码、坐标、质量分 | 数据层解析测试 |
| 阶段 7：Research | 用户主动选择深度研究 | Job、DAG、事件、取消、证据、MD/JSON/DOCX/PDF 导出 | Research 定向测试和 E2E |
| 阶段 8：全栈体验 | 前端与 Agent 生产联调 | Chat/Research 模式、实时状态、引用、管理后台、附件可见范围 | typecheck/lint/build |
| 阶段 9：附件联合检索 | 统一临时附件和企业知识库 | multipart 上传、解析、切片、向量/BM25、ACL | 生产附件验收 |
| 阶段 10：外部平台 | 建立持续知识更新 | Confluence 增量和删除传播；飞书 Wiki/Docx 增量、ACL 和审计 | 飞书数据层 9/9；现场凭据待配置 |
| 阶段 11：性能与验收 | 形成可重复上线门禁 | 综合 E2E、10/50/100 并发、HTML/JSON 报告、LLM 重试、标题优化 | 314/314；160/160 并发 |
| 阶段 12：统一自动化评测与回测 | 建立可版本化质量/性能退化门禁 | 8 条黄金集、阶段耗时、临时评测 ACL、稳定基线、模型降级与失败归因 | smoke 5/5；full 8/8；Agent 343/343；P95 65.93 秒 |
| 阶段 13：并发与尾延迟优化 | 控制外部模型长尾并提升并发吞吐 | 本地高精度意图、确定性比较拆分、LLM 并发门限、请求合并、快速答案路由、SSE 性能观测、契约完整性修复 | full 8/8；Agent 350/350；10 并发 P95 22.88 秒；release gate 通过 |
| 阶段 14：分布式流量治理与持续性能门禁 | 防止单用户、单租户或上游模型故障拖垮服务 | Redis 原子限流、用户并发租约、LLM 熔断、断流释放、独立用户负载基线、CI/一键质量门禁 | Agent 365/365；治理验收 3 接受/1 拒绝；10 用户 10/10；P95 29.46 秒；性能门禁通过 |
| 阶段 15：Deep Research 计划审批闭环 | 防止复杂研究在目标、来源和预算未确认时直接执行 | 计划审批状态机、计划版本、乐观锁、审计记录、编辑/批准/重规划/拒绝 API、消息流审批卡、刷新恢复 | Agent 372/372；定向 8/8；未审批零证据；浏览器端 v1→v2 与刷新恢复通过 |
| 阶段 16：Deep Research 可恢复执行与范围审批 | 防止容器重启丢任务及 Agent 未经同意扩大来源或超预算 | SQLite 持久 checkpoint、启动恢复、预算计量、范围 Diff、条件审批、继续现有证据、Docker pnpm 缓存 | Agent 375/375；专项 15/15；重启后 3→6 次检索恢复完成并产生 6 条证据 |
| 阶段 17：Deep Research 证据与报告审批 | 防止冲突或低质量证据未经确认进入报告，并阻止未批准草稿导出 | 证据覆盖/来源/冲突摘要、证据排除、持久 Evidence 快照、草稿版本、章节反馈、局部重跑、最终批准与导出门禁 | Agent 379/379；定向 17/17；前端类型检查通过；局部重跑与重启恢复测试通过 |
| 阶段 18：Deep Research 企业审批策略 | 解决创建人自审、跨部门越权和审批超时缺少治理的问题 | 租户审批策略、部门/阶段委派、最终双人复核、待办与审计 API、超时等待/取消、管理后台和审批时间线 | Agent 385/385；企业策略专项 6/6；服务端绕过测试、前端类型检查通过 |
| 阶段 19：审批生产化与多实例安全 | 防止审批超时依赖页面访问、重复决策和多副本重复执行 | 后台超时扫描、审批待办中心、侧边栏未读数、决策幂等键、Redis 原子 Lease/续租/安全释放和单机降级 | Agent 388/388；专项 21/21；双实例仅一次执行；前端类型检查通过 |

每次后续变更建议追加一行记录，至少包含日期、需求、涉及模块、数据迁移、测试结果、部署版本和回滚方式。不要仅记录“已开发”，应记录可复现的报告路径或测试命令。

## 14. Confluence 与飞书扩展接入说明

### 14.1 统一连接器生命周期

```text
平台认证
  │  Confluence API Token / 飞书 tenant_access_token
  ▼
枚举目标空间、目录或节点
  │
  ├─ 读取远端 ID、版本号/revision、更新时间和权限
  └─ 与本地同步状态进行比较
  │
  ├─ 节点没有变化
  │    └─ 保留原 doc_id 和索引，不重复写入
  │
  ├─ 节点新增或发生变化
  │    └─ 获取正文、附件或 Blocks
  │         ▼
  │       转换统一 Document IR
  │         ▼
  │       结构切片与 Embedding
  │         ▼
  │       写入 Document Store、Milvus 和 BM25
  │         ▼
  │       写入或更新 tenant/user/department ACL
  │
  └─ 本地状态中存在，但远端节点已经删除
       └─ 删除 Document Store、向量分块和 ACL
            ▼
          重建或更新 BM25

全部分支最终执行：保存同步游标、状态、耗时、成功/失败和删除审计。
失败任务保留状态供下次重试；同一空间使用同步锁避免并发重复写入。
```

连接器必须遵循四个不变量：远端资源使用稳定 `doc_id`；变更可幂等覆盖；删除必须传播到全部索引和 ACL；任何未支持类型必须进入审计，不得伪装成功。

### 14.2 Confluence

- 认证：邮箱 + Atlassian API Token。
- 范围：指定 Space Key 的页面和支持的附件。
- 增量键：页面版本号。
- 内容入口：页面 `body.view` HTML，通过 HtmlParser 直接形成 Document，不保存中间 HTML。
- 删除：状态中存在但远端页面集合消失时，删除对应全部 doc_ids。
- 权限映射：通过 `CONFLUENCE_TENANT_ID`、`CONFLUENCE_VISIBILITY`、`CONFLUENCE_SUBJECT_IDS` 写入项目 ACL。
- 配置：`data-pipeline/.confluence.env`。
- 运行：`deploy/confluence_sync.ps1`。
- 可扩展：将 Confluence 页面限制同步为本项目部门/用户 ACL；接入 Webhook 降低轮询延迟；同步评论和白板等新资源类型。

### 14.3 飞书

- 认证：企业自建应用 App ID/App Secret 换取 `tenant_access_token`，到期前自动刷新。
- 范围：指定 Wiki `space_id`，应用还必须成为目标知识库成员。
- 增量键：新版文档 `revision_id`。
- 内容入口：Docx Blocks，恢复标题、段落、列表、公式文本和表格单元格。
- 权限映射：`all/users/departments` 写入当前项目 ACL，并受 `FEISHU_TENANT_ID` 限制。
- 删除：远端节点消失时删除 Document Store、Milvus 和 ACL，再重建 BM25。
- 审计：非 `docx` 节点写入 `unsupported_nodes`，便于后续扩展电子表格、多维表格和文件附件。
- 配置与现场验收详见本总文档“3.6.5 飞书知识库接入”。
- 可扩展：Sheets API 转 TableIR、Bitable 记录转行级证据、Drive 附件下载、飞书事件订阅、飞书成员/部门到本项目 ACL 的自动映射。

### 14.4 外部平台现场验收标准

1. 首次同步能发现预期节点数并产生文档、分块和 ACL。
2. 修改一篇文档后，下一轮仅该节点进入 changed 集合。
3. 删除一篇测试文档后，Milvus、Document Store、BM25 和 ACL 均不可再检索。
4. 未授权用户无法在候选、回答和引用中看到同步文档。
5. 平台 API 429、超时和权限失败均有明确状态审计。
6. 再次执行无变化同步不产生重复向量。

## 15. OCR/视觉模型扩展设计

OCR 不应强制绑定 Tesseract。推荐形成策略路由：

```text
PDF 或图片进入解析流程
  │
  ▼
检测是否存在质量足够的文本层
  │
  ├─ 是
  │    └─ 使用本地结构提取
  │         ├─ 正文
  │         ├─ 页码与坐标
  │         └─ 表格、行列与单元格
  │
  └─ 否
       ▼
     检查文档密级、租户策略和数据出境规则
       │
       ├─ 允许调用外部服务
       │    └─ OCR/视觉大模型 API
       │         ├─ 成功：返回结构化识别结果
       │         └─ 失败/超时：转入本地 OCR 回退
       │
       └─ 敏感、受限或禁止外发
            └─ 本地 Tesseract 或私有视觉模型
                         │
                         ▼
所有路径统一输出 Document / Table / Cell IR
  │
  └─ 保留页码、坐标、置信度、模型、耗时和调用审计
```

建议配置契约：

```env
OCR_PROVIDER=vision_api
OCR_API_BASE=https://your-ocr-provider/v1
OCR_API_KEY=replace_me
OCR_MODEL=your-vision-model
OCR_TIMEOUT=120
OCR_MAX_PAGES=100
OCR_FALLBACK=tesseract
```

实现时必须保留页码、表格、单元格、坐标、置信度、模型名称、耗时和调用审计；不得在普通日志中记录原始敏感内容。`confidential/restricted` 文档应默认禁止发送外部 OCR，除非租户策略明确允许。

## 16. 核心流程逐步详解

### 16.1 系统启动与就绪

1. Compose 创建网络与 Volume，先启动 PostgreSQL、Redis；Milvus 体系由 etcd、MinIO 和 Milvus 组成。
2. 基础服务通过 healthcheck 后启动 Agent，载入环境变量、认证中间件、权限上下文和全部 API Router。
3. Agent 预加载 BGE Embedding 模型并执行最小检索，避免首位用户承担完整冷启动。
4. `/health` 表示进程存活；`/ready` 只有在检索和意图组件可服务时才返回 ready。
5. Web 等待 Agent healthy，执行 Drizzle migration，启动 Nitro BFF 和 Vue 静态资源服务。
6. Docker 持续探测 Agent/Web；进程退出后按 `unless-stopped` 策略恢复。

失败时，服务停留在未就绪状态而不是接收业务流量；模型缓存、数据库连接和检索初始化错误进入容器日志。

### 16.2 身份认证与权限上下文

1. 浏览器通过受保护 Cookie 维持 Web 会话，不能在请求体中声明可信角色。
2. 写请求经过 CSRF 双提交 Token 校验。
3. BFF 根据服务端会话签发短期 JWT，写入 user、tenant、roles、permissions、issuer、audience 和有效期。
4. Agent 验证签名和声明；缺失、伪造或过期 Token 返回 401。
5. 身份写入请求级 AccessContext，问答、上传、管理、Research 和导出都从该上下文取身份。
6. 管理接口检查 admin；普通用户返回 403。Research 越权读取返回 404，避免泄露任务是否存在。

### 16.3 普通在线问答

1. 用户输入问题并选择普通 Chat，前端附带 model、sessionId 和 topicId。
2. BFF 验证会话所有权，读取 Topic Soul、权重策略、主题文档池和连续无新文档计数。
3. Agent 创建 trace_id，执行意图识别、追问判断和澄清门。
4. Query Preparation 生成原始问题、子目标、检索模式和 top_k。
5. IntentPolicy 根据意图生成候选工具、最大调用次数、检索策略、证据策略和回答样式。
6. Runner 进入有迭代上限的 Agent 循环，模型只能从候选集合选择八工具中的适用项。
7. `search_documents/get_document/search_tables` 只返回当前身份允许的知识；`recall_memory` 只读取当前 tenant/user 命名空间。
8. ToolExecutor 验证 JSON Schema、超时和返回结构，并把文档、表格和网络结果统一转换为 Evidence。
9. Evidence Gate 检查分数、来源、去重和问题覆盖；证据不足时纠错检索或拒答。
10. 证据通过后隐藏检索工具，只允许一次安全计算、证据比较或报告草稿后处理，然后强制生成答案。
11. 根据问题复杂度选择 fast/complex 答案路径，只把合格证据和校验后的工具结果交给 LLM。
12. Completeness 和 Citation Checker 检查关键内容及 `[N]` 与 Evidence 的对应关系。
13. BFF 将 `[N]` 转成可交互引用组件，保存消息、工具轨迹并更新主题证据池。
14. 前端展示答案、引用、来源、Hit Rate 和操作按钮。

LLM 的连接错误、429 和 5xx 会指数退避；工具和检索错误映射为标准状态，不把异常文本冒充答案。

### 16.4 检索与权限隔离

1. SearchTool 从 AccessContext 读取 user/tenant，不信任模型生成的 userId。
2. PermissionStore 联结同租户文档和 `all/user/department` ACL，生成允许 doc_ids。
3. Milvus 查询注入 `doc_id in [...]`；BM25 候选执行同一白名单过滤。
4. Hybrid 分别召回词法与向量候选，再做去重、融合和可选重排；权限过滤发生在候选进入 Agent 之前。
5. 每条结果保留 doc_id、chunk_id、score、source_url 和片段。
6. ACL 数据库异常时 fail closed，返回空集合而不是放行。

因此未授权 chunk 不会进入 Evidence 或 LLM Prompt，也不会出现在回答引用和主题文档池。

### 16.5 Deep Research

1. 用户主动开启模式，BFF 创建 Research Job；Agent 以当前身份覆盖请求中的 user/tenant。
2. Planner 拆分子任务，记录依赖、来源、搜索预算和验收条件；Validator 检查 DAG。
3. 无审批任务进入 READY，并由后台 asyncio Task 启动；创建接口立即返回 research_id。
4. Scheduler 只调度依赖已满足的任务，并控制最大并行度。
5. 本地 Worker 调用权限化混合检索，互联网 Worker 调用 WebResearchClient；它们与八工具复用同一检索、网络安全和 Evidence 契约，但由 Research 状态机直接调度，不由 LLM 任意选工具。
6. 每个阶段产生 plan/job/task 事件，BFF 持续向前端发送 Research 状态。
7. 任务完成后先进行证据审查，再由 Report Builder 形成可追溯草稿；最终批准前不能正式导出。
8. 关键任务无证据时失败或等待用户决定带缺口继续；用户可取消，普通用户只能访问本人同租户任务。

### 16.6 报告生成与导出

1. 导出前重新校验 Job 所有权和 COMPLETED 状态。
2. Markdown 保留原始可编辑结构；JSON 用于系统集成；DOCX 用于办公交付；PDF 用于固定版式归档。
3. 未完成返回 409，不支持格式返回 400，越权返回 404。
4. 下载响应带正确媒体类型、文件名和 `nosniff`。
5. 后续可加入公司模板、封面、目录、水印、版本号和导出时二次 ACL 校验。

### 16.7 附件上传与联合检索

1. 用户选择附件以及仅自己、本部门或全员可见。
2. BFF 以 multipart 转发，Agent 限制 25MB 并校验扩展名。
3. 普通用户不能给其他用户或其他部门授权；管理员可以配置更广范围。
4. Parser 输出 Document IR；Chunker 保留章节/表格结构；Embedder 生成向量。
5. Document Store、Milvus、BM25 和 ACL 全部完成后才返回 doc_id 与 chunk_count。
6. 后续提问时附件与企业知识库进入同一 SearchTool，并继续按当前用户权限过滤。

### 16.8 结构化文档与表格

1. Registry 根据 PDF、DOCX、DOC、PPTX、XLSX、CSV、HTML、TXT、MD、JSON 选择解析器。
2. Parser 生成有序 ContentBlock，不仅保留扁平文本。
3. Excel 同时读取公式结果和原公式；CellIR 保存 sheet、cell range、行列键、原值和来源。
4. PDF 保存 page number、表格 bbox，并按字号/粗体推断标题和过滤页眉页脚。
5. Structured Quality 检查空表、行列不齐、空表头和缺失溯源，输出质量分与 warnings。
6. 扫描件按策略走 OCR/视觉模型 API 或本地 OCR，最终仍转换为同一 IR。
7. 结构化切片进入向量和词法索引，使表格结论可追溯到页、表和单元格。

### 16.9 Confluence 同步

1. 读取站点、邮箱、API Token、租户和项目 ACL 映射。
2. 分页列出 Space 页面并比较版本状态：新增、变化、未变化、删除。
3. 仅拉取新增/变化页面的 HTML、更新时间、来源链接和附件。
4. HtmlParser 直接将 HTML 转 Document；主页面和附件分别入库并保留父页面关系。
5. 执行切片、Embedding、Document Store、Milvus、BM25 和 ACL 写入。
6. 删除页面时从历史状态取得全部 doc_ids，同步删除向量、JSON 和 ACL。
7. 使用空间锁防止并发，原子保存本轮结果和最近 100 次审计。

### 16.10 飞书同步

1. 使用企业自建应用 App ID/Secret 获取并缓存 tenant_access_token。
2. 从 Wiki 根节点广度优先递归分页遍历指定 space_id。
3. 对 docx 读取文档元数据和 Blocks，以 revision_id 判断是否变化。
4. Blocks 转成标题、段落、列表、公式文本和表格单元格，再进入统一入库链路。
5. obj_token 哈希形成稳定 `feishu-*` doc_id；重复执行不新增重复资源。
6. 写入项目 tenant/user/department ACL；远端删除传播到向量、JSON 和 ACL。
7. Sheet/Bitable/File 等未支持节点进入 `unsupported_nodes`，不会伪报成功。
8. 状态文件记录 changed、deleted、unsupported、chunks 和最近 100 次审计。

### 16.11 会话、主题与知识沉淀

1. 用户和助手消息以 UIMessage parts 保存，保留文本、工具调用和来源。
2. Chat 可加入 Topic；Topic 保存标题、描述、Soul、标签和检索权重模式。
3. 回答引用自动进入 Topic Document Pool；重复文档增加 recallCount 和 lastRecalledAt。
4. 连续没有新文档时累加计数，为 wider 检索和反回音室策略提供信号。
5. 收藏和改进建议写数据库及磁盘；属于 Topic 的反馈增量更新 Soul。
6. 划词临时探索可以保存成独立会话或正式 Topic 分支。

### 16.12 可观测、故障恢复与验收

1. trace_id 贯穿查询、工具、检索、模型和审计日志。
2. 检索日志记录模式、top_k、得分、候选数、路径、重排和耗时。
3. LLM 指标按意图、运行时、答案和完整性阶段记录调用数、失败数与总耗时。
4. Research 有事件和 checkpoint；连接器使用锁、原子状态和失败审计。
5. 发布前依次执行 Python 测试、Web typecheck/lint/build、Docker health、生产 E2E 和并发测试。
6. 生产报告同时生成 JSON 和 HTML，以便机器比较与人工验收。

## 17. 用户功能点逐项详解

### 17.1 Chat 与 Deep Research 模式选择

- Chat 适合单轮知识问答和连续追问，目标是较低延迟。
- Deep Research 由用户主动选择，适合多子问题、多来源和正式报告，不会由 Agent 隐式切换。
- 模式会随会话请求传入 BFF；Research 页面持续获得任务状态而不是长时间无反馈。

### 17.2 划词提问

- 用户可以在回答正文或文档预览中选中文字，页面计算选区位置并显示浮动操作条。
- 选择“划词提问”后打开独立 Selection Drawer，明确展示被选文本。
- 请求同时携带 `selectedText` 和附近 `contextText`，BFF 将选区声明为优先关注对象，避免模型误把它当普通历史文本。
- 临时探索不污染主对话；探索完成后可“保存”为独立会话，或“保存分支”成为当前 Topic 的正式分支。
- 分支保存父消息 ID、选区、上下文和完整探索消息，可在 Dialogue Tree 中回到主线或其他分支。

### 17.3 引用、来源与证据溯源

- Agent 用 `[N]` 将结论绑定到当前请求 Evidence；Formatter 只保留真正被引用的来源并重新编号。
- BFF 将 `[N]` 转换为 `cite-mark`，CiteMark 根据 index 读取 citation map。
- 悬停/点击引用可查看文档标题和 chunk 摘要；来源面板按 doc_id 去重，同时保留该文档对应的多个引用序号。
- 外部页面提供 source_url 跳转；本地文档通过 Document Modal 查看保存内容。
- Citation Checker 验证编号范围和 Evidence 一致性；Completeness 检查要求引用的回答是否真的包含有效引用。
- 表格证据进一步保存 sheet/page/cell range，后续可实现直接定位到单元格。

### 17.4 检索命中与 Hit Rate 展示

- Agent 在每次成功问答中返回 `retrieval_metrics`：requested_top_k、accepted_count、cited_count、hit_rate、citation_utilization、retrieval_mode、source_hits 和各来源文档数。
- 主 Chat 和划词提问都会显示“知识库命中参考”卡片，包括命中百分比、合格命中数/top_k、回答采用引用数和检索模式。
- 来源分布按回答采用的引用 chunk 分类为本地知识库、用户附件、Confluence、飞书知识库和互联网，并显示条数与占比。
- `Hit Rate = min(合格检索结果数, top_k) / top_k`，反映检索配额的有效填充程度；`citation_utilization = 回答采用引用数 / 合格检索结果数`，反映证据采用程度。
- 卡片 Tooltip 明确说明该指标仅供检索参考，不等同于事实准确率或回答质量；答案质量仍需结合引用支持率和人工/黄金集评测。
- 来源识别优先依据 source_url 与稳定 doc_id：Atlassian/Confluence、Feishu/Lark、upload、本地文档及其他 Web 来源。

### 17.5 实时回答与进度

- Agent SSE 会立即发送 accepted/working 进度，耗时问答在线程任务中运行，避免阻塞事件循环。
- Research 使用独立任务状态事件，前端可看到 queued、researching、synthesizing、verifying 和终态。
- 当前普通回答正文是在完整答案生成后快速分块推送；原生 LLM token streaming 仍是可继续优化项。

### 17.6 会话管理

- 支持创建、重命名、删除、重新生成、消息删除和历史加载。
- 会话可以 public/private；私有会话仅所有者读取。
- 标题优先读取模型约定格式，失败时使用确定性问题截断，不额外调用标题模型。

### 17.7 对话分支与 Dialogue Tree

- 用户可从划词探索或父消息创建正式分支，分支默认 private。
- 分支保存 parent chat、parent message 和 Topic 关系。
- Dialogue Tree 展示主对话及按时间排序的分支，可在不同研究路径间切换。

### 17.8 Topic Space、Soul 与权重模式

- Topic 将多次会话、证据文档、反馈和背景认知组织成长期研究空间。
- Soul.md 保存核心实体、边界、偏好和背景约束，并随请求传给 Agent。
- `deeper/auto/wider` 控制更偏已有主题深挖、自动平衡或扩大新来源。
- 用户可编辑 Soul；主题总结接口可生成标题、描述、标签和 Soul。
- 连续无新文档计数用于提示扩大检索范围，降低回音室效应。

### 17.9 Topic Document Pool

- 每次回答的 citation 自动按 doc_id 汇入主题证据池。
- 重复召回增加 recallCount，更新最后召回时间和片段。
- 用户可查看文档内容、来源、分数并从主题中移除。
- 文档池同时写磁盘目录，便于迁移、审计和离线研究。

### 17.10 收藏、反馈和建议

- 用户可以收藏回答，收藏状态写数据库并同步到 favorites 磁盘文件。
- Favorites 页面支持集中查看和搜索收藏会话。
- Suggestion Modal 保存改进建议；若会话属于 Topic，反馈异步更新 Soul，影响后续生成。
- 重新生成和反馈相互独立，便于保留原回答和改进意见。

### 17.11 附件上传与可见范围

- 支持 PDF、Word、PowerPoint、Excel、CSV、HTML、TXT、Markdown 和 JSON 等已注册格式。
- 上传时选择仅自己、本部门或全员；普通用户不能越权指定其他主体。
- 返回 doc_id、chunk_count、来源和最终 ACL；上传后可立即与企业知识库联合检索。

### 17.12 权限管理后台

- `/admin` 提供用户、部门和文件 ACL 管理。
- 文档 ACL 支持 all/users/departments；tenant 是最外层边界。
- 权限不仅控制页面列表，而是直接控制 BM25/Milvus 检索候选。
- 删除同步文档时相应 ACL 一并删除，避免孤立权限记录。

### 17.13 多模式检索

- BM25 适合接口名、制度编号和精确术语。
- Vector 适合同义改写和概念问题。
- Hybrid 融合两路并去重，默认兼顾准确率和召回率。
- 可配置查询改写、意图路由和重排；发生异常时记录 fallback reason。

### 17.14 结构化表格能力

- 表格不只转纯文本，还保留 headers、rows 和 cells。
- Excel 保存公式、结果、sheet 和 cell range；PDF 保存 page 和 bbox。
- 质量模块输出结构完整性 warnings，回答可引用具体表格片段。
- OCR/视觉模型接入后仍复用 TableIR/CellIR，不改变下游检索契约。

### 17.15 报告和文件导出

- Research 完成后支持 Markdown、JSON、DOCX、PDF。
- 导出接口重新检查任务所有权，未完成任务不能下载不完整报告。
- Markdown/JSON 适合集成，DOCX/PDF 适合办公和归档。

### 17.16 外部知识平台同步

- Confluence 支持页面、附件、版本增量、删除传播、ACL、锁和审计。
- 飞书支持 Wiki 递归、Docx Blocks、revision 增量、删除传播、ACL、锁和审计。
- 两个平台最终都转换为 Document IR，进入同一检索与权限体系。
- 未配置凭据时功能代码可测试但不能进行真实现场同步；失败不会伪写成功状态。

### 17.17 管理与运行状态

- `/health`、`/ready` 区分存活与业务就绪。
- Agent Status BFF 聚合连接状态、就绪详情和工具数量。
- Docker healthcheck、重启策略和持久化 Volume 支撑本地生产运行。

### 17.18 在线质量与性能评测

- QA Eval 记录首字节、总耗时、回答长度、引用数、质量分和分项结果。
- Production E2E 覆盖 Web、CSRF、JWT、角色、ACL、附件、Research、导出和真实问答。
- Load Test 覆盖 10/50/100 并发，记录成功率、吞吐、P50/P95/P99、最大耗时和错误聚合。
- JSON 用于趋势比较，HTML 用于人工审阅；报告应与部署版本共同归档。

统一推荐入口：

```powershell
# 完整自动化；增加 -IncludeOnline 后执行真实在线 smoke、治理和性能门禁
.\deploy\quality_gate.ps1 -IncludeOnline

# 全项目分层能力验收
.\deploy\full_capability_test.ps1 -Token $jwt

# 综合在线验收，可选真实 Chat 和 Research
.\deploy\online_acceptance.ps1 -Token $jwt -RunLiveChat -RunResearch

# 完整在线问答质量题集
& D:\miniconda3\envs\htc_project\python.exe deploy\online_qa_eval.py --token $jwt --cases deploy\online_qa_cases_comprehensive.json

# 10/50/100 并发负载测试
.\deploy\online_load_test.ps1
```

在线验收覆盖 `/health`、`/ready`、JWT 拒绝路径、BM25/向量/混合检索、真实问答、Research、结构化内容、权限隔离、Evidence 与引用。报告目录统一为 `deploy/test-reports`。QA Eval 记录首字节、总耗时、回答长度、引用数量、关键词事实、结构、状态和质量分；示例质量权重为关键词 35%、引用 30%、答案结构 20%、接口状态 15%。示例题仅验证评测链路，生产发布必须替换或扩展为真实业务黄金集。

完整 10/50/100 档位会产生 160 次真实模型请求，应先确认供应商配额。JWT 只通过参数或当前进程环境传入，不写入报告和仓库。Web Search 未配置时应记录为“能力未启用”，不能伪装成功，也不应误判为核心知识库问答失败。


### 17.19 统一自动化评测与基线回测（第一阶段）

项目新增统一评测数据契约、项目黄金集、请求阶段性能指标、稳定基线比较和综合 HTML 报告。目标是让检索、回答、引用和性能优化都能在同一版本化入口中复现，不再依赖多个字段不一致的独立脚本。

```text
版本化黄金集
  -> 数据格式校验
  -> 在线 Agent 请求
  -> 必答事实/禁止内容确定性判分
  -> 预期文档与引用来源校验
  -> 请求阶段耗时聚合
  -> 当前版本与稳定基线比较
  -> 绝对质量门禁 + 退化门禁
  -> JSON机器报告 + HTML人工报告
```

统一数据格式位于 `evals/schemas/golden_evaluation_v1.schema.json`。每条用例包含问题、类别、标签、检索模式、必答事实及其同义表达、禁止短语、预期 doc_id/标题、最少引用数、事实覆盖阈值和可选性能上限。相同概念允许配置中文、英文、缩写和不同数值格式，避免只因表述差异误判失败。

首版项目黄金集位于 `evals/bank_agent_golden_v1.json`，共 8 条，覆盖 NSFR 一年期制度目的、ECB/BIS 流动性指标、跨文档比较、金融表格指标、API 编排、QueryUnderstanding、ToolExecutor 和 EvidenceGate。`smoke` 选择其中 5 条关键链路，`full` 运行全部用例。

Agent `/api/chat` 响应新增 `performance_metrics`，包含：

- `memory_context_ms`：读取会话与长期记忆上下文；
- `query_understanding_ms`：意图、澄清、改写和查询规划；
- `policy_routing_ms`：意图策略选择；
- `subquery_routing_ms`：复杂问题与子问题路由；
- `agent_runtime_ms`：Agent 循环、检索、证据门禁与答案生成整体；
- `llm_total_ms` 与 `llm_by_stage`：各类模型调用累计耗时；
- `agent_total_ms`：Agent 服务端总耗时；
- 报告端追加 `client_total_ms` 和 `transport_overhead_ms`。

当前 `/api/chat` 是完整 JSON 响应，不是真正的逐 Token SSE，因此报告统计的是响应头/完整响应总耗时，不能把它伪称为真实 TTFT。以后接入真正流式接口时，再独立记录首 Token 时间。

一键命令：

```powershell
# 每次开发后的快速回归
.\deploy\eval.ps1 -Suite smoke

# 发布前完整黄金集回测
.\deploy\eval.ps1 -Suite full

# 当前版本通过绝对门禁后，保存为新的稳定基线
.\deploy\eval.ps1 -Suite full -UpdateBaseline

# 仅看当前结果，不与稳定基线比较
.\deploy\eval.ps1 -Suite full -Compare none
```

基线默认保存在 `deploy/test-reports/baselines/unified-quality-{suite}-baseline.json`，只保存数据集版本和核心指标快照，不保存 JWT、答案或用户数据。日常运行比较通过率、事实覆盖率、引用来源准确率、权限泄露率和 P95 总耗时；质量指标不得下降，权限泄露不得增加，P95 相对退化不得超过 10%。绝对门禁默认要求通过率不低于 80%、事实覆盖率不低于 85%、引用来源准确率不低于 80%、P95 不超过 120 秒。未通过绝对门禁的结果不能覆盖稳定基线。

每次执行输出统一 JSON 和 HTML。HTML 包含发布门禁、质量摘要、P50/P95/P99、阶段性能分布、基线差异、逐题事实命中、引用来源、失败检查项和完整回答。JSON 使用固定 `report_schema_version`，可继续接入 CI、趋势数据库和后续失败自动归因模块。
#### 第一阶段实际验收结果（2026-08-28）

本阶段不是只完成脚本开发，而是使用正在运行的 Docker Agent、真实 Milvus/BM25 混合检索和实际模型接口完成四轮 smoke 回测及一轮 full 回测。回测过程中发布门禁先后发现并推动修复以下问题：

1. 旧架构文档已进入检索索引但未注册 ACL，统一评测改用独立 `unified-eval` 身份，只对黄金集显式 `expected_doc_ids` 追加临时用户授权，并在 `finally` 中精确撤销；不会覆盖文档原有全员、部门或用户权限。相关回滚测试确认评测结束后临时 ACL 残留为 0。
2. NSFR 因果解释曾只复述“一年期”定义，遗漏短期批发融资依赖和资产/表外敞口剩余期限。系统新增基于已接受证据的确定性完整性检查，缺项时只使用现有证据修复一次；在线事实覆盖由 25%/50% 提升至 100%。
3. EvidenceGate 回答中的“1次”“只有被接受”等等价表达曾被词面判分误报，补充黄金集同义表达后保持事实门槛不变，避免把正确答案误判为失败。
4. Milvus 未启动时 hybrid 检索发生连接失败并退化到 BM25。验收前恢复 `data-persistence/docker-compose.yml` 中的 Milvus、etcd 和 MinIO，真实回测确认向量检索不再连接失败。
5. 跨文档比较的复杂答案模型曾在约 97–100 秒后断开。系统增加复杂/快速模型双向、最多一次的异常降级；对已经通过双边证据门禁且仍有后置完整性检查的比较题直接使用快速答案模型。该题保持 100% 事实覆盖，总耗时由 158–168 秒降至约 66 秒。
6. `POST /api/chat` 架构问题曾被非确定性识别为 `system_help` 而跳过检索。黄金题明确要求根据知识库中的 `API_CONTRACT` 文档作答，使评测目标固定为知识库 RAG 链路而不是模型自述。

最终验收数据：

| 评测 | 结果 | 平均事实覆盖 | 引用来源准确率 | P50 | P95 | 报告 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| smoke 关键链路 | 5/5 | 96.00% | 通过 80% 门禁 | 约 28.49 秒 | 约 65.78 秒 | `deploy/test-reports/unified-eval-smoke-20260828-014352.html` |
| full 完整黄金集 | 8/8 | 95.42% | 95.83% | 30.90 秒 | 65.93 秒 | `deploy/test-reports/unified-eval-full-20260828-014833.html` |
| Agent 单元/集成测试 | 343/343 | - | - | - | - | `python -m pytest agent/tests` |

已保存两套独立稳定基线：

- `deploy/test-reports/baselines/unified-quality-smoke-baseline.json`
- `deploy/test-reports/baselines/unified-quality-full-baseline.json`

full 分阶段结果显示，内存读取 P95 约 35 ms、网络/传输开销 P95 约 280 ms，主要时间仍集中在模型调用：查询理解 P95 约 30.80 秒，Agent Runtime P95 约 35.06 秒，LLM 总耗时 P95 约 46.58 秒。下一阶段性能优化应优先处理意图分类与复杂查询准备的尾延迟、模型调用缓存/并发控制和真正流式 TTFT，而不是继续优化已经低于毫秒级的策略路由。
### 17.20 并发、尾延迟与流式观测优化（第二阶段）

第二阶段针对第一阶段暴露的主要瓶颈进行优化：检索和策略路由已经很快，真正的长尾来自不必要的远端意图/查询准备调用、同一时刻重复的模型请求、复杂模型失败后回退，以及“流式接口已返回进度但答案仍需等待完整模型响应”的体验差异。

核心实现如下：

1. **高精度本地意图路由**：LCR、NSFR、CET1、NPL、ROE 和项目契约组件等明确知识问题由本地规则直接归类为知识问答；只有规则与本地语义模型无法确定时才调用远端分类器。`分别是多少` 不再被误判为跨文档比较，只有明确的“比较、对比、区别、差异”等表达进入 comparison。
2. **确定性比较查询准备**：对于“对比 A 和 B 中的某指标”这类结构清楚且无历史指代的问题，本地拆成两个独立子查询，跳过远端 Query Preparation；有会话历史或边界不清时仍保留模型回退。
3. **LLM 并发保护**：进程级有界信号量限制同时访问外部模型的请求数，`LLM_QUEUE_TIMEOUT` 防止排队无限增长。并发上限默认 8，可按模型配额和机器能力调整。
4. **相同在途请求合并**：对 endpoint 与规范化请求体完全相同、且同一时刻仍在执行的模型请求只保留一个 leader；其他请求等待并复制结果。该机制不持久缓存答案，不跨时间复用，也不改变 JWT、ACL、检索证据或用户命名空间，因此不会把某个用户的历史答案泄露给其他用户。
5. **快速答案模型路由**：比较题和有明确知识库契约的 Agent 组件题使用 `deepseek-v4.1-flash`；复杂模型与快速模型之间最多进行一次双向异常回退。查询准备、快速答案和复杂答案完整性检查统一使用同一模型，减少不同阶段模型行为不一致。
6. **契约完整性门禁**：ToolExecutor 问答会基于已接受证据确定性检查是否覆盖“将检索行转换为 Evidence”；缺项时只用现有证据修订一次。评测集同时把“错误码”和“错误代码”视为等价表达，不降低事实覆盖阈值。
7. **SSE 性能字段**：流式 `done` 事件返回 `performance_metrics` 和 `retrieval_metrics`，响应禁用代理缓冲。独立脚本记录首个 SSE 事件、首个进度事件、首个答案分块和总耗时。

安全边界：请求合并只针对完整请求体哈希完全相同且仍在途的 LLM 调用；它不是跨用户答案缓存。知识库检索、ACL 白名单计算、Evidence Gate 与引用检查仍在每个 Agent 请求内独立执行。外部模型排队超时会返回受控错误并保留一次模型降级，不会绕过权限或证据门禁。

#### 第二阶段正式验收结果（2026-08-28）

| 验收项 | 优化前 | 优化后 | 结果 |
| --- | ---: | ---: | --- |
| 10 并发、10 请求成功率 | 10/10 | 10/10 | 100% |
| 10 并发 P95 | 147.25 秒 | 22.88 秒 | 降低约 84.5% |
| 10 并发吞吐 | 0.068 RPS | 0.437 RPS | 提升约 6.4 倍 |
| full 黄金集 | 8/8（第一阶段基线） | 8/8 | release gate 通过 |
| full 事实覆盖率 | 95.42% | 95.42% | 无退化 |
| full 引用来源准确率 | 95.83% | 95.83% | 无退化 |
| full P50 / P95 | 30.90 / 65.93 秒 | 15.28 / 39.12 秒 | P95 降低约 40.7% |
| Agent 自动化测试 | 343/343 | 350/350 | 全部通过 |

最终 full 报告为 `deploy/test-reports/unified-eval-full-20260828-121712.html`。该轮 8 条问题耗时为 11.40–39.12 秒；`query_understanding_ms` P95 为 1.02 ms，LLM 总耗时 P95 为 16.37 秒。10 并发优化前后报告分别为 `online-load-20260828-113734.html` 和 `online-load-20260828-114541.html`。 后续回测使用不含答案、JWT、trace 和用户数据的 `deploy/test-reports/baselines/online-load-10-baseline.json` 作为稳定性能快照。

流式性能报告 `stream-performance-20260828-113428.html` 的 3 条请求均通过：首个进度事件 P50 28.15 ms、P95 44.52 ms；首个答案分块 P50 35.20 秒、P95 60.22 秒。当前 LLM 客户端仍先取得完整答案，再由 Agent 切成 SSE token 事件，因此“首个答案分块”不是模型供应商真实 TTFT。真正逐 Token 流式输出仍属于后续可选优化，文档和报告不会把当前指标误称为 provider TTFT。
### 17.21 分布式流量治理、熔断与持续性能门禁（第三阶段）

第三阶段解决的不是单次问答是否可用，而是多用户同时访问、某个用户突发请求、某个租户流量过高、模型供应商持续失败和浏览器中途断开时，系统是否仍能保持边界清晰并快速恢复。

#### 请求治理流程

~~~text
登录用户请求
  -> JWT 中间件校验并取得 tenant_id + user_id
  -> 判断是否为高成本接口
       普通接口：直接进入业务路由
       问答 / 流式问答 / Research 创建、运行、审批：进入流量治理
  -> 对 tenant_id、user_id 做 SHA-256 摘要
  -> Redis Lua 脚本原子检查
       用户每分钟请求数
       租户每分钟请求数
       同一用户正在执行的请求数
  -> 超限：返回 HTTP 429、reason、Retry-After 和限流后端
  -> 通过：创建带 TTL 的并发租约并执行 Agent
  -> 普通响应完成 / SSE 最后一帧 / 异常 / 客户端断开
  -> finally 释放并发租约
~~~

Redis 使用单个 Lua 脚本完成“读取、判断、递增和设置过期时间”，避免多个 Agent 实例同时处理请求时出现先检查后写入的竞态。键名只包含身份摘要，例如 `bank-agent:traffic:rpm:user:<hash>:<minute>`，不会把租户名、用户名或 JWT 写入 Redis。用户限流与租户限流同时生效：单用户不能占满整个服务，一个租户也不能挤占其他租户的容量。

当前生产默认值为：每用户每分钟 30 次、每租户每分钟 300 次、每用户最多 3 个高成本请求并行、租约最长 300 秒。Redis 临时不可用时可退化到进程内保护，保证单实例不会失控；多实例环境应监控 `X-RateLimit-Backend`，出现 `local` 时告警并优先恢复 Redis。限流只保护高成本 POST 接口，健康检查、引用查看和管理读取不会被无关阻塞。

#### LLM 熔断与恢复

LLM 客户端按供应商 endpoint 维护 closed、open、half-open 状态。网络错误、超时、429、408、425 和 5xx 等可重试故障连续达到 5 次后打开熔断器，30 秒内的新请求快速失败，不再继续堆积到已经异常的供应商。恢复窗口到达后只允许一个半开探测请求：成功则清零并恢复，失败则重新打开。401、400 等配置或请求错误不会误计为供应商故障，避免错误地掩盖真实配置问题。

该熔断器与第二阶段的并发信号量、队列超时和同请求合并共同工作：并发门限控制“同时发多少”，队列超时控制“最多等多久”，请求合并控制“相同工作只做一次”，熔断器控制“上游持续故障时停止继续施压”。这些机制不绕过 JWT、ACL、检索、证据门禁和引用检查。

#### SSE 断开语义与可信输出边界

流式接口会在工作阶段检查客户端是否断开；断开后取消当前异步任务，并由流量中间件在 `finally` 中释放用户并发租约，避免关闭页面后仍长期占用并发槽。由于当前模型 SDK 的核心调用通过同步线程执行，Python 取消无法强行终止已经发往供应商的同步 HTTP 调用，该调用可能在后台自然结束；因此文档只承诺“停止继续推送并释放 Agent 入口租约”，不虚构供应商侧已取消。

答案仍采用可信缓冲策略：accepted/working 等进度事件立即发送，但答案文本先完成 Evidence Gate、引用校验和完整性检查，再分块发送。这样不会把尚未验证、之后可能被拒绝的模型草稿展示给用户。报告中的“首个答案分块”也不等同于供应商原生 TTFT；若未来启用真正逐 Token 输出，需要设计草稿区与最终可信答案区，或实现可撤回协议。

#### 自动化回归与发布门禁

`deploy/quality_gate.ps1` 是第三阶段统一入口。默认运行完整 Agent 自动化测试；添加 `-IncludeOnline` 后依次运行在线 smoke、同用户 Redis 并发治理验收、10 个独立 JWT 用户的真实负载测试和性能基线比较。CI 工作流 `.github/workflows/quality-gates.yml` 在代码变更时运行完整 Agent 与契约测试；线上门禁保留在可访问真实模型、Redis、Milvus 和知识库的生产候选环境中执行。

性能门禁以 `evals/baselines/online-load-10-baseline.json` 为版本化快照，固定口径为“每个请求使用独立用户身份”，避免同一用户请求合并导致虚高吞吐。当前门槛要求成功率不低于基线、P95 不超过基线 15%、吞吐不低于基线 85%。失败会输出机器可读 JSON 并返回非零退出码，可直接阻止发布。

#### 第三阶段正式验收结果（2026-08-28）

| 验收项 | 结果 |
| --- | --- |
| Agent 完整自动化测试 | 365/365 通过 |
| 治理专项测试 | 18/18 通过 |
| 同一用户 4 并发真实问答 | 3 个 HTTP 200，1 个 HTTP 429 `user_concurrency_limit`，符合并发上限 3 |
| 分布式后端 | 4 个响应均为 `X-RateLimit-Backend: redis` |
| 身份隐私 | Redis 流量键仅包含 24 位 SHA-256 摘要，不包含用户或租户明文 |
| 10 个独立用户在线问答 | 10/10 成功，成功率 100% |
| 热态 10 用户性能 | P50 25.45 秒，P95 29.46 秒，吞吐 0.339 RPS |
| 稳定性能门禁 | P95 上限 33.88 秒、吞吐下限 0.2882 RPS，门禁通过 |
| 生产就绪 | `/ready` 返回 `retrieval_ready=true`、`intent_ready=true` |

对应报告为 `deploy/test-reports/traffic-governance-20260828-232422.json`、`deploy/test-reports/online-load-20260828-232627.html` 和 `deploy/test-reports/performance-gate-latest.json`。第一次独立用户热运行 P95 为 31.55 秒、吞吐 0.317 RPS，同样通过升级后的同口径门禁，说明结果并非只依赖一次最佳样本。

## 长期记忆与上下文管理

系统现已形成“当前窗口、会话摘要、用户事实、用户画像”四层记忆结构，不保存模型私有推理过程，也不会把其他用户的记忆拼入当前上下文。

~~~text
当前用户问题
  -> 解析 JWT 得到 tenant_id + user_id
  -> 读取当前会话最近消息
  -> 读取当前会话历史摘要
  -> 按问题语义召回该用户的跨会话事实
  -> 读取岗位、偏好、常用指标画像
  -> 组成受长度控制的 Agent 上下文
  -> 生成回答
  -> 保存本轮消息并抽取可长期保留事实
  -> 达到阈值后压缩旧消息为摘要
~~~

### 用户级长期画像

用户明确表达“我是/我的岗位”“我偏好/回答时请”“我关注/我常用的指标”等信息时，系统将其抽取为岗位、偏好和指标三类画像。相同类型的画像使用稳定的 fact key 更新，避免无限追加重复数据；更新时版本号递增，可区分初次写入与后续修订。画像只作为回答风格和检索关注点的辅助信息，不能替代知识库证据。

### 跨会话语义记忆检索

长期事实写入 SQLite 时同步保存轻量语义向量。新问题到达后，只在当前 tenant_id 和 user_id 的命名空间中召回，排序综合语义相似度、事实重要度和时间衰减。命中的事实作为独立 system memory 上下文注入，因此用户在新会话中仍可使用之前明确提供的岗位、偏好和常用指标。

### 历史对话自动摘要压缩

当会话消息数达到 MEMORY_SUMMARY_TRIGGER_MESSAGES 时，旧消息被整理为会话摘要，只保留最近 MEMORY_SUMMARY_KEEP_MESSAGES 条原始消息。后续请求使用“摘要 + 最近消息”，防止长对话无限占用模型上下文。摘要按 tenant_id、user_id、session_id 独立存储，清空会话时同步删除该会话摘要，但不会误删用户其他会话的长期画像。

### 重要事实与普通消息分级存储

普通用户/助手消息属于短期会话层；摘要属于会话压缩层；明确岗位、偏好、指标及“请记住”内容属于长期事实层。长期事实包含 category、tier、importance、confidence、version、access_count、expires_at 和 status 字段。原始工具输出和模型私有推理不进入普通聊天记忆。

### 遗忘、过期与更新

同一 fact key 再次写入时覆盖内容并增加 version。用户可通过 DELETE /api/chat/memory/facts/{fact_id} 主动遗忘事实；系统采用软删除状态，已遗忘内容不再参与画像和召回。带 expires_at 的临时事实到期后由 cleanup_expired 标记为 expired；召回时使用 180 天时间衰减，降低陈旧事实排序。

### 身份隔离命名空间

记忆的最小访问边界为 tenant_id + user_id；会话消息和摘要再增加 session_id。身份来自服务端认证上下文，而不是相信前端自行提交的 userId。读取、语义召回、画像查询、更新、遗忘和会话清理都附带租户与用户条件，因此即使两个用户使用相同 session_id，也无法读取彼此消息和长期事实。

### 记忆管理接口

| 方法 | 接口 | 说明 |
| --- | --- | --- |
| GET | /api/chat/memory/profile | 查看当前登录用户的岗位、偏好和常用指标画像 |
| GET | /api/chat/memory/facts | 查看当前登录用户可管理的长期事实 |
| DELETE | /api/chat/memory/facts/{fact_id} | 遗忘当前用户拥有的指定事实 |
| DELETE | /api/chat/memory/{session_id} | 清除当前用户指定会话消息及摘要 |

关键配置：

~~~dotenv
MEMORY_ENABLED=true
MAX_MEMORY_MESSAGES=10
LONG_TERM_MEMORY_ENABLED=true
MEMORY_SUMMARY_TRIGGER_MESSAGES=8
MEMORY_SUMMARY_KEEP_MESSAGES=4
MEMORY_RECALL_TOP_K=5
~~~

### 验证结果

长期记忆定向测试覆盖用户画像、跨会话召回、摘要注入、事实版本更新、主动遗忘、过期清理、同 session_id 跨用户隔离以及管理 API 身份隔离，结果为 8/8 通过。Agent 全量测试共 322 项；首次恢复回归为 318/322，剩余 4 项均为恢复候选中的中文提示编码问题，修复后对应测试 4/4 通过。


## 21. 官方金融 PDF 在线验收

为验证真实金融长文档、PDF 解析、Parent-Child、金融缩写检索、答案溯源和权限隔离，已选取并导入两份官方公开报告：

- BIS《Basel III Monitoring Report》，官方地址：`https://www.bis.org/bcbs/publ/d609.pdf`，解析后 69 个语义/表格块。
- ECB《Annual Report on supervisory activities 2025》，官方地址：`https://www.bankingsupervision.europa.eu/press/other-publications/annual-report/pdf/ssm.ar2025~6ee989dc7e.en.pdf`，解析后 388 个语义/表格块。
- 测试 PDF 仅保存在本地忽略目录 `deploy/test-data/financial-pdfs`，不进入 Git，也不进入 Docker 构建上下文。
- 解析后的文档、BM25 索引和 ACL SQLite 统一持久化到 `data-persistence/data`，容器重建后仍可访问。

### 21.1 本轮发现并修复的问题

1. 证据不足不再向用户暴露 `no_valid_evidence` 等内部状态码；改为可执行的友好提示，并返回知识源命中率 0。
2. 中英紧邻文本（如“根据ECB”“LCR和NSFR”）改用 ASCII 边界识别，避免 Python Unicode 单词边界漏识别金融缩写。
3. 用户明确点名 ECB 等来源时，按文档标题推断检索范围；推断结果仍与 JWT/ACL 白名单取交集，不能扩大权限。
4. LCR、NSFR、CET1、NPL、ROE 自动补充标准英文全称，提升中文问题对英文金融报告的关键词召回。
5. BM25 在文档范围过滤时扩大候选，并缓存单次查询的文档元数据，避免同一 PDF 被重复读取数百次。
6. 重排保护同时识别缩写和英文全称，确保包含精确指标的候选不会被语义重排丢弃。
7. Parent-Child 展开改为“精确 Child 在前、Parent 作为有界补充”，防止超长父章节截断掉真正证据。
8. 启动阶段只预热模型并校验工具注册，不再执行可能受 Milvus 或 Windows 绑定挂载影响的真实搜索；在线 hybrid 能力保持不变。

### 21.2 真实在线结果

在线问题：`根据ECB 2025监管年报，重要机构的LCR和NSFR分别是多少？`

验收结果：

- HTTP 200，业务状态 `success`。
- 回答：重要机构（SIs）的 LCR 为 157%，NSFR 为 126%。
- 引用：ECB PDF `upload-8fefeabe21d7458abafe13240ddd6fec::chunk_29`。
- 引用片段同时包含 `liquidity coverage ratio ... 157%` 与 `net stable funding ratio ... 126%`。
- 本轮总耗时约 24.49 秒；知识源命中率 100%；引用文档数 1。
- Agent 自动化测试 323/323 通过；工具层测试 19/19 通过。

该结果验证了 PDF 导入、语义切分、金融缩写扩展、来源限定、混合召回、重排保护、Parent-Child 上下文、权限过滤、答案生成、命中率和引用溯源的完整在线链路。

## 22. Agent 八工具体系

普通 Agent 的生产 ToolRegistry 已从单一检索工具扩展为八个领域工具：

| 工具 | 作用 | 关键边界 |
| --- | --- | --- |
| `search_documents` | BM25、Milvus、RRF、重排和 Parent-Child 混合检索 | 服务端注入 ACL 文档范围 |
| `get_document` | 按 doc_id、章节或页码读取原文 | 每次读取重新校验用户和租户权限；限制最大字符数 |
| `search_tables` | 按指标、年份检索表格并保留表头、行、单位和页码 | 只读取已授权文档；最多返回 20 张表 |
| `calculate` | 执行金融公式和单位计算 | 使用 AST 白名单，不使用 `eval`，禁止属性访问和任意代码 |
| `compare_evidence` | 将已检索证据整理为对称比较矩阵 | 缺失项和冲突显式返回，不补造数值 |
| `recall_memory` | 召回当前用户画像和跨会话事实 | tenant/user 命名空间隔离；只用于个性化，不作为金融事实证据 |
| `web_research` | 调用配置的公开搜索服务 | 域名过滤、结果上限；未配置时返回 `not_configured` |
| `generate_report` | 根据证据生成 Markdown 报告草稿 | 只生成 draft；正式导出仍需 Research 最终审批 |

工具选择采用两级控制：IntentPolicy 先按知识问答、文档搜索、总结和比较裁剪候选工具，LLM 再通过 Function Calling 决定是否调用。Runner 覆盖检索 query、top_k、mode 和 filters，模型不能伪造权限范围。检索证据通过门禁后不再开放检索工具，只允许至多一次 `calculate`、`compare_evidence` 或 `generate_report` 后处理，随后强制进入最终答案，防止工具循环。

统一 `ToolExecutionResult` 返回 success、data、Evidence、error_code、error_message 和 elapsed_ms。`get_document`、`search_tables`、`web_research` 的结果会归一化为 Evidence，继续接受证据门禁、引用和完整性检查。专项测试覆盖八工具注册、安全计算拒绝代码执行、比较缺失/冲突、报告审批标记、未配置联网搜索、文档 ACL 允许/拒绝和记忆用户隔离。

### 22.1 八工具真实在线验收

八工具不只进行 Mock 单测，还提供生产容器和真实模型双层验收。PowerShell 一键入口会先启动 Milvus、etcd、MinIO，再启动 Agent，避免 `hybrid` 在向量服务未启动时静默退化为 BM25；随后分别执行容器内八工具逐项调用和真实 `/api/chat` Agent Loop 问答。

```powershell
cd D:\bank_agent
.\deploy\online_tools_test.ps1 -NoBuild
```

验收范围包括：

1. `/health`、`/ready` 与 JWT 认证后的 `/api/tools`，校验八个工具及其 JSON Schema 完整可用。
2. 生产运行时逐项执行 `search_documents`、`get_document`、`search_tables`、`calculate`、`compare_evidence`、`recall_memory`、`web_research` 和 `generate_report`。
3. 使用当前知识库、真实 ACL、BM25、Milvus、BGE Embedding、重排器和记忆命名空间，不以固定 Mock 数据替代生产依赖。
4. 真实模型执行 NSFR 原理问答、ECB 表格指标与计算、BIS/ECB 跨文档对比，检查答案长度、引用、Hit Rate、工具名、执行成功状态和端到端耗时。
5. 未配置网络搜索时，`web_research` 必须明确返回 `not_configured`；这属于受控降级，不伪造联网结果。配置后则校验域名白名单与来源质量。
6. 问答响应的 `performance_metrics.tools_used` 和 `tool_execution` 只暴露脱敏执行轨迹，不返回工具参数、文档正文或用户记忆。

2026-08-31 实际结果：容器内八工具 8/8 通过；完整真实在线 API 与 Agent Loop 5/5 通过；最终一轮日志中 `search_documents`、`search_tables`、`compare_evidence` 均成功，Milvus 恢复后未出现新的 `VECTOR_SEARCH_FALLBACK`。严格答案质量断言随后发现“宽泛关键词误命中无关表格”的 Bad Case，修复为显式 metrics/years 硬约束并增加表格为空时的正文检索回退；专项复测 3/3 通过，回答正确返回 LCR 157%、NSFR 126%、高于 100% 要求 57 个百分点，引用 1 条，Hit Rate 100%。测试还发现并修复了管理员 `*` 权限未能满足工具精确权限集合的缺陷，并增加通配权限回归测试。报告位于 `deploy/test-reports/online-tools-*.{json,html}` 和 `data-persistence/data/test-reports/online-tools-*.{json,html}`。

## 23. 后续生产化与 Deep Research 体验升级计划

### 23.1 当前问题与升级目标

当前 Deep Research 已实现按 `research_id` 隔离的 ResearchJob、任务 DAG、审批记录、Evidence ID、checkpoint 和事件持久化。计划审批、范围/预算审批、证据审查和最终报告审批只暂停对应研究任务，不会暂停普通问答或其他研究任务；等待审批期间也不应占用 LLM 并发槽。

但当前生产 Compose 仍只有一个 Agent 容器，研究任务由 API 进程通过 `asyncio.create_task` 启动，状态中心默认使用挂载到本地磁盘的 SQLite。该方式适合本地演示和单实例运行，但尚未形成真正独立的 Dispatcher、多 Worker、跨实例恢复和弹性扩缩容架构。前端方面，Deep Research 审批卡把多个审批阶段集中在一张长卡中，同时使用绿色、黄色、红色和多种深色背景，造成视觉层级过多、状态颜色滥用、长任务难以浏览等问题。

本轮后续升级目标分为两条主线：

1. 将 Deep Research 从“单 API 进程内异步任务”升级为“API + Dispatcher + Redis Queue + 多 Worker + PostgreSQL 状态中心”。
2. 将 Deep Research 前端统一为低饱和、中性色为主、单一强调色的工作台，减少颜色数量和单页信息密度。

### 23.2 目标生产架构

```text
用户 / 审批人
    |
Vue Deep Research 工作台
    |
FastAPI API
    |-- 创建、查询、取消 ResearchJob
    |-- 提交审批决定
    |-- SSE / 事件查询
    |-- JWT、租户和 ACL 校验
    |
PostgreSQL 状态中心
    |-- research_jobs
    |-- research_tasks
    |-- research_checkpoints
    |-- research_events
    |-- research_approvals
    |-- research_outbox
    |
Dispatcher
    |-- 扫描可执行 Job / Outbox
    |-- 租户公平调度
    |-- 优先级、预算和并发控制
    `-- 投递 research_id
             |
        Redis Queue
             |
      +------+------+------+
      |             |      |
 Research Worker 1  2      N
      |             |      |
      +------ Redis Lease -+
             |
    检索工具 / Web / 报告生成
```

API 只负责请求校验和状态变更，不直接承担长时间研究执行。Dispatcher 只负责挑选可执行任务并投递，不参与模型调用。Worker 从 PostgreSQL 读取任务当前版本和 checkpoint，取得 Redis 执行租约后运行一个有界步骤或一批 DAG 子任务，完成后原子保存状态并释放资源。

### 23.3 状态模型与任务隔离

每个 ResearchJob 必须拥有独立命名空间：

```text
tenant_id + research_id
    -> plan_version
    -> run_generation
    -> execution_phase
    -> task states
    -> evidence references
    -> budget usage
    -> approval request/version
    -> report version
    -> checkpoint version
```

状态表不保存完整网页正文或超大报告内容，只保存 Evidence、对象存储文件和报告正文的引用。每个可变记录都包含 `version`、`updated_at` 和最后执行 Worker ID，通过乐观锁避免两个 Worker 覆盖同一个 Job。所有审批决定包含 `approval_request_id + idempotency_key`，所有工具副作用包含 `research_id + task_id + attempt + operation_key`，确保重复请求或消息重投不会产生重复证据和重复报告。

审批暂停时的正确行为为：

1. Worker 完成当前最小原子步骤。
2. 保存任务结果、Evidence 引用、预算和 checkpoint。
3. 将 Job 状态原子更新为 `awaiting_approval`。
4. 写入审批事件和 Outbox 记录。
5. 释放 Redis lease、Worker 和 LLM 槽。
6. 其他 Job 继续被调度和执行。
7. 审批通过后，将同一个 `research_id` 重新投递。
8. 任意空闲 Worker 从 checkpoint 继续，不依赖原 Worker 内存。

### 23.4 Dispatcher 设计

Dispatcher 的输入不是完整任务对象，而是 PostgreSQL 中处于可调度状态的 Job。推荐使用 Transactional Outbox，确保“数据库状态已变为 READY”和“任务已进入 Redis”不会出现只成功一半的情况。

调度策略按以下顺序执行：

1. 过滤状态为 `ready` 且 `next_run_at <= now()` 的 Job。
2. 排除正在持有有效 lease 的 Job。
3. 按租户并发上限和配额过滤。
4. 先按优先级，再按等待时间排序。
5. 使用租户轮询或加权公平队列，防止大租户占满全部 Worker。
6. 将 `research_id + run_generation + expected_version` 写入 Redis Queue。
7. 成功投递后原子标记 Outbox 已发送。

建议队列至少划分为 `research:interactive`、`research:batch` 和 `research:retry`。用户正在页面等待的任务进入 interactive；批量回测、定时同步后的研究进入 batch；可重试的外部失败进入 retry。不同队列设置独立并发权重，避免离线任务拖慢在线体验。

### 23.5 Worker 生命周期与故障恢复

Worker 每次只领取一个 Job 或一个有界执行步骤，并执行以下流程：

```text
BLPOP / Stream Claim
  -> 校验消息版本
  -> 获取 research_id lease
  -> 从 PostgreSQL 读取最新状态
  -> 判断是否仍可执行
  -> 恢复 checkpoint
  -> 执行一批 DAG 任务
  -> 保存任务/Evidence/预算/事件
  -> 更新下一状态
  -> ACK 消息并释放 lease
```

Worker 必须定期续租。Worker 崩溃后，lease 到期，Dispatcher 或回收器将未完成 Job 重新投递；恢复时将遗留的 `running` 子任务重置为 `pending`，但已经成功并有幂等证据的任务不重跑。外部 API 超时采用指数退避和最大尝试次数，业务错误进入失败状态，基础设施错误进入延迟重试队列。达到重试上限后进入 dead-letter 队列，并向管理员展示可诊断原因。

### 23.6 PostgreSQL 替换范围

第一步只替换 Deep Research 的 Job、Task、Checkpoint、Event 和 Approval 存储，保持现有检索、权限和问答链路不变。第二步再迁移长期记忆和权限数据，避免多 Agent 实例仍共享 SQLite 文件。

PostgreSQL 至少补充：

- `research_jobs`：当前状态、执行阶段、版本、租户、创建人、优先级和预算。
- `research_tasks`：DAG 依赖、状态、尝试次数、执行 Worker 和错误摘要。
- `research_checkpoints`：Job 版本、阶段和轻量状态快照。
- `research_events`：只追加事件，支持时间线、SSE 断线续传和审计。
- `research_approvals`：审批阶段、请求版本、决定、审批人和幂等键。
- `research_outbox`：待投递事件，保证数据库与队列最终一致。

现有 `PostgresResearchStore` 需要补全 `list_jobs`、`list_recoverable`、checkpoint、事件游标、审批原子更新和真正的版本冲突报错；不能仅仅把已有类实例化后就宣称完成多 Worker。

### 23.7 Redis Queue 与事件流选择

短期可以继续使用 Redis List 完成任务队列，配合 lease 和 retry sorted set。若需要消费者组、消息确认、pending entries 和断线恢复，推荐升级为 Redis Streams：

- `XADD research:commands` 投递任务。
- Worker 使用 consumer group 读取。
- 成功持久化状态后 `XACK`。
- 定时扫描 pending entries，使用 `XAUTOCLAIM` 回收超时消息。
- SSE 仍以 PostgreSQL `research_events.id` 作为权威游标，Redis 只承担实时通知。

这样即使 Redis 实时通知丢失，前端重连仍能根据 `Last-Event-ID` 从 PostgreSQL 补齐事件，不把 Pub/Sub 当作唯一事实来源。

### 23.8 Deep Research 前端视觉改版原则

视觉目标是“专业、安静、可信”，而不是通过大量颜色表现每一个状态。全页面只保留一套中性色和一个品牌强调色：

| 角色 | 推荐颜色 | 用途 |
| --- | --- | --- |
| 页面背景 | `zinc/slate 950` 或浅色模式 `#F7F8FA` | 全局底色 |
| 卡片背景 | 与页面仅一档明度差 | 内容分组 |
| 主文字 | 高对比中性色 | 标题与正文 |
| 次文字/边框 | 低对比 zinc/slate | 元数据、分隔线 |
| 唯一强调色 | 低饱和蓝或青色 | 当前阶段、主操作、选中态 |
| 警告/错误 | amber/red | 只在真正异常或不可逆操作时使用 |

不再给整张审批卡使用绿色背景，也不再让计划、范围、证据和报告分别使用不同主题色。成功状态只在小图标或状态文字中使用绿色；普通“等待审批”使用中性灰或品牌金；红色仅用于失败、冲突和最终拒绝；黄色仅用于超时或预算扩大等真实风险。

### 23.9 页面信息架构改版

将目前单张超长 `ResearchApprovalCard` 拆为一个研究工作台：

```text
顶部：标题 / 状态 / 创建人 / 最后更新时间 / 更多操作

阶段导航：
计划  ->  执行  ->  证据  ->  报告

主内容区：当前阶段的核心内容
右侧摘要：预算、来源、进度、审批人、截止时间
底部固定操作栏：主操作 / 次操作 / 危险操作
```

各阶段只展示当前最需要用户决策的信息：

- 计划阶段：研究目标、子任务、来源和预算；高级字段默认折叠。
- 执行阶段：任务进度、当前步骤、已用预算和可取消操作，不展示所有内部事件。
- 证据阶段：按子任务分组展示证据，默认显示标题、来源和两行摘要，展开后查看全文；冲突单独聚合。
- 报告阶段：左侧报告预览，右侧章节目录与意见；重新检索放入二级操作。
- 时间线：移入可折叠抽屉，不长期占用主内容区。

审批待办页改为列表加详情的双栏布局。列表项只保留问题、审批阶段、创建人和截止时间；选中项使用强调色左边框，不使用整块彩色背景。空状态使用图标、说明和刷新按钮，避免单独的大边框卡片。

### 23.10 组件拆分计划

将 `ResearchApprovalCard.vue` 拆分为：

- `ResearchWorkspace.vue`：页面容器和阶段切换。
- `ResearchHeader.vue`：标题、状态和元信息。
- `ResearchStageStepper.vue`：四阶段导航。
- `ResearchPlanPanel.vue`：目标、子任务、来源和预算。
- `ResearchExecutionPanel.vue`：任务进度和后台执行状态。
- `ResearchEvidencePanel.vue`：证据覆盖、冲突和排除。
- `ResearchReportPanel.vue`：报告预览、章节反馈和批准。
- `ResearchSummaryAside.vue`：预算、来源、审批与时间信息。
- `ResearchActionBar.vue`：固定底部操作区。
- `ResearchTimelineDrawer.vue`：审批与执行事件。

所有组件共享统一的状态映射和按钮策略，禁止各组件自行决定颜色。危险操作增加确认弹窗；主按钮每个阶段最多一个，其他操作降为 `soft`、`outline` 或菜单项。

### 23.11 前端交互细节

1. 保存计划与批准计划分开，未保存修改时提示用户。
2. 审批操作继续携带 idempotency key，重复点击不会重复启动任务。
3. 页面刷新后从服务端恢复当前阶段，不依赖前端局部状态。
4. SSE 断线时自动重连并从最后事件继续；轮询作为降级方案。
5. 执行期间显示“当前任务 + 已完成数量 + 已用预算”，不展示未经整理的内部日志。
6. 证据列表支持按子任务、来源和冲突状态筛选。
7. 拒绝、取消、接受缺口等高影响操作必须说明后果。
8. 移动端改为阶段纵向导航，右侧摘要折叠到底部抽屉。
9. 支持浅色与深色主题，但两种主题保持相同语义颜色数量。
10. 所有状态不仅依赖颜色，还同时提供文字、图标和可访问性标签。

### 23.12 分阶段实施顺序

#### 阶段 A：前端视觉收敛与组件拆分

- 建立 Deep Research 颜色、间距、圆角、边框和状态 Token。
- 去除整卡 emerald/amber/red 背景，改为中性卡片和单一强调色。
- 引入阶段导航、右侧摘要和固定操作栏。
- 拆分计划、证据、报告和时间线组件。
- 保持接口不变，降低改版风险。

验收：桌面和移动端主要状态无溢出；同屏语义色不超过三类；每个阶段只有一个主操作；刷新后状态一致；前端 typecheck/build 通过。

2026-09-06 阶段 A 已完成。审批待办页已改为左侧任务列表与右侧审批详情的双栏工作台；审批详情增加计划、执行、证据、报告四阶段导航和预算/来源/截止时间摘要。原单体审批卡已拆分出 `ResearchStageStepper`、`ResearchSummaryAside`、`ResearchPlanPanel`、`ResearchEvidencePanel`、`ResearchReportPanel` 和 `ResearchTimeline`，各阶段共享中性色与单一主色，审批操作使用固定底部操作栏，时间线默认折叠。审批接口异常新增可恢复错误状态，不再从 mounted hook 抛出未处理异常。验证结果为 `vue-tsc` 通过、涉及文件 ESLint error 0、Vite/Nitro 生产构建通过，并完成浏览器空状态和接口异常状态视觉验收。

#### 阶段 B：PostgreSQL 状态中心

- 完成 ResearchRepository 的 PostgreSQL 全接口。
- 迁移 SQLite Job、Event、Checkpoint 和 Approval 数据。
- 实现乐观锁、事件游标和 Outbox。
- 保留 SQLite 作为本地开发模式，不再作为多实例生产状态中心。

验收：迁移前后 Job 数、状态、事件数和 checkpoint 一致；并发更新只有一个成功；容器重启后审批和执行状态 100% 恢复。

2026-09-06 阶段 B 已完成。生产 Compose 已将 Deep Research 的事实状态从挂载磁盘 SQLite 切换为 PostgreSQL，SQLite 仍作为显式的本地开发后端。`PostgresResearchStore` 已覆盖 Job、Event、Checkpoint、恢复扫描和任务列表全接口；Job 保存使用 `version` 条件更新实现乐观锁，阻止审批请求或 Worker 并发覆盖新状态；每次 Job 状态提交会在同一事务写入 Outbox，供下一阶段 Dispatcher 可靠投递。数据库增加租户/状态索引、事件顺序索引、checkpoint 索引和未发布 Outbox 索引。

新增幂等迁移工具 `deploy/migrate_research_sqlite_to_postgres.py`，可迁移 SQLite 中的 Job、Event 和 Checkpoint；事件通过来源键去重，重复执行不会重复导入。当前真实环境迁移结果为 Job 4 条、Event 45 条、Checkpoint 8 条。验证结果：原 Deep Research/生产适配器单元回归 15/15 通过；容器内 PostgreSQL 合约测试 1/1 通过，覆盖保存读取、事件顺序、checkpoint 恢复、可恢复任务扫描、乐观锁冲突和 Outbox 发布标记；生产 Agent 已重建并启动，`/health` 与 `/ready` 均正常，运行时确认使用 `PostgresResearchStore`。

#### 阶段 C：Dispatcher 与独立 Worker

- API 改为保存 Job 后写入 Outbox，不直接 `create_task`。
- 新增 Dispatcher 进程和 Redis Streams/List 队列。
- 新增独立 Research Worker 镜像或启动命令。
- 完成 lease、heartbeat、ACK、retry 和 dead-letter。

验收：至少 3 个 Worker 并行运行；同一 Job 不重复执行；某 Worker 被强制终止后任务可由另一 Worker 接续；审批等待期间 Worker 占用为零。

2026-09-06 阶段 C 已完成。生产运行拓扑已拆分为 1 个 FastAPI Agent、1 个 `ResearchDispatcher` 和 3 个独立 `ResearchWorker`。API 在创建或审批任务后只提交 PostgreSQL 状态与 `research_job_ready` Outbox，不再在 API 事件循环中执行长研究任务；Dispatcher 使用 `FOR UPDATE SKIP LOCKED` 原子领取 Outbox，支持领取超时后由其他 Dispatcher 回收，并将任务投递到 Redis Stream；Worker 通过消费者组获取任务，使用 Redis Lease 与心跳阻止同一 research_id 重复执行，结束后 ACK 并删除消息。

Redis Stream 增加 pending 消息自动认领机制：Worker 异常退出后，超过可见性超时的消息可由其他 Worker 接管。非业务预期异常会重新投递并累计 attempt，超过上限后写入独立 dead-letter stream；已取消、已完成或仍在等待审批的任务直接安全 ACK，不占用执行资源。PostgreSQL 仍是 Job、Event、Checkpoint 的唯一事实来源，Redis 只承担可靠分发和短期执行租约，因此 Redis 消息丢失或 Worker 重启不会污染持久状态。

验证结果：分布式运行时单元回归 18/18 通过；真实 PostgreSQL + Redis 集成测试覆盖 Outbox 投递、消费者组领取、Worker 状态更新、ACK、乐观锁和 checkpoint；在线创建的研究任务由独立 Worker 完成并写入 6 条持久事件；生产环境实际运行 1 个 Dispatcher 和 3 个 Worker；完整生产端到端测试报告 `production-e2e-20260906-195136` 为 15/15 通过。

#### 阶段 D：弹性、治理与可观测性

- 增加租户级公平调度、优先级和队列配额。
- 按队列长度和任务等待时间扩缩 Worker。
- 建立任务吞吐、排队时长、执行时长、审批时长、重试率和恢复率看板。
- 将失败原因分类到模型、检索、外部平台、权限、预算和基础设施。

验收：高负载下普通问答不被批量研究任务拖垮；单租户无法占满全部 Worker；所有失败均能关联 research_id、task_id、worker_id 和 trace_id。

2026-09-06 阶段 D 已完成第一版生产治理闭环。`ResearchRequest` 增加 0—9 级优先级；PostgreSQL Outbox 同步保存 tenant_id 和 priority，Dispatcher 使用按租户分组的 `row_number`、租户单轮配额以及优先级排序领取任务，使每轮投递先在租户之间公平轮转，再在租户内部优先处理高优先级任务，避免单个租户的大批任务长期占满队列。

新增管理员运行监控接口 `GET /api/admin/research/runtime`，仅管理员可访问。接口汇总 PostgreSQL 中各状态 Job 数、未发布 Outbox 数、最老等待时间和各租户等待量，以及 Redis Stream 队列深度、活跃 Worker 数、累计入队/ACK/重试/死信数和推荐 Worker 数。Worker 每轮消费写入带过期清理的心跳集合，因此管理端看到的是近期真实存活 Worker，而不是静态配置值。

研究失败新增 `failure_category`，按 permission、budget、retrieval、external_platform、model、infrastructure 和 application 分类，并写入失败事件，便于按故障域统计和告警。新增 `deploy/scale_research_workers.ps1`：管理员设置 `AGENT_JWT` 后可单次执行扩缩，也可使用 `-Watch` 持续根据队列推荐值调用 Docker Compose 调整 Worker 副本数；默认限制在 1—10 个 Worker，生产 Compose 初始运行 3 个。

验证结果：阶段 D 单元回归 16/16 通过；真实 PostgreSQL + Redis 集成测试 3/3 通过，其中公平调度用两个租户、多优先级任务验证每个租户单轮只领取一个且分别选择最高优先级任务；完整生产端到端测试新增管理员运行治理检查后为 16/16 通过，报告为 `production-e2e-20260906-200113`。当前 Agent、Dispatcher、3 个 Worker、PostgreSQL、Redis、Web 和 Milvus 体系均已在线运行。

### 23.13 测试计划与发布门禁

需要增加以下自动化测试：

- 两个不同 research_id 并行运行，状态和 Evidence 互不污染。
- 一个任务等待审批时，其他任务可继续完成。
- 重复审批请求不重复投递或执行。
- 两个 Worker 同时领取同一 Job 时只有一个获得 lease。
- Worker 在工具调用前、调用后、保存 checkpoint 前后崩溃的恢复测试。
- Redis 暂时不可用、PostgreSQL 短暂断连和消息重复投递测试。
- SSE 重连使用 Last-Event-ID 补齐事件，事件无丢失、无重复展示。
- 租户并发上限、公平调度和优先级测试。
- 前端计划、执行、证据、报告四阶段视觉回归和交互测试。
- 键盘操作、对比度、非颜色状态表达和移动端布局测试。

发布门禁建议设置为：审批状态恢复成功率 100%；跨任务污染数 0；重复 Job 执行数 0；越权证据数 0；Worker 故障恢复成功率 100%；事件连续性 100%；前端 typecheck/build 通过；关键审批路径 E2E 全部通过。

### 23.14 预期收益

完成升级后，Deep Research 的审批等待不会占用执行资源，任意 Worker 都能从持久 checkpoint 接续任务；单个 Worker 故障不会导致任务永久丢失；多个租户和多个研究任务可以公平并行执行。前端从“多颜色、长表单式审批卡”转为“中性研究工作台”，用户能够快速判断当前阶段、需要做出的决策和下一步结果，同时保留证据、审批和事件的完整可追溯性。

### 23.15 阶段 A 当前实施记录

2026-09-06 已完成 Deep Research 前端视觉收敛的第一批实现：审批待办页由纵向卡片堆叠改为“待办列表 + 详情工作区”的双栏结构；审批详情增加计划、执行、证据、报告四阶段导航，并增加独立的研究摘要侧栏，集中显示状态、计划版本、任务数、检索预算、并行数、知识来源和审批截止时间。

2026-09-07 完成 Research 计划与执行可视化升级。计划审批卡改为单向阅读结构：研究目标位于最上方，其下只保留一个“当前状态”区域，集中展示总预算、并行任务数和知识来源；研究子任务居中展开；审批意见与批准、保存、重新规划、拒绝操作固定在内容最下方，删除了重复预算和来源表单。Deep Research Planner 不再只按分号拆句：普通研究目标会生成“多源召回 → 长文档/表格结构化提取 → 对称比较与计算 → 证据覆盖和冲突核验 → 带引用报告生成”五段式依赖计划。每个任务保存 purpose、source_scope、planned_tools、expected_output、verification_steps、acceptance_criteria 和 dependencies，审批者能在执行前核验检索范围、计划工具、产物和证据门禁。

问答页右上角新增 Agent 执行轨迹窗口。普通问答展示问题理解、权限过滤与检索、工具调用、证据门禁、答案生成和完成/失败状态；Deep Research 展示当前审批或执行阶段、子任务完成数、各任务摘要与计划工具。Research 审批卡每次轮询或决策后发布最新任务状态，轨迹窗口与持久化 Research Job 同步，不依赖一份孤立的前端临时状态。

2026-09-07 完成第二轮 Research 决策与报告交付优化。计划页将研究目标改为独立内容模块，并把当前状态、检索预算、并行任务数、知识来源拆成四个可快速扫描的信息卡；任务草案仍位于中部，但计划阶段不再直接暴露整页编辑表单。审批区只保留“同意计划并开始”“提出修改”“放弃此次研究”三个决策按钮：提出修改后通过独立对话框收集要求并生成新版本计划，放弃操作需要二次确认且仅取消当前 `research_id`。右上角 Agent 状态增加无需展开即可看到的整体进度条和百分比，展开后仍可查看完整任务与工具轨迹。

正式报告生成器由子任务证据清单升级为标准研究报告结构，包含研究目标、执行摘要、研究范围与方法、分任务核心发现、结构化对比表、证据质量检查、局限性与风险以及去重参考资料。报告最终批准后，结果区直接提供 PDF、Word（DOCX）和 Markdown 三种下载入口；Web 下载代理继续透传当前用户身份，Agent 导出接口再次校验任务所有权、完成状态及批准版本，避免未批准草稿或跨用户报告被导出。

2026-09-07 完成 Deep Research Agentic 链路替换；2026-09-22 将生产推理模型统一更新为 `deepseek-v4.1-flash`。生产环境启用 `RESEARCH_LLM_PLANNING_ENABLED`、`RESEARCH_AGENT_LOOP_ENABLED` 和 `RESEARCH_LLM_REPORT_ENABLED`。规划阶段由模型根据研究目标、用户修改意见、已批准知识来源和可用工具动态生成 3—7 个任务的有界 DAG；输出经过 Pydantic、工具白名单、来源白名单、依赖顺序、并行度和总预算校验，异常时才回退到确定性五步计划。

每个 Research Worker 现在执行独立的有界 ReAct 循环：模型观察当前任务、依赖任务证据和工具 schema，动态选择 `search_documents`、`get_document`、`search_tables`、`calculate`、`compare_evidence`、`web_research` 或 `generate_report`；每个调用继续经过参数校验、超时、权限上下文和文档 ACL 过滤。工具结果被标准化为 Evidence，实际工具名、成功状态、耗时和证据数写入任务 `tool_trace`，前端任务区及右上角 Agent 轨迹显示真实调用而非计划占位。达到任务预算、循环步数或证据充分条件后停止；无有效证据时仅允许在批准范围内执行一次确定性检索降级。

综合阶段改为由模型基于已持久化且通过权限与证据门禁的材料撰写正式 Markdown 报告。输入证据设有总字符预算，提示词要求综合而非逐条复制，并强制事实引用 `[证据 evidence_id]`；生成后检查报告长度、章节结构和引用 ID 白名单，发现未知引用或模型异常时回退到结构化确定性报告。新增 Agentic Research 专项测试覆盖动态计划边界和报告引用约束；本轮 Research 专项回归为 17/17 通过。

审批卡取消整卡绿色背景以及普通流程中的大面积黄色提示，统一使用中性背景、低对比边框和单一主色。绿色不再承担页面主题色；黄色只保留给真正的超时状态；红色只用于证据冲突、失败和拒绝等风险场景。计划重规划、补充检索等次要操作降为 neutral outline，批准类主操作统一使用 primary，拒绝类操作继续使用 error ghost。

本批新增 `ResearchStageStepper.vue` 和 `ResearchSummaryAside.vue`，将阶段表达和摘要信息从原审批卡中解耦。原有后端接口、审批幂等键、状态轮询和权限判断保持不变，降低纯视觉升级对业务链路的影响。验证结果：`pnpm --dir web typecheck` 通过；数据库迁移通过；Vite 生产构建成功生成 `web/.output`。后续阶段 A 增量可继续把计划、执行、证据、报告和时间线拆为独立面板，并补充浏览器视觉回归测试。

### 23.16 在线问答修复与向量检索复验（2026-09-07）

完整 12 项在线问答回归首次得到 10/12，通过项覆盖意图分类、向量/BM25/混合检索、Research 编排、表格交互、工具说明、权限、不确定性、答案格式和性能基线。两项失败均为评测客户端固定 120 秒超时，不是 DashScope 403 或服务崩溃；报告为 `deploy/test-reports/online-qa-20260907-005036.{json,html}`。评测器随后增加 `--timeout-seconds` 参数并将默认值调整为 180 秒，继续记录实际总耗时，不以放宽超时替代性能分析；同时使用 nearest-rank 规则修正小样本 P95 计算。

该轮日志发现生产 Agent 的 hybrid 检索连接 `host.docker.internal:19530` 失败后退化到 BM25。根因是 `data-persistence/docker-compose.yml` 中的 Milvus、etcd 和 MinIO 未随业务 Compose 启动，而非检索代码或地址错误。恢复向量基础设施后，从 Agent 容器连接 19530 成功；定向在线复验中检索返回 5 条证据、检索耗时 2.817 秒，未出现新的 `VECTOR_SEARCH_FALLBACK`。`deploy/start-bank-agent.ps1` 已改为先启动向量基础设施，再启动业务服务，并在打开前端前同时检查 19530 端口、Agent ready 状态和 `retrieval_ready`，避免日常启动后发生静默降级。

引用溯源用例原问题未指定具体事实，模型合理请求澄清却被评测器判失败。用例已改为可唯一核验的“NSFR 最低持续监管要求”，定向真实在线复验 1/1 通过：答案正确返回至少 100%，质量分 1.0，引用 1 条，总耗时 25.82 秒；报告为 `deploy/test-reports/online-qa-20260907-012417.{json,html}`。对比证据门禁也支持同一实体两个指标由一个明确比较查询覆盖，同时继续要求指标、数值和统计对象真实出现在证据中；相关 Evidence Gate 单元测试 19/19 通过。

## 24. 多模态金融 Agentic RAG 后续升级计划

### 24.1 产品定位与核心优势

多模态升级不等同于“给扫描 PDF 加一个 OCR 接口”。金融文档中的重要事实经常同时分布在正文、脚注、表格、折线图、柱状图、流程图、印章和页面版式中；仅提取纯文本会丢失表头层级、单位、时间轴、图例、上下文归属和跨页关系。后续目标是将项目升级为**权限感知、版面感知、证据可追溯的多模态金融 Agentic RAG**。

核心优势应集中在以下五点：

1. **面向金融文档，而非通用看图问答。**重点处理财报、监管报告、研究报告和制度文件中的复杂表格、图表、脚注、指标口径与跨页结构。
2. **Agent 按需调用视觉能力。**普通文本问题不调用昂贵视觉模型；只有文本证据不足、查询明确涉及图表/扫描页或证据门禁发现字段缺失时，才触发页面定位、局部裁剪、视觉理解和结果校验。
3. **文本、表格、图表形成统一证据链。**回答中的每个关键数值都能关联文档、页码、区域坐标、图表/表格编号、原始截图和解析方式，而不是只给出整份 PDF 链接。
4. **沿用现有权限隔离。**多模态页面、裁剪图、OCR 文本、图表结构和向量都继承原文档 ACL；权限过滤发生在检索和模型上下文构建之前，临时图片使用短时访问地址并记录审计。
5. **成本、质量与隐私可治理。**按文档密级、页面类型和置信度路由到本地模型或云端视觉模型；缓存页面级结果，避免每次问答重复识别，并通过专项评测衡量数值、单位、表格和引用准确率。

### 24.2 目标能力范围

| 能力 | 用户价值 | 典型金融场景 |
| --- | --- | --- |
| 扫描件理解 | 无文本层的 PDF 也可检索 | 扫描版制度、历史年报、盖章文件 |
| 版面结构恢复 | 保留标题、分栏、脚注和阅读顺序 | 双栏监管报告、跨页章节 |
| 复杂表格重建 | 按单元格、表头、单位和期间检索 | 资产负债表、资本充足率表、附注 |
| 图表语义与数值抽取 | 回答趋势、峰值、同比和异常点 | LCR/NSFR 趋势图、风险敞口柱状图 |
| 图文联合检索 | 同时使用正文解释和图表数据 | “指标下降原因及对应季度变化” |
| 页面级问答 | 用户可圈选图片或页面区域提问 | 划词/框选图表追问 |
| 多模态报告生成 | 报告可引用并嵌入获批图表 | Deep Research 对比报告 |
| 视觉证据核验 | 降低 OCR 错数、错单位和错列 | 金额、百分比、负号、合并单元格核对 |

首期不建议覆盖视频、语音或实时摄像头；这些能力与企业知识库主场景关系较弱，会分散数据治理和评测资源。多模态第一阶段应聚焦 PDF 页面、图片、表格和图表。

### 24.3 总体架构

```text
本地文件 / Confluence / 飞书 / 用户附件
    |
    v
原始文件与 ACL 登记
    |
    v
页面渲染与类型检测
    |-- 原生文本页 ------> 版面解析
    |-- 扫描页 ----------> OCR / 视觉文字识别
    |-- 表格区域 --------> 表格结构恢复与单元格校验
    `-- 图表区域 --------> 图例、坐标轴、数据点与趋势抽取
    |
    v
统一 Multimodal Document IR
    |-- TextBlock / TableBlock / ChartBlock / FigureBlock
    |-- page + bbox + parent_id + source_id + ACL
    `-- 原始截图 + 结构化内容 + 置信度 + 解析版本
    |
    v
多索引构建
    |-- 文本与图表描述向量
    |-- BM25 关键词索引
    |-- 表格字段/单元格索引
    `-- 页面/图片视觉向量（按需）
    |
    v
权限过滤后的多路候选召回
    |
    v
跨模态重排、父子聚合与证据门禁
    |
    v
Agent 按需调用视觉工具进行二次确认
    |
    v
带页码、区域截图、表格单元格和来源链接的回答/研究报告
```

### 24.4 统一多模态文档模型

在现有 Document IR、TableIR 和 Chunk 之上增加统一的 `MultimodalBlock`，避免 OCR、表格和图片各自形成无法关联的数据孤岛。推荐字段包括：

- 身份字段：`tenant_id`、`doc_id`、`source_id`、`page_no`、`block_id`、`parent_id`、`content_hash`。
- 类型字段：`text`、`table`、`chart`、`figure`、`formula`、`footnote`、`header_footer`。
- 空间字段：页面宽高、`bbox`、阅读顺序、跨页关系和相邻块 ID。
- 内容字段：原始文本、规范化文本、Markdown 表格、单元格矩阵、图表标题、图例、坐标轴、数据序列和视觉摘要。
- 溯源字段：原文件地址、页面截图地址、区域裁剪地址、解析器、模型版本、时间和置信度。
- 权限字段：文档 ACL 快照标识和密级；块级数据默认只收紧权限，不能扩大原文权限。

同一个表格或图表同时保存三种表示：原始区域图用于人工核验，结构化 JSON 用于计算和精确过滤，自然语言描述用于语义检索。回答引用必须指向共同的 `block_id`，从而在页面上实现“查看原图—查看结构化值—查看模型解释”的闭环。

### 24.5 多模态解析与索引流程

1. 文件接入后先完成病毒检查、格式校验、内容哈希、来源登记与 ACL 快照。
2. PDF 按页渲染，检测原生文本覆盖率、图片比例、表格/图表区域和页面旋转；普通文本页不调用视觉模型。
3. 扫描页先走本地 OCR；低置信度、复杂版面或策略允许的页面再送视觉模型，敏感文档默认留在本地。
4. 表格恢复表头层级、合并单元格、行列坐标、单位、期间和脚注；跨页表根据重复表头与列对齐合并。
5. 图表抽取标题、指标、图例、时间轴、单位、数据点和趋势描述；无法可靠读数时只保留趋势结论并标记“不支持精确数值”。
6. 视觉结果与 PDF 原生文本对齐；数值、单位或实体冲突时保留两个候选并降低置信度，不静默覆盖。
7. 生成语义子块和父级页面/章节块；表格按指标或行组建子块，图表按数据系列和说明建子块。
8. 分别写入文本、表格与可选视觉索引，并绑定同一 ACL、`doc_id`、`page_no` 和 `block_id`。
9. 同一文件内容哈希未变化时复用解析结果；模型或解析器升级时按版本执行增量重解析。

### 24.6 Agent 工具与执行链路

建议在现有八工具基础上逐步增加以下多模态工具，而不是把整页图片直接塞给主模型：

| 工具 | 输入 | 输出 | 作用 |
| --- | --- | --- | --- |
| `locate_visual_evidence` | query、doc/page 范围、ACL 上下文 | 相关页面与区域候选 | 先定位，避免全文件视觉推理 |
| `inspect_page_region` | doc_id、page、bbox、question | 区域解释、置信度、证据 ID | 对图表或扫描区域二次理解 |
| `extract_table_cells` | table_block_id、指标、期间 | 单元格值、表头路径、单位、坐标 | 提供可计算的精确表格数据 |
| `extract_chart_series` | chart_block_id、目标系列 | 数据点/趋势、坐标轴、置信度 | 读取图表趋势与有限数值 |
| `verify_numeric_evidence` | 候选数值、相关块 | 一致/冲突、推荐值、理由 | 在生成答案前核验数值和单位 |
| `render_citation_snapshot` | evidence_id | 带高亮的安全裁剪图 | 给用户展示可视化溯源 |

在线问答推荐链路为：先执行权限过滤后的文本、表格和视觉描述联合召回；若证据已经包含可靠结构化值则直接回答；若证据门禁发现数值缺失、图表引用未核验或 OCR 置信度过低，Agent 才调用区域视觉工具；工具结果再次进入数值校验和证据门禁。这样能让视觉模型成为“受控工具”，而不是绕过检索、权限和引用规则的第二套问答系统。

Deep Research 可以在计划中明确生成“定位相关图表—抽取目标序列—与表格/正文交叉验证—检查统计口径—生成比较表”的依赖任务。涉及大量页面时，Worker 并行处理不同文档，但同一个图表的抽取与校验保持顺序依赖；每次外部视觉调用计入预算，并在超出批准页数或新增外部来源前触发已有审批机制。

### 24.7 检索、重排与回答策略

- 查询理解识别 `chart_intent`、`table_intent`、`layout_intent` 和 `exact_numeric_intent`，但不只依赖分类结果；文本召回不足也可触发视觉补检。
- 第一阶段并行召回正文、表格描述和图表描述；仅在图片语义检索有明确收益后再增加视觉向量索引，避免过早引入高成本索引。
- 重排特征加入模态类型、页面邻近度、标题归属、表头路径、单位匹配、时间范围、OCR 置信度和 ACL 一致性。
- Parent-Child 聚合以精确子块命中为入口，补齐同页标题、脚注、正文解释以及所属章节；不能只返回孤立图表描述。
- 精确数值问题优先使用结构化单元格或经校验的数据点；视觉模型的自然语言描述不能直接覆盖结构化值。
- 回答必须区分“图中明确数值”“根据坐标近似读取”和“仅能判断趋势”，防止把估计值包装成确定事实。
- 引用卡显示来源、页码、区域类型、置信度和“查看原图”；对表格引用可高亮目标单元格，对图表引用高亮对应图例或数据区域。

### 24.8 权限、隐私与安全设计

1. 页面图片、区域裁剪、OCR 文本和视觉向量全部继承源文档 ACL，并使用 `tenant_id + doc_id` 作为命名空间。
2. 在页面定位和向量召回阶段先注入授权 `doc_ids`，未授权页面不能成为候选，更不能发送给外部视觉模型。
3. 文档分为 `public/internal/confidential/restricted` 等密级；高密级默认只允许本地 OCR/视觉运行时，外发必须有租户级策略和审计授权。
4. 云端调用前只裁剪必要区域，并可对姓名、账号、身份证号等敏感字段先脱敏；禁止发送整份文档作为便利性捷径。
5. 临时截图使用短时签名地址或受控代理，不公开对象存储路径；导出报告前再次检查引用权限。
6. 审计记录调用者、文档、页码、区域、模型、用途、耗时和 token/费用，不记录不必要的图片正文。
7. ACL 变更或远端权限同步后，原始块、派生 OCR、视觉摘要、缓存和截图访问权限必须同步失效。

### 24.9 质量评测体系

多模态能力不能只用“模型看起来回答正确”验收。建议建立四层评测集：

| 层级 | 核心指标 | 说明 |
| --- | --- | --- |
| 解析层 | OCR CER/WER、版面阅读顺序、表格 TEDS、单元格准确率 | 判断是否正确还原页面 |
| 检索层 | Recall@K、MRR、模态召回率、证据页/区域命中率 | 判断正确页面和区域是否被找到 |
| 推理层 | 数值准确率、单位准确率、趋势判断、跨模态一致率 | 判断是否正确使用表格和图表 |
| 产品层 | 引用可点击率、原图核验成功率、用户采纳率、P95 延迟、单问成本 | 判断能力是否真正可用 |

专项黄金集至少覆盖：扫描中文制度、双栏英文报告、跨页表、合并表头、负数/括号金额、百分比与基点、折线/柱状/堆叠图、多图例、脚注修正、正文与图表冲突、无权限图片和低分辨率页面。每个样本保存期望文档、页码、bbox、单元格/数据点、答案、单位、允许误差和权限主体。

发布门禁建议为：未授权视觉证据数为 0；精确数值题不允许引用无置信度的视觉描述；表格关键单元格准确率不低于 95%；引用区域命中率不低于 90%；云端视觉外发策略违规数为 0；多模态链路 P95 和单问成本不超过配置预算。指标阈值需以首批真实数据基线校准，不能在没有评测报告时对外宣称达到。

### 24.10 分阶段实施计划

#### 阶段 M1：统一 IR 与页面级证据（2—3 周）

- 增加 MultimodalBlock、页面 bbox、截图和解析版本字段。
- 将现有 PDF/OCR/TableIR 接入统一证据模型。
- 实现页面预览、区域高亮与 ACL 继承。
- 建立 100—200 页小型金融页面黄金集。

验收：原有文本检索无回归；所有表格证据可定位到页和区域；不同用户无法访问对方截图；解析结果可按版本增量重建。

#### 阶段 M2：复杂表格与扫描件（3—4 周）

- 接入本地 OCR 与可配置视觉 API 路由。
- 完成跨页表、合并表头、单位/期间恢复和单元格检索。
- 新增 `extract_table_cells` 与 `verify_numeric_evidence`。
- 在真实财报和监管报告上建立数值问答回归集。

验收：关键单元格准确率达到设定门禁；金额、比例、负号和单位错误可被校验发现；敏感文档不发生未授权外发。

#### 阶段 M3：图表理解与跨模态检索（3—5 周）

- 检测并索引图表标题、图例、坐标轴、系列和趋势描述。
- 新增区域定位、图表序列抽取与可视化引用工具。
- 实现正文—表格—图表的联合重排和同页/同章节聚合。
- 支持用户上传或框选图表直接提问。

验收：黄金集证据区域命中率达到目标；趋势题、峰值题和跨模态对比题通过；近似读取在答案中明确标记误差和置信度。

#### 阶段 M4：Deep Research 与生产治理（2—3 周）

- Planner 能拆解多模态任务并估算页面数、模型调用和费用。
- Worker 并行执行页面任务，checkpoint 保存每个区域处理状态。
- 增加视觉调用审批、预算、缓存、重试、降级和监控。
- 报告支持插入获批图表及带页码的可视化引用。

验收：Worker 中断后不重复计费或污染证据；超预算调用必须审批；报告中的图片、数字和文字引用一致；多租户并发下普通问答不被批量视觉任务拖慢。

### 24.11 推荐技术策略与取舍

- **模型策略：**优先采用“本地页面检测/基础 OCR + 云端视觉模型疑难页复核”的级联方案。若企业数据禁止外发，可替换为本地部署的文档视觉模型，而不改变工具和 IR 契约。
- **存储策略：**原文件与页面图进入对象存储，结构化块和审计进入 PostgreSQL，向量进入 Milvus，短时任务和缓存进入 Redis；不要把大图片直接存进数据库或消息队列。
- **成本策略：**按内容哈希缓存页面和区域结果，先定位后裁剪，只处理命中页；同一解析版本不重复调用模型。
- **可靠性策略：**所有视觉输出都带模型版本、置信度和原始坐标；低置信度结果进入二次模型/人工复核，不直接成为确定性答案。
- **兼容策略：**多模态能力通过统一 Evidence 接口接入现有 Agent、审批、ACL、引用和评测体系，避免重写现有 RAG 主链路。

### 24.12 最终产品形态

升级完成后，用户不仅能问“报告中 LCR 是多少”，还可以问“比较两份监管报告图表中的 LCR 与 NSFR 趋势，核对表格数值和脚注口径，并生成带原图证据的报告”。系统先在权限范围内定位正文、表格和图表，再由 Agent 选择必要工具完成数值抽取、计算、冲突核验和引用生成；用户可点击答案中的证据直接查看被高亮的页面区域。该形态把当前项目的 Agentic RAG、权限隔离、结构化检索、Deep Research 和生产治理连成一条统一链路，是比单纯“支持图片问答”更清晰、更难替代的核心优势。

## 25. 后端平台化与 Agent 基础设施升级计划

### 25.1 当前成熟度判断

当前项目并非只有 Agent Demo：已经具备 FastAPI API、JWT/RBAC、文档 ACL、Redis 流量治理、PostgreSQL Research 状态、Outbox、Redis Stream、Dispatcher、独立 Worker、checkpoint、审批幂等和容器化部署。不过后端各领域成熟度不一致：Deep Research 已接近生产化任务系统，而普通会话、长期记忆、部分审计和权限数据仍保留 SQLite 或进程内实现；文档入库、索引更新、文件对象、连接器同步和统一运维也没有全部达到 Research 链路的可靠性标准。

因此后续不应盲目把所有代码拆成微服务，而应先建设一个**模块化单体 API + 可靠异步任务平面 + 统一数据与治理底座**。业务边界稳定、容量或故障域确有独立需求后，再把 Ingestion、Research 或 Connector Worker 拆成独立服务。这样既能避免 Agent 能力“头重脚轻”，也不会为了架构图好看而增加分布式复杂度。

### 25.2 后端目标架构

```text
Web / 第三方客户端
    |
API Gateway / BFF
    |-- TLS、CORS、请求大小、限流、Request ID
    |-- JWT 校验、租户解析、用户与角色上下文
    `-- 统一错误码、版本路由和审计入口
    |
FastAPI 模块化应用层
    |-- Identity & ACL
    |-- Conversation & Memory
    |-- Knowledge & Document
    |-- Agent & Tool Execution
    |-- Research & Approval
    |-- Feedback & Evaluation
    `-- Admin & Operations
    |
领域服务与可靠任务平面
    |-- Ingestion Job / Connector Sync Job
    |-- Embedding & Index Job
    |-- Research Job
    |-- Export Job / Evaluation Job
    `-- Outbox -> Dispatcher -> Redis Stream -> Worker
    |
统一数据底座
    |-- PostgreSQL：业务事实、状态、ACL、审计、记忆元数据
    |-- Object Storage：原文件、页面图、导出物、临时附件
    |-- Milvus：向量与多模态索引
    |-- Redis：缓存、限流、租约、Stream 和短时状态
    `-- BM25/OpenSearch（按规模演进）：关键词与过滤检索
    |
可观测与治理
    |-- Metrics / Logs / Traces
    |-- SLO、告警、成本、模型与工具调用审计
    `-- 备份恢复、迁移、密钥、数据保留和删除传播
```

### 25.3 优先补齐的核心领域

#### 1. 统一身份、租户与权限中心

- 将用户、部门、角色、文档 ACL、连接器身份映射和权限版本统一迁移到 PostgreSQL。
- 每个业务实体强制包含 `tenant_id`；Repository 默认带租户条件，避免开发者漏写过滤。
- JWT 只承担身份声明，数据库保存角色和权限事实；高风险管理操作支持权限版本校验和强制重新认证。
- 建立 `ACL_CHANGED` 领域事件，使 BM25、Milvus、缓存、附件预览和多模态派生数据同步失效。
- 远端 Confluence/飞书权限同步失败时默认拒绝扩大访问范围，并保留最后成功版本、差异和告警。
- 管理员查看全部文档也必须经过显式管理权限和审计，不能使用代码中的万能绕过开关。

#### 2. 知识库与文件生命周期服务

- 用 PostgreSQL 管理 Document、DocumentVersion、Source、IngestionJob、IndexVersion、SyncCursor 和 DeletionTombstone。
- 原文件、页面截图、解析产物和导出文件进入 MinIO/S3 兼容对象存储；数据库只保存元数据和对象键。
- 上传采用初始化、分片/直传、完成确认三阶段，支持大小校验、MIME 检查、内容哈希、病毒扫描和重复文件检测。
- 明确状态机：`uploaded -> validating -> parsing -> indexing -> active`，失败状态包含可重试原因；只有 active 版本能进入在线检索。
- 文档更新使用新版本建索引，验证成功后原子切换 active index；删除先生成 tombstone，再清除 BM25、Milvus、缓存、对象和派生内容。
- 页面展示索引进度、失败步骤和重试入口，避免用户上传后只能猜测“是否入库成功”。

#### 3. 普通会话、记忆和审计生产化

- 将普通会话、消息、摘要、用户画像、语义记忆、反馈和审计从 SQLite/内存迁移到 PostgreSQL。
- 会话与消息使用服务端生成 ID、递增序号和乐观锁，保证重试、刷新和多标签页下不重复写入或覆盖。
- 长期记忆保留用户级命名空间、来源消息、提取模型、置信度、版本、过期时间和删除原因。
- 摘要生成、语义记忆抽取和遗忘任务改为异步 Job，不阻塞问答主链路；读取时按用户、租户与用途过滤。
- 审计分为安全审计、业务事件和模型/工具执行事件，保存必要元数据，避免日志系统承担业务事实存储。
- 支持用户清除会话、导出个人数据和删除长期记忆，并保证缓存、向量和备份保留策略一致。

#### 4. 通用任务中心

现有 Research 的 Outbox、Dispatcher、Redis Stream、lease、heartbeat、retry 和 dead-letter 应抽象为通用 Job 平台，供文档解析、向量化、连接器同步、报告导出、记忆压缩和离线评测复用。

统一 Job 至少包含：`job_id`、`tenant_id`、`job_type`、`resource_id`、`status`、`priority`、`progress`、`checkpoint`、`attempt`、`idempotency_key`、`worker_id`、`trace_id`、`error_category` 和时间字段。API 只负责事务内保存业务状态和 Outbox；Dispatcher 投递；Worker 执行；PostgreSQL 作为事实来源，Redis 不作为最终状态数据库。

任务中心必须支持：

- 同一文件版本或同步游标的幂等执行。
- 指数退避、最大重试、死信队列和管理员重放。
- 取消、暂停、继续和 checkpoint 恢复。
- 租户公平调度、优先级、并发配额和资源型队列隔离。
- Worker 崩溃接管和重复消息安全消费。
- 进度 SSE、断线续传和前端状态恢复。
- 对外 API 请求与后台 Job 的 trace 关联。

#### 5. API 契约与应用层治理

- 所有写接口支持 `Idempotency-Key`；创建会话、上传完成、审批、反馈和导出重试不会产生重复实体。
- 列表接口统一 cursor 分页、过滤、排序和字段投影，避免数据量增大后 offset 性能退化。
- 统一错误结构：`code`、`message`、`request_id`、`details`、`retryable`，前端不解析随意拼接的异常文本。
- OpenAPI 按版本发布；请求/响应模型与数据库模型分离，禁止将内部字段直接暴露给前端。
- 统一超时、取消传播和资源清理；客户端断开后停止不必要的普通问答生成，但持久 Research Job 根据策略继续执行。
- 外部 LLM、Embedding、Confluence、飞书和 OCR 使用适配器接口、连接池、超时、有限重试、熔断和降级策略。
- Tool 输入使用 Pydantic/JSON Schema 严格校验，输出采用尺寸上限和对象引用，禁止超大 JSON 直接进入上下文或 HTTP 响应。

### 25.4 数据一致性设计

后端完善的重点不是“多建几个表”，而是定义跨 PostgreSQL、Milvus、BM25、对象存储和 Redis 的一致性边界：

1. PostgreSQL 保存业务事实和状态，不尝试让向量库成为主数据库。
2. 业务状态与 Outbox 在同一事务提交，防止数据库写成功但消息丢失。
3. Worker 使用稳定幂等键写派生结果；重复投递不会重复建索引或重复扣费。
4. 索引采用版本号和别名/active pointer；新索引构建完成并验收后再切换，失败不影响旧版本查询。
5. 删除采用 tombstone 和补偿任务，持续检查对象、关键词索引、向量、缓存和派生证据是否全部清除。
6. ACL 使用版本号；检索缓存键必须包含 `tenant_id + user/permission fingerprint + index_version`，权限变化后旧缓存自然失效。
7. 对账任务定期比较 PostgreSQL 文档版本、Milvus entity、BM25 索引和对象存储，发现孤儿或缺失数据后修复并告警。

### 25.5 高并发与性能治理

- API 层保持无状态，可运行多个 Uvicorn Worker/容器；本地全局变量不得保存用户会话或任务事实。
- 使用异步 HTTP Client 和数据库连接池；CPU 密集型解析、Embedding 和导出必须进入独立 Worker。
- 普通问答、Research、Ingestion 和 Connector Sync 使用不同并发池或队列，避免大任务占满在线请求资源。
- 对热点权限白名单、文档元数据和安全可缓存的检索结果使用 Redis，但缓存键必须包含权限指纹和索引版本。
- 流式回答建立背压和慢客户端上限；服务端记录真实 provider TTFT、首个 SSE 事件、首个答案 token 和总耗时。
- 为 LLM、Embedding、Milvus、PostgreSQL 和外部连接器分别设置 timeout、bulkhead 和熔断，避免单个依赖拖垮整个服务。
- 以租户和用户维度执行 RPM、并发、token、Research 预算和上传容量限制，并返回可解释的重试时间。
- 性能目标按接口分层，不能用一个总 P95 混合 `/health`、普通问答和 Deep Research。

建议首版 SLO：非生成类 API P95 小于 300ms；普通问答首个进度事件 P95 小于 500ms；检索 P95 小于 3s；服务月可用性不低于 99.9%；Research Job 接受后 2s 内持久化并可查询；权限过滤漏放数为 0。生成耗时和真实 TTFT 需要基于模型供应商实测建立独立基线。

### 25.6 可观测性、运维与安全

- 使用统一 `request_id / trace_id / session_id / job_id / research_id / tool_call_id` 贯穿 API、队列、Worker、数据库和模型调用。
- 指标覆盖请求量、错误率、延迟、连接池、队列长度、任务等待、重试/死信、检索降级、模型 token/费用、缓存命中和 ACL 拒绝。
- 日志采用结构化 JSON 并进行 PII/密钥脱敏；Prompt 与证据全文默认不写普通日志，需要专项授权才能采样。
- 接入 OpenTelemetry；开发环境可使用轻量看板，生产可对接 Prometheus/Grafana、Loki/ELK 和 Tempo/Jaeger。
- 健康检查分为 liveness、readiness 和 dependency status；Milvus 故障导致 hybrid 降级时不能仍显示“完整检索正常”。
- 建立数据库与对象存储备份、恢复演练、迁移回滚和 RPO/RTO；只声明“有备份”不算验收完成。
- 密钥进入 Docker Secret、系统密钥管理或企业 Vault，不保存在仓库和镜像；建立轮换、最小权限和泄露响应流程。
- 管理后台增加任务重放、死信、同步游标、索引版本、依赖状态、成本和审计查询，但危险操作需要二次确认和权限校验。

### 25.7 后端测试金字塔与发布门禁

| 层级 | 必测内容 |
| --- | --- |
| 单元测试 | 状态机、权限策略、错误映射、幂等键、缓存键、领域规则 |
| Repository 合约测试 | PostgreSQL 各实现的一致行为、租户过滤、乐观锁和事务回滚 |
| 集成测试 | PostgreSQL、Redis、Milvus、MinIO、BM25 与 Worker 的真实容器交互 |
| 契约测试 | Web-BFF-Agent、Tool、Connector、LLM Adapter 的请求响应兼容性 |
| 故障注入 | Worker 崩溃、重复消息、Redis/Milvus 短断、模型超时、数据库连接耗尽 |
| 安全测试 | 越权访问、对象 ID 枚举、恶意文件、提示注入、SSRF、日志泄密 |
| 性能测试 | API、SSE、上传、检索、任务队列和多租户公平性 |
| 数据恢复测试 | 备份恢复、索引重建、删除传播和对账修复 |

发布门禁至少包括：跨租户数据泄露 0；重复请求产生的重复业务实体 0；未处理死信 0；数据库迁移可回滚；关键 Repository 合约全部通过；Worker 崩溃恢复成功率 100%；删除传播无残留；依赖降级状态可观测；非生成 API、检索和流式首事件均满足各自性能基线。

### 25.8 分阶段实施顺序

#### 阶段 B1：统一生产数据底座（3—4 周，最高优先级）

- 会话、消息、长期记忆、权限和审计迁移到 PostgreSQL。
- 引入数据库迁移工具、Repository 契约和连接池。
- 引入 MinIO/S3 对象存储，接管原文件、页面图和导出物。
- 所有核心实体补齐 tenant、version、created/updated 和软删除/墓碑语义。

验收：生产模式不依赖 SQLite 保存核心事实；多实例读取一致；迁移可重复、可回滚；文件和元数据可备份恢复。

2026-09-22 阶段 B1 已完成第一版生产替换。新增 `002_platform.sql`，将用户、部门、文档 ACL、普通问答审计、会话摘要、用户长期记忆、文档版本、同步游标、删除墓碑和通用任务状态统一纳入 PostgreSQL，并保留显式 SQLite 适配器作为单元测试和本地轻量开发模式。生产 Compose 已启用 PostgreSQL 权限、会话与记忆适配器；管理员用户和部门操作自动限定当前租户，普通检索仍在候选召回前生成授权文档白名单。

新增独立 MinIO 对象存储服务，原始上传文件使用 `tenant/doc/version` 对象键保存，数据库只记录版本、哈希、MIME、大小和对象位置。对象存储凭据不写入仓库；当前 Compose 为兼容现有部署复用 Redis 部署密钥，正式多主机生产环境应在密钥管理系统中拆分为独立凭据。新增幂等迁移工具 `deploy/migrate_platform_to_postgres.py`，实际迁移旧数据为用户 2、部门 2、文档 15、ACL 15、问答审计 909、长期事实 7、会话摘要 1；重复执行不会重复插入唯一实体。启动迁移增加 PostgreSQL advisory lock，API、Dispatcher 和 Worker 并发启动时不会发生重复 DDL 竞态。

#### 阶段 B2：知识库生命周期与通用任务中心（4—5 周）

- 实现 DocumentVersion、IngestionJob、IndexVersion 和 SyncCursor 状态机。
- 将 Research 可靠执行能力抽成通用 Job/Outbox/Dispatcher/Worker 基础设施。
- 解析、Embedding、索引、连接器同步、导出和记忆压缩全部异步化。
- 增加进度查询、SSE、取消、重试、死信与管理员重放。

验收：上传后状态可追踪；失败可定位到具体阶段；Worker 重启后续跑；重复任务不重复入库；索引切换期间在线查询不中断。

2026-09-22 阶段 B2 已完成第一版完整闭环。文档生命周期增加 `uploaded -> validating -> indexing -> active` 状态、不可变 DocumentVersion、内容 SHA-256、active version、index version、错误字段、SyncCursor 和 DeletionTombstone。生产上传先在一个 PostgreSQL 事务中写入文档、版本、ACL、Job 与 Outbox，再由 Platform Dispatcher 投递 Redis Stream；两个独立 Platform Worker 执行解析、语义分块、Embedding、Milvus 写入、BM25 重建和版本原子激活。相同租户、任务类型和 `Idempotency-Key` 只生成一个 Job。

通用任务模型记录 tenant、job type、resource、priority、progress、checkpoint、result、attempt、worker、trace、error category、cancel flag 和 version；支持事务 Outbox、租户公平领取、重试、取消请求、事件记录和乐观锁。新增 `/api/jobs/{job_id}` 与取消接口，查询强制限定当前租户且不向前端暴露原始 payload/checkpoint。删除链路先写 tombstone，再由 Worker 清理 MinIO 对象、Milvus chunks、文档 JSON、BM25、ACL 和派生状态，完成后标记墓碑。

真实生产验收创建了一份 TXT 金融知识文档：对象先写入 MinIO，Job 从 queued 进入 running，独立 Worker 完成 1 个 Block、1 个 Chunk、向量与 BM25 索引后进入 succeeded/100%，随后删除 Job 成功清理 1 个对象并确认文档不可再读取，测试数据未残留。真实 PostgreSQL 集成测试 2/2 通过，覆盖权限/会话/记忆租户隔离、Job 幂等、Outbox 和乐观锁；Agent 完整单元回归 375/375 通过。生产当前运行 1 个 API、1 个 Platform Dispatcher、2 个 Platform Worker、1 个 Research Dispatcher、3 个 Research Worker、PostgreSQL、Redis、MinIO 和 Milvus。

#### 阶段 B3：API、缓存与高并发治理（3—4 周）

- 统一错误码、幂等、cursor 分页、API 版本和客户端契约。
- 完成多实例 API、连接池、缓存权限指纹、队列隔离和背压。
- 对所有外部依赖增加超时、重试、熔断和 bulkhead。
- 按接口建立性能基线、容量模型和压测门禁。

验收：水平扩容后会话无污染；50/100 并发下无连接池耗尽；Research/入库高负载不拖垮普通问答；缓存不产生越权结果。

2026-09-22 阶段 B3 已完成生产治理升级。API 新增兼容式 `/api/v1` 路由，旧 `/api` 保持可用；所有响应返回 `X-API-Version`、`X-Request-ID` 和 `X-Trace-ID`。HTTP、参数校验、鉴权、限流与未捕获异常统一返回 `code/message/detail/request_id/details/retryable`，其中 `detail` 用于兼容既有前端。文档列表和平台任务列表支持 cursor/keyset 分页，旧 page/page_size 仍可使用，避免大数据量 offset 扫描和翻页漂移。

写请求幂等由业务边界承担：上传采用租户、任务类型与 `Idempotency-Key` 唯一约束，Deep Research 审批决策带幂等键，用户/部门/ACL 配置使用 upsert；平台 Job 通过 PostgreSQL 唯一约束和事务 Outbox 保证重复请求只产生一次逻辑任务。PostgreSQL Job 适配器改为进程级有界连接池，最大 10 条连接、10 秒获取超时；API/Worker 均无进程内会话真相，因此可水平扩容。Redis Stream 将普通问答请求、Research 任务和文档入库任务分隔在不同执行池，LLM semaphore、用户/租户限流、Tool timeout、检索总预算、外部 HTTP timeout 和 LLM circuit breaker 共同形成 bulkhead 与背压边界。

管理员新增 `/api/admin/platform/runtime`，可查看 Job 状态/类型分布、失败数、最老排队时长、Outbox 积压、Redis Stream lag、pending 数、吞吐计数和活跃 Worker；`/api/jobs` 可按租户、状态和 cursor 查询任务。现有 `online_load_test.ps1` 继续作为 10/50/100 并发容量门禁，报告按层级记录成功率、吞吐、P50/P95/P99、HTTP 错误和 trace_id。权限相关结果不建立跨用户正文缓存；所有检索仍在候选产生阶段注入用户、租户和 ACL 白名单，因此扩容与缓存不会复用越权结果。

#### 阶段 B4：可观测性与生产运维闭环（2—3 周）

- OpenTelemetry 打通 API、队列、Worker、Tool、Retriever 与 LLM。
- 建立 SLO、告警、成本、死信、索引和同步状态看板。
- 完成备份恢复、密钥轮换、数据删除、灾难恢复和故障注入演练。
- 管理后台增加运行治理入口和审计检索。

验收：任一失败可由 trace 定位到故障域；真实恢复演练满足 RPO/RTO；密钥不出现在仓库、镜像和普通日志；告警能区分模型、检索、权限、数据与基础设施故障。

2026-09-22 阶段 B4 已完成第一版生产运维闭环。观测中间件为每个请求生成或透传 request/trace ID，写入 ContextVar、访问响应、平台 Job 与日志上下文；Worker 执行 Job 时恢复原始 trace。配置 `OTEL_EXPORTER_OTLP_ENDPOINT` 后，API 通过 OTLP/HTTP 导出 OpenTelemetry span；未配置或 Collector 不可用时不阻塞业务。`/metrics` 输出 Prometheus 文本格式的接口请求量、状态码和耗时汇总，可通过 `METRICS_TOKEN` 保护；`/live` 只判断进程存活，原 `/ready` 保持模型冷启动兼容契约，管理员 `/api/admin/health/dependencies` 在短超时内分别检查 PostgreSQL、Redis、Milvus 和 MinIO，故障只暴露组件类别而不泄露连接串或凭据。

备份恢复脚本 `deploy/backup_backend.ps1` 将 PostgreSQL 逻辑备份和命名 Docker Volume 中的 MinIO 对象归档到 D 盘时间戳目录，并生成 manifest；`deploy/restore_backend.ps1` 必须显式传入 `-ConfirmRestore` 才会恢复数据库与对象，恢复后要求重启 Worker 并执行生产检查。`deploy/backend_fault_drill.ps1` 默认 dry-run，只有 `-Execute` 才会重启一个 Platform Worker，并验证 API 在单 Worker 故障期间仍保持可用。文档删除继续通过 tombstone 和异步清理覆盖 PostgreSQL ACL/版本、MinIO、Milvus、Document JSON 与 BM25，满足可审计删除传播。

生产告警建议直接基于本次暴露的指标配置四类规则：API 5xx/429 与 P95（服务域）、队列 lag/最老排队时间/失败 Job（任务域）、依赖探针（基础设施域）、在线评测的 Recall/引用完整度/权限越权数（模型与数据域）。密钥仅从本地 env 或部署平台 Secret 注入；普通日志、错误响应、运行指标和管理接口均不返回 token、密码、原始 Job payload、checkpoint 或未授权文档正文。

本阶段在线验收还定位并修复了一个分布式身份透传缺陷：Deep Research 在 API 进程中以管理员创建任务后，Worker 曾固定按 analyst 身份执行，造成管理员可见文档在异步检索时被误过滤。现在任务只保存由服务端 JWT 上下文写入的 requester roles，Worker 恢复该身份后，SearchTool 仍调用 PostgreSQL 权限表实时计算租户白名单；客户端不能在请求体伪造该字段。这样 API 与 Worker 的权限语义一致，同时继续在 BM25/Milvus 候选生成前完成过滤。

Deep Research 的 ReAct 子任务还增加模型故障降级：规划模型或任务模型发生鉴权、限流、超时和熔断错误时，不再直接把整个研究任务标记失败，而是落入有界的 `search_documents` 确定性检索；报告模型原有的模板降级继续生效。降级不会绕过权限，也不会扩大搜索预算，事件与 tool trace 会标记 fallback，保证模型端点短时异常时仍能交付带证据的基础报告。

最终验收结果：Agent 单元回归 379/379 通过，另有 1 项仅因 Windows 本机环境未安装 psycopg 而跳过，其对应的真实容器 PostgreSQL 集成测试 2/2 通过；生产端到端测试 12/12 通过，覆盖 Web/Agent、JWT、权限隔离、异步附件入库、平台 Job 和 Deep Research 四格式导出；深度健康检查确认 PostgreSQL、Redis、Milvus、MinIO 四项全部 ready，平台运行接口观测到 2 个活跃 Worker。报告为 `deploy/test-reports/production-e2e-20260922-212656.{json,html}`。

模型更新后的真实在线复验：主问答、查询准备、快速答案、完整性检查以及 Deep Research 已统一切换到 `deepseek-v4.1-flash`。最小模型调用成功返回 `OK`；完整生产端到端测试 16/16 通过，包含 BM25、向量、混合检索、主动 Deep Research、异步入库、权限隔离和四格式导出。基准知识库问答使用明确授权的管理员测试身份，普通用户无 ACL 时仍保持 fail-closed，避免把正确的权限拒绝误判为检索失败。报告为 `deploy/test-reports/production-e2e-20260922-221327.{json,html}`。

### 25.10 B3/B4 升级后的生产运行流程

```text
浏览器 / API Client
  -> JWT 鉴权与租户身份恢复
  -> Request ID / Trace ID 生成或透传
  -> 用户级、租户级限流与并发舱壁
  -> /api/v1 版本化业务接口
       |-- 普通问答：Agent Loop -> Tool -> ACL 白名单 -> BM25/Milvus -> LLM
       |-- Deep Research：持久化 Job -> Redis Stream -> Research Worker -> 审批/续跑
       `-- 文档上传：MinIO -> PostgreSQL Job/Outbox -> Platform Worker -> 索引原子激活
  -> 统一错误契约或带引用的业务响应
  -> X-Request-ID / X-Trace-ID / X-API-Version

运行控制面
  |-- PostgreSQL：用户、ACL、会话、记忆、Job、Outbox、事件和版本真相
  |-- Redis：限流租约、Research/Platform 独立队列、Worker 心跳
  |-- /metrics：请求量、状态码与接口耗时
  |-- /live：进程存活
  |-- /ready：检索与意图模型冷启动状态
  |-- /api/admin/health/dependencies：PostgreSQL/Redis/Milvus/MinIO 深度探针
  `-- /api/admin/platform/runtime：积压、失败、lag、最老任务和活跃 Worker

运维闭环
  -> Prometheus 指标 / 可选 OTLP Trace
  -> 错误按 request_id 定位 API、队列、Worker、检索或模型故障域
  -> PostgreSQL + MinIO 定时备份
  -> 显式确认后恢复
  -> 单 Worker 故障演练与 API 可用性检查
```

普通在线请求不把会话状态保存在 API 进程全局变量中，因而多个 API 实例可以共享 PostgreSQL、Redis 和对象存储进行水平扩容。Deep Research 与文档入库分别使用独立队列和 Worker 池，研究或索引高负载不会直接占满普通问答的请求协程；LLM semaphore、连接池、检索预算和工具超时继续限制单个租户或单个长任务的资源占用。

所有异步任务在创建时记录 tenant、user、可信角色、trace、幂等键和任务版本。Worker 恢复身份后重新查询 PostgreSQL ACL，未授权文档不会进入 BM25/Milvus 候选；任务进度和结果通过乐观锁写回，API 重启或 Worker 重分配不会依赖旧进程内状态。模型端点失败时，Deep Research 只在原权限和搜索预算内降级为确定性检索，并在 tool trace 中记录 fallback。

### 25.9 与 Agent 和多模态路线的关系

后端升级不是独立于 Agent 的“传统 CRUD 工作”，而是 Agent 可靠运行的控制平面：Agent 状态需要持久化，Tool 需要身份与超时边界，RAG 需要版本化索引和删除传播，Memory 需要用户隔离，Deep Research 需要任务调度和审批一致性，多模态则需要对象存储、派生数据治理与视觉成本控制。

推荐总体顺序为：先完成 B1；随后并行推进 B2 与多模态 M1；B2 稳定后推进 M2/M3；B3 与多模态性能优化同步；最后通过 B4 和 M4 收口生产治理。这样每增加一种 Agent 或多模态能力，都落在稳定的身份、数据、任务和可观测底座上，不再继续扩大“上层聪明、底层脆弱”的差距。
