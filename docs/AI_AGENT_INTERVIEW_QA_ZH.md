# Banking Knowledge Agent 面试问答稿

> 使用原则：以下回答只陈述本项目真实实现。项目没有使用 LangGraph、Redis Stream/Pub/Sub、MCP、沙箱、Agentic RL、SFT，也不是 Master + 多个自治 Sub-Agent 集群。面试中应明确说明取舍，不能把“了解的方案”说成“已经落地”。

## 一、项目开场介绍

### 1. 请简单介绍一下这个 Agent 项目

这是一个面向金融企业内部知识管理的全栈智能问答平台，主要解决三类问题：第一，制度、研究报告、财务报表和协作文档格式复杂、来源分散；第二，普通关键词搜索难以同时处理金融术语、长文档和表格指标；第三，企业知识访问必须服从用户、部门和文档 ACL，不能让未授权内容进入模型上下文。

系统前端使用 Vue 3 和 TypeScript，Agent 服务使用 FastAPI。普通问答采用有界 ReAct Agent Loop；复杂研究采用可持久化的 DAG Workflow，并在计划、范围变化、证据和最终报告等节点支持人工审批。RAG 侧融合 BGE 向量检索、中文/英文 BM25、RRF、Embedding 重排、Parent-Child 聚合和表格检索。权限不是只在页面上隐藏文件，而是在 BM25、Milvus召回以及证据进入 LLM 之前执行过滤。系统还实现了引用溯源、知识源 Hit Rate、跨会话记忆、自动化评测、并发治理、熔断和 Docker Compose 部署。

### 2. 项目中一个 Agent 由哪些部分组成

我把 Agent 拆成八部分：

1. **输入与身份上下文**：问题、会话 ID、用户/租户身份、角色、部门、附件和用户选择的模式。
2. **Query Understanding**：意图识别、指代消解、查询改写、比较题拆分和结构化 `QueryPlan`。
3. **Policy Router**：确定允许调用的工具、最大迭代次数、最大工具次数、是否必须引用以及回答风格。
4. **Agent Runtime**：维护当前消息、证据、工具调用记录、迭代次数和停止原因，执行有界 ReAct 循环。
5. **Tool Layer**：参数校验、权限校验、超时、结构化结果、审计和检索工具调用。
6. **Evidence Layer**：相关性门禁、纠正检索、证据去重、完整性检查和引用绑定。
7. **Memory/State**：会话短期消息、历史摘要、用户长期画像、跨会话事实记忆，以及 Deep Research 检查点。
8. **Production Guardrails**：trace、限流、并发控制、singleflight、熔断、Redis Lease、评测门禁和异常降级。

## 二、Agent 架构与执行链路

### 3. 整体采用什么架构？是否基于 LangGraph 二次封装？

没有使用 LangGraph。项目采用的是“普通问答有界 ReAct + Deep Research 固定 DAG 状态机”的混合架构。

普通问答链路是：

```text
HTTP 请求
  -> JWT 与 AccessContext
  -> 读取短期上下文、摘要、长期画像与相关记忆
  -> 意图识别和 QueryPlan
  -> IntentPolicy 限定工具和预算
  -> AgentRunner 有界循环
       -> LLM 决定调用检索工具或生成答案
       -> ToolExecutor 校验参数、权限和超时
       -> Hybrid RAG 返回 Evidence
       -> EvidenceGate 判断证据是否足够
       -> 不足时执行有限次数纠正检索
       -> 足够后隐藏工具定义，强制进入证据回答
  -> 答案完整性检查/一次修复
  -> 引用、Hit Rate、审计和记忆落库
```

Deep Research 链路则先把问题拆成带依赖关系的任务 DAG，再按就绪任务并行执行。每批任务后持久化 job、event 和 checkpoint；遇到计划审批、数据源或预算扩张、证据复核、最终报告审批时暂停。用户批准后从原状态继续，而不是重新跑整条链。

不使用 LangGraph 的原因不是否定框架，而是项目当前需要对 ACL、证据门禁、审批版本、幂等键和停止条件进行细粒度控制。自定义状态模型更轻，也更容易定位一次回答究竟在哪一层失败。代价是状态迁移、持久化和可观测性都需要自己实现。

### 4. 是 Master + Sub Agent，还是固定 Workflow？

本项目不是 Master + 自治 Sub-Agent 集群，而是固定 Workflow 为主、局部 Agent 决策为辅。

- 普通问答允许模型在受限工具集合内进行 ReAct 决策。
- 比较题会被确定性拆成多个子查询，并行检索后统一聚合；这些是子任务，不是拥有独立人格和长期上下文的 Sub-Agent。
- Deep Research 使用 Planner 生成 DAG，Worker 执行任务，但编排权在状态机，不能由子任务任意改写全局目标。
- 文档总结、多实体比较、技术选型是固定注册的领域 Skill 模板，不是动态自进化 Agent。

这个选择适合金融知识问答：大部分步骤的正确顺序是已知的，权限过滤和证据审计必须确定，真正需要模型自主性的地方主要是问题理解、检索动作选择和答案组织。全量多智能体会增加模型调用、状态同步、冲突处理和调试成本，却不一定提升召回和事实准确率。

### 5. 项目中复杂度最高的 Agent 落地是什么？

复杂度最高的是带人工审批的 Deep Research，而不是多智能体聊天。

它包含以下职责：

- **Planner**：将研究问题拆成任务，给出依赖、来源、预算和执行顺序。
- **Scheduler**：只调度依赖已满足的任务，同一批无依赖任务可以并行。
- **Research Worker**：执行授权检索或联网研究，输出结构化证据。
- **Evidence Review**：统计覆盖与缺口，允许用户接受证据、按章节重跑或调整计划。
- **Report Builder**：根据已批准证据生成报告，不允许绕过证据直接扩写事实。
- **Approval State Machine**：处理计划、范围变化、证据和最终报告审批。
- **Persistence**：保存 job、事件、版本和 checkpoint，支持进程重启恢复。
- **Distributed Lease**：多个 Agent 副本同时恢复同一个任务时，只有一个实例获得执行权。

最终收益是把原本“一次黑盒调用”的研究模式改造成可见、可暂停、可修改、可追责的长任务。对金融场景而言，用户可以在引入互联网来源或扩大预算前确认，在证据不足时决定补搜还是带缺口继续，在报告导出前完成最终复核。

### 6. 为什么采用 Workflow + 单点 Agent，不全部自主决策？

原因有四点：

1. **安全性**：ACL、审批和预算不能由模型自行决定或绕过。
2. **可复现性**：固定状态迁移便于重放 Badcase，知道是规划、检索、证据还是生成失败。
3. **成本与延迟**：每增加一个自治 Agent，通常都会增加至少一次模型调用和一份上下文。
4. **一致性**：多 Agent 同时修改状态容易出现版本冲突、重复工具调用和结果覆盖。

因此，确定性强的步骤交给代码；开放性强的步骤交给模型；高风险步骤交给用户审批。这是本项目的核心设计原则。

### 7. 首次提问、多轮补充、修改诉求如何路由和复用状态？

首次提问没有历史指代时，系统优先走本地意图规则和轻量语义路由，生成 standalone query。明确知识问题直接进入 RAG；总结、比较和研究问题分别采用对应策略。

多轮补充会读取当前会话最近消息、历史摘要和相关长期记忆。Query Preparation 把“它、上述指标、再比较一下”等依赖上下文的问题改写为可独立检索的问题，但原始问题仍保留在答案上下文中，避免改写损失用户真实意图。

修改诉求分两类：普通对话把修改要求作为新一轮输入；Deep Research 在等待计划审批时通过带 `expected_version` 的 plan patch 或 replan 修改。若前端拿到的版本已经过期，后端返回版本冲突，防止两个页面互相覆盖。已执行的 Research 任务依赖 checkpoint 续跑，不会无条件重算完成节点。

### 8. 如何防止对话目标漂移和路径震荡？

本项目从六层限制：

- `QueryPlan.original_query` 保存原始目标，`standalone_query` 只负责检索。
- IntentPolicy 只暴露当前意图允许的工具，并设置迭代、工具和检索预算。
- 相同工具名与参数生成 fingerprint，连续重复达到阈值立即停止。
- Agent 有最大迭代次数，不能无限 ReAct。
- 一旦证据通过门禁，下一轮隐藏工具 schema，并从干净的 evidence-only prompt 生成答案，避免模型再次搜索。
- Deep Research 的范围或预算变化必须暂停并请求审批，子任务不能悄悄改变全局目标。

路径震荡常见原因包括目标描述不清、工具 observation 信息不足、停止条件缺失、同一错误不断重试以及历史 tool-call 被重复回放。优化顺序是先检查状态和停止条件，再改善工具结构化结果，最后才调 Prompt。

### 9. 如何理解 ReAct Loop？项目如何做异步？

ReAct 的关键不是让模型无限“思考”，而是循环执行“基于当前状态选择 Action -> 工具返回 Observation -> 更新状态 -> 再决定”。项目中的循环是有界的，而且关键状态用结构化字段保存，不只依赖聊天文本。

普通问答的单次 Runner 是同步有界执行；比较题的多个独立子查询通过线程池并行，并使用 `copy_context` 传播权限上下文。Deep Research 是异步 job：创建接口快速返回 research ID，后台任务执行，前端通过事件接口或 SSE 获取进度。它适合分钟级任务，不会占住一个普通 HTTP 请求半小时。

### 10. 项目中的 execCtx 如何设计？

代码里没有名为 `execCtx` 的统一类，但存在等价的分层执行上下文：

- `AccessContext`：tenant、user、roles、department、policy version 和工具权限。
- `QueryPlan`：原始问题、独立检索问题、意图、子查询、澄清信息和证据目标。
- `IntentPolicy`：候选工具、预算、引用要求和回答风格。
- `AgentState`：trace、messages、iteration、retrieval attempts、evidence、tool calls、完整性结果和 stop reason。
- Deep Research `ResearchJob`：计划版本、任务状态、审批阶段、预算、证据、报告版本、checkpoint 和幂等键。

这样设计比把所有内容塞进一个可随意修改的大字典更安全：身份上下文只读传播，Runner 状态每个请求独占，Research Job 才需要持久化。面试中也可以说明，下一步若统一成 `ExecutionContext`，会明确区分 immutable identity、mutable run state 和 observability metadata。

### 11. 持久化事件流、断线重连如何实现？

项目没有使用 Redis Stream。Deep Research 事件先写入 SQLite 或 PostgreSQL 的 `research_events` 表，事件包括 job queued/started、task started/completed/failed、approval requested、checkpoint、cancel 和 completed 等。

事件接口支持 `cursor`：普通 GET 返回 `events[cursor:]` 和最新 cursor；流式模式用 SSE 持续查询持久化事件并推送。客户端断线后带上最后 cursor 重连，后端从该位置补发，因此恢复依赖数据库事件记录而不是某个进程内连接。

当前 Redis 用于队列、限流和执行 Lease，不是事件总线。若事件量和多消费者规模继续增长，可以升级为 Redis Stream 或 Kafka；届时使用 event ID、consumer group、ack 和 pending reclaim，但这不是当前已实现能力。

### 12. GET 与 Create 的竞态、checkpoint 和续跑一致性怎么保证？

Create 先生成 research ID、保存初始 job，再返回给前端，因此 GET 不依赖尚未持久化的进程状态。审批写操作携带 `expected_version`，计划版本不一致时拒绝修改；同一个审批请求还带 idempotency key，重复提交返回同一转换结果。

执行过程中，每完成一批 DAG 任务就把完整 `ResearchJob` 快照写入 checkpoint，再保存当前 job。恢复时查询 `ready/researching` 状态，将中断中的任务恢复到可调度状态。多实例场景通过 Redis `SET NX EX` 获取 research ID 的执行 Lease，周期续租；释放时用 Lua 比较 owner 后再删除，防止旧 worker 误删新 worker 的锁。

这里要坦诚一个工程边界：SQLite store 用进程内 `RLock`，适合单机；生产多实例应使用 PostgreSQL 乐观锁。现有 PostgreSQL adapter 已有 version 条件更新，但完整冲突异常和事件/checkpoint 表能力仍可进一步统一强化。

### 13. Agent 中间件链如何设计？

从外到内可分为：

1. 身份认证中间件解析 JWT，生成请求级 `AccessContext`。
2. 流量治理中间件按用户和租户执行速率与并发控制；流式响应结束或异常时才释放租约。
3. Trace/日志贯穿 HTTP、Agent、工具、检索、LLM 和审计。
4. Orchestrator 负责记忆组装、意图与 QueryPlan、策略路由。
5. ToolExecutor 再执行工具权限、参数 schema、超时和结果校验。
6. SearchTool 读取服务端身份计算文档白名单，并在实际召回阶段过滤。
7. Evidence 和 Answer Guardrail 控制进入答案模型的数据以及最终输出。

重要原则是中间件职责单一，身份不由模型生成，工具不得相信调用参数中的 user ID。

### 14. 长耗时工具、子任务进度和结果如何处理？

普通工具设置超时，超时后返回结构化 `tool_timeout`，不能无限占用 Runner。真正长耗时的研究不作为普通 tool call 执行，而是创建异步 Research Job。主流程通过持久化 job 中的 task status、evidence 和 event 获取结果与进度；任务完成后写回对应 task，Scheduler 才释放依赖它的后续任务。

如果未来引入真正的 Sub-Agent，建议沿用“任务 ID + schema 化结果 + 事件进度 + checkpoint”通信，而不是把完整子 Agent MessageList 全部拼回主 Agent。主 Agent通常只需要摘要、状态、证据引用和失败原因。

### 15. 模型返回超大 JSON 有什么问题？如何处理？

问题包括 token 成本、解析失败、响应截断、反序列化内存、Prompt 注入面扩大，以及把大量低价值工具数据塞回上下文后降低模型注意力。

项目通过 Pydantic/JSON Schema 限定计划、工具参数和工具结果；检索工具只把必要字段转换成 Evidence；top-k、最大任务数和预算有上限；答案只接收通过门禁的证据，不回放无关大对象。更大数据应落对象存储或数据库，模型上下文只保留摘要、分页指针和可按需获取的 ID。

## 三、会话、上下文与记忆

### 16. 上下文越来越长如何处理？

项目使用“最近窗口 + 会话摘要 + 按需长期记忆”三层结构：短期消息默认最多 10 条；达到摘要触发阈值 8 条时生成摘要，并只保留最近 4 条继续对话；长期画像和跨会话事实根据当前问题召回 top 5，而不是全量注入。

上下文组装顺序是：会话摘要、岗位/偏好/常用指标、相关跨会话事实、最近消息、当前问题和 RAG 证据。用户画像明确标注“只用于适配表达，不得覆盖事实证据”，避免偏好污染知识回答。

### 17. 压缩时保留什么，怎么防止忘记重要要求？

应该保留目标、约束、用户确认过的决策、未完成事项、关键实体/指标、工具结果引用和错误状态，丢弃寒暄、重复内容、已经被结构化状态替代的长工具原文。

当前项目的摘要实现是确定性拼接并限制 1800 字符，不是大模型语义摘要；重要的岗位、偏好、指标和“请记住”事实会另外抽取到 SQLite 长期记忆，因此不完全依赖摘要。Deep Research 的任务和审批信息则保存在结构化 Job 中，根本不依赖对话摘要。

### 18. 什么叫快到上限？何时总结？每轮都总结吗？

当前实现按消息条数触发：保存每轮用户和助手消息后，如果窗口达到 8 条就摘要，然后保留最近 4 条。不是每轮总结，避免额外成本和摘要漂移。

严格说，生产系统更理想的是按 tokenizer 计算 token budget，例如输入达到模型窗口的 60%～70% 时触发，并分别为系统 Prompt、工具定义、RAG 证据和答案预留空间。当前按条数是简单稳定的工程策略，但不同消息长度差异大，是后续可优化点。

### 19. 第 10 轮总结后，第 11 轮怎么处理？原始上下文还要吗？

当前会话摘要按当时窗口生成，窗口压缩后保留最近消息；后续达到阈值时基于当前可见消息重新生成摘要。数据库中的原始聊天记录仍可保存用于审计和历史查看，但不会全部注入模型。

更完善的增量方式应是 `旧摘要 + 新增未摘要消息 -> 新摘要`，同时记录 summarized_until_message_id，避免摘要覆盖信息。面试时应说明这是可识别的改进方向，不要声称现有实现已经完成严格增量摘要。

### 20. 完整长期记忆系统如何设计？本项目实现了什么？

项目已实现：

- 按 tenant/user/session 的隔离命名空间。
- 从明确表达中抽取岗位、偏好、常用指标和“请记住”的事实。
- SQLite 存储 fact key、category、tier、importance、confidence、version、访问次数和过期时间。
- 相同 fact key 更新版本而不是重复插入。
- 使用轻量哈希向量、重要度和时间衰减进行跨会话召回。
- 用户可查看画像、删除事实；过期事实可标为 expired。
- 记忆只影响表达和个性化，不代替知识库证据。

当前语义向量是 128 维哈希向量，不是 BGE Embedding；事实抽取是规则，不是 LLM。优点是低成本、可解释、没有外部模型依赖；缺点是复杂自然语言事实和语义召回质量有限。后续可改成小模型结构化抽取 + BGE memory embedding，并继续保留人工删除和版本审计。

### 21. 每轮都需要注入记忆吗？

不应该全量注入。当前每轮都会尝试读取上下文，但注入的是：有则加入的会话摘要、最多十条画像信息、与问题相关的 top-5 长期事实，以及最近 4 条消息。事实型金融答案仍必须通过 RAG 取得来源，记忆中用户曾说过的数字不能自动当权威数据。

### 22. 多 session 和全局变量会有什么问题？

共享的不可变 Tool Registry、模型客户端和连接池可以是全局对象；请求状态、权限身份、消息和工具结果不能是可变全局变量，否则并发 session 会串数据。

项目的 `AgentState` 每次调用新建，内存 key 包含 tenant/user/session，身份通过 `ContextVar` 传播。在线程池执行检索时用 `copy_context`，否则 ContextVar 不会自动安全地进入新线程。仅传 session ID 仍不够，因为攻击者可能猜中别人的 ID；所有历史和记忆读取还必须同时匹配 tenant 和 user。

## 四、工具、Skill 与隔离

### 23. 工具在会话中如何隔离？Tool 可以不考虑 session 吗？

无状态、纯函数型工具可以不知道 session，例如格式转换；但涉及知识、附件、用户数据或写操作的工具必须接收服务端注入的访问上下文。

本项目 ToolExecutor 在执行前检查当前用户是否具有 `tool:<name>` 权限；SearchTool 从 `AccessContext` 读取 tenant/user，再由权限服务计算可访问 doc IDs，过滤 BM25 和 Milvus 候选。模型不能通过参数伪造 user ID。工具结果只写入当前 `AgentState`，不保存在共享 Tool 实例上。

从解耦角度，Tool 应依赖一个窄的执行接口，而不是依赖整个会话对象。这样同一个工具既可被普通问答使用，也可被 Deep Research Worker 使用，同时权限、超时和审计由统一执行器横切处理。

当前 ToolRegistry 已注册八个生产工具：`search_documents`、`get_document`、`search_tables`、`calculate`、`compare_evidence`、`recall_memory`、`web_research` 和 `generate_report`。IntentPolicy 先按意图裁剪候选，模型再做 Function Calling；检索通过证据门禁后只允许一次计算、比较或报告后处理，不能继续搜索。

### 24. 如何保证有状态工具只执行一次？

普通 Runner 使用工具调用 fingerprint 和最大重复次数防止循环，但对于支付、审批或写数据库这类有副作用工具，仅靠重复检测不够，必须使用业务 idempotency key、唯一约束和状态机条件更新。

本项目在 Research 审批中已经使用 idempotency key，重复提交同一决定返回已处理结果；多实例执行使用 Redis Lease 防止同一 Research Job 被重复运行。若新增写型工具，我会要求调用方提供 operation ID，并在事务内记录执行结果。

### 25. 工具很多时如何减少 Token 和选错工具？

项目当前工具规模不大，但已经按 IntentPolicy 只向模型暴露当前意图的候选工具，而不是注册表全量注入。证据通过后甚至完全隐藏工具 schema。

若扩展到 500 个 Tool 和 500 个 Skill，我会采用分层发现：先用本地分类器选择领域，再对工具描述建索引召回 top-k，再用权限、环境和参数约束过滤，最后只向模型提供 5～15 个候选。高频工具 schema 可缓存；Skill 只加载名称、摘要和触发条件，命中后再懒加载完整 Prompt/资源。还要记录 tool selection accuracy、无效调用率和候选召回率，不能只优化 token。

### 26. 项目 Skill 怎么设计？压缩后如何避免失活？

项目有一个轻量领域 Skill Registry，注册 `document_summary`、`multi_entity_comparison`、`technology_selection`，每个 Skill 包含名称、描述、关键词和 planner。它不是 MCP，也不是 Codex 的 `SKILL.md` 运行时。

Skill 压缩不能只留下模糊摘要，至少要保留唯一 ID、适用条件、输入输出 schema、关键约束和版本。完整内容应按 ID 懒加载，状态里保存 skill ID/version，而不是只把一段摘要留在对话里。当前 Skill 数量少，没有复杂压缩机制，也没有自进化；面试时不应声称实现了 Hermes 式自进化。

### 27. MCP 是什么？本项目是否使用？

MCP 是让模型应用通过统一协议发现和调用外部工具、资源与 Prompt 的接口规范，通常包括 client、server、capability discovery、schema 和 transport。典型链路是 Agent 连接 MCP Server，获取工具 schema，模型选择工具，client 发送结构化调用，再把结果转成模型可消费内容。

本项目没有接入 MCP，而是内部 Tool Registry + ToolExecutor。原因是当前核心工具都在同一服务内，需要深度结合 ACL 和检索上下文。若未来把 Confluence、飞书、数据库查询拆成独立服务，MCP 可以作为适配层，但仍要在网关保留身份映射、授权、超时、审计和结果裁剪。

## 五、RAG 设计

### 28. RAG 用什么技术实现？完整链路是什么？

离线链路：多格式解析 -> 标题、段落、页码、表格结构化 -> 语义切分 -> Parent-Child 建模 -> BGE embedding -> Milvus 向量索引和 BM25 词法索引 -> 写入文档权限和溯源元数据。

在线链路：问题改写 -> ACL 白名单 -> 向量与 BM25 并行召回 -> RRF 融合 -> 可选 Embedding 重排 -> Parent 聚合/去重 -> 表格结果补充 -> EvidenceGate -> 上下文组装 -> 答案与引用。

选择混合检索是因为金融问题同时包含语义表达和精确术语。向量检索适合“为什么 NSFR 关注一年期稳定资金”这类语义问题；BM25 对 LCR、CET1、年份、百分比和表格字段更稳定；RRF 不要求两路分数同尺度；重排和父级聚合提高最终上下文质量。

### 29. 为什么语义切分和 Parent-Child？

固定长度切分容易把定义、条件、指标值和表头拆开。语义切分利用标题层级、段落边界和句间相似性形成 child chunk；child 较短，适合精确召回。命中 child 后再补充对应 parent 章节，使答案模型获得完整定义和限制条件。

Parent 聚合不是简单按 parent ID 把所有内容拼起来，而是对同一父块下的命中去重、控制上下文预算并保留最高分证据。表格则按行组切分并重复表头，保留列名、单位、行区间和来源，避免只召回一个数字却不知道它属于哪一项。

### 30. 向量相似度如何计算？还了解哪些距离？

项目 embedding 侧主要按模型与 Milvus 索引配置进行向量近邻检索，面试回答可以从原理说明余弦相似度：

`cos(a,b) = a·b / (||a|| ||b||)`，越接近 1 方向越一致。如果向量已经 L2 归一化，内积与余弦排序等价。

其他常见指标包括欧几里得距离、点积、曼哈顿距离和二值向量的 Jaccard/Hamming。余弦弱化长度影响，适合语义方向；欧氏距离同时受方向和模长影响，适合几何距离有意义的 embedding；点积可保留模长表达的置信度或流行度。工程上不能只看公式，要与 embedding 模型训练时的相似度目标一致，并用 Recall@K/MRR 实测。

### 31. 项目用了几个模型？

模型角色应按配置而不是硬说固定数量：

- BGE `BAAI/bge-small-en-v1.5`：384 维文档和查询 embedding，也用于本地检索相关能力。
- 主 OpenAI-compatible LLM：负责需要模型推理的 Agent 回合和复杂生成，具体模型由 `LLM_MODEL` 配置。
- Query Preparation/Answer Completeness 可独立配置模型；未配置时复用主模型或走确定性逻辑。
- 快速答案模型配置为 `deepseek-v4.1-flash`，用于已有充分证据的比较/知识答案和异常降级。

因此我会说“一个本地 embedding 模型，加一组按角色可配置的生成模型”，而不是把环境变量槽位误说成同时常驻四个完全不同的模型。

### 32. 如何控制幻觉？如何观察召回块？

幻觉控制不是只靠一句 Prompt，而是多层：

- ACL 后的候选才能成为 Evidence。
- EvidenceGate 检查分数、数量、文档覆盖和问题所需证据目标。
- 证据不足时有限纠正检索；仍不足时明确说明缺口，或对可由通用原理回答的问题给出带边界的解释，不伪造知识库来源。
- 证据通过后隐藏工具并使用 evidence-only prompt。
- 答案完整性检查识别缺失事实，最多修复一次，避免无限自我反思。
- 引用绑定 doc ID、chunk ID、标题、页码/来源 URL。

可观测性方面，trace 日志记录查询 hash、retrieval mode、候选数、各路径命中、top scores、rerank、fallback reason 和各阶段 latency；API 返回引用和知识源 Hit Rate；离线评测报告记录每题命中 rank、标题、事实覆盖与引用来源准确率。

### 33. 权限隔离如何融入 RAG？

JWT 中的用户身份经后端验证后进入 `AccessContext`。权限服务根据 tenant、用户、部门和文档 ACL 生成可访问 doc ID 范围。SearchTool 不相信前端或模型传来的 userId，而是读取服务端上下文。

过滤发生在召回阶段：BM25 候选按 doc ID 过滤，Milvus 查询注入 doc ID 条件；融合、重排和 Parent 聚合只处理已授权候选。因此未授权 chunk 不会进入候选列表、RRF、Prompt、答案、引用和 Hit Rate。工具执行本身还有一层 `tool:<name>` 权限和审计。测试同时覆盖有权限命中、无权限零结果、线程池上下文传播和跨租户隔离。

## 六、评测、Badcase 与迭代闭环

### 34. 怎么评测 Agent？为什么不能只看最终答案？

项目采用分层指标：

- **路由层**：意图准确率、是否生成正确 standalone query、比较题拆分是否正确。
- **工具层**：工具选择正确率、参数合法率、重复调用率、超时和错误码。
- **检索层**：Recall@K、MRR、命中文档、父级多样性、表格指标命中和检索延迟。
- **证据层**：证据目标覆盖、拒绝原因、跨文档双方证据是否齐全。
- **答案层**：关键事实覆盖、引用来源准确率、引用数量、答案完整性和人工质量评分。
- **安全层**：越权泄漏率、跨租户/用户访问、未授权引用。
- **系统层**：成功率、P50/P95/P99、吞吐、LLM 各阶段耗时、限流和熔断。
- **长任务层**：审批节点是否阻断、checkpoint 恢复、幂等提交、双实例只执行一次。

当前全量统一在线黄金集 8/8 通过，事实覆盖率 95.42%，引用来源准确率 95.83%，平均质量分 97.71%；P50 总耗时 15.28 秒，P95 39.12 秒。性能门禁中 10 并发 10/10 成功，P95 29.46 秒，吞吐 0.339 RPS，相对基线门禁通过。Agent 自动化测试 388/388，生产 E2E 历史验收 13/13。

### 35. FinanceBench 结果说明了什么？

项目使用 FinanceBench 官方开放子集 150 题和开放证据页做检索评测。纯向量基线 Recall@5 为 75.33%、MRR 0.5713；完整链路 Recall@5 为 84.00%、MRR 0.6856，分别提升 8.67 个百分点和 0.1143。

这个数据证明混合召回对开放证据页检索有效，但不能夸成“完整金融问答准确率 84%”，因为它不是完整年报语料上的端到端答案评分。另外定长切分 + Hybrid 的 MRR 为 0.7009，略高于当前完整链路的 0.6856，说明 Parent 聚合和受限重排提升上下文完整性的同时，首位排序仍有优化空间。这种如实解释比只报最好数字更可信。

### 36. 没有用户反馈时怎么挖 Badcase？

利用沉默信号：零结果、低分仍回答、纠正检索次数过多、重复工具调用、答案修复、引用为空、用户立即改写同一问题、生成后很快重新回答、耗时异常、模型降级、限流与断流。将这些 trace 自动聚类后抽样人工复核。

金融场景还可以用规则检查数字与单位是否来自同一引用、答案中的百分比是否出现在证据、比较题是否覆盖双方文档、表格列名是否匹配、未授权 doc ID 是否泄漏。点赞点踩只是一个信号，不能作为唯一真值。

### 37. Badcase 回流后怎么定位责任层？

按照 trace 从前往后排查：

1. 原始问题和 standalone query 是否保持语义。
2. intent、policy 和子查询拆分是否正确。
3. ACL 白名单是否包含正确文档。
4. BM25/向量各自是否召回，融合和重排是否把正确块降掉。
5. EvidenceGate 是否错误拒绝或放行。
6. 传给模型的 evidence 是否完整。
7. 答案是否忽略证据，完整性检查是否发现。
8. 前端引用和 Hit Rate 是否正确映射。

如果正确块根本没召回，优先修解析、切分、索引或查询；正确块召回但排序低，修融合/重排；上下文正确但回答错，才考虑 Prompt、模型路由或结构化后校验。这样避免所有问题都归因于 Prompt。

### 38. Prompt 如何迭代，怎么避免修 A 坏 B？

每个 Badcase 先加入版本化黄金集，记录期望事实、来源、权限身份和质量门槛，再修改 Prompt 或代码。统一评测同时比较绝对门槛和历史基线；事实覆盖、引用准确率或 P95 退化就阻断发布。

上线时可按租户/用户 hash 做灰度，比较回答接受率、重试率、引用点击、延迟和成本。当前项目已经有批量回归、HTML/JSON 报告和性能门禁，但没有完整线上 A/B 平台；面试时应表述为“已完成离线自动化回归，线上灰度是下一步”。

### 39. Prompt 到瓶颈后的优化优先级是什么？

我的顺序是：先修数据与检索，再加确定性校验/证据门禁，然后优化上下文和模型路由，再考虑领域 SFT，最后才升级更大基座。

原因是 RAG 问题中模型看不到正确证据时，换 Prompt 或微调无法补回事实；金融数字可用规则和结构化校验直接降低错误；SFT 适合稳定、重复、可标注的行为模式，不适合注入频繁变化的事实。项目目前没有做 SFT，只通过分层评测判断未来最值得微调的是哪类稳定子任务。

## 七、缓存、并发与生产化

### 40. Prompt Cache 是什么？项目如何提效？

Prompt Cache 通常复用相同前缀的模型侧 KV 或供应商缓存，减少重复 token 计算。提高命中率要保持 system prompt、工具 schema 和静态知识前缀稳定，把用户动态内容放后面，避免时间戳和随机字段破坏前缀一致性，同时严格隔离租户敏感上下文。

本项目没有实现持久 Prompt Cache，而是实现了 singleflight：同一时刻 endpoint 和规范化请求体完全相同的调用只让 leader 请求上游，其他请求等待并复制结果。它只合并“在途重复请求”，不跨时间缓存答案，所以不会把陈旧回答长期复用。除此之外还有本地意图路由、确定性比较拆分、快速答案模型、LLM 有界并发和熔断。

### 41. 高并发如何优化和保护上游？

- Redis Lua 对用户和租户做原子速率限制与并发租约；Redis 不可用时有单机降级。
- 流式响应直到正常结束或异常中断才释放并发租约，避免只保护到响应头。
- LLM 使用进程级有界信号量，排队超时后快速失败，防止无限堆积。
- 相同在途模型请求 singleflight 合并。
- 熔断器按 endpoint 统计失败，达到阈值后 open，恢复窗口后只允许一个 half-open 探针。
- 模型调用按主/快速模型做有限降级，不进行无限重试。
- 检索模型启动预热，Docker 持久化 Hugging Face 缓存，避免用户承担冷启动。

最新 10 并发性能门禁为 10/10 成功，P50 25.45 秒、P95 29.46 秒、吞吐 0.339 RPS。这个吞吐主要受外部生成模型延迟约束；统一评测中 query understanding P95 约 1 ms、memory P95 108 ms、传输 P95 452 ms，而 LLM 总耗时 P95 16.37 秒，因此优化重点应放在模型阶段和真正 token streaming，而不是继续微优化本地路由。

### 42. 读写锁、全局状态和多副本有哪些注意点？

读多写少数据使用读写锁可提升并发读，但不能把网络 I/O 放在写锁内，否则容易扩大临界区。项目本地 memory/store 使用 `RLock` 保证同进程写一致性；跨进程不能依靠 Python 锁，必须使用 PostgreSQL 条件更新、Redis 原子脚本或唯一约束。

全局模型客户端、信号量、熔断状态可按进程共享；用户身份和会话状态必须请求隔离。多副本的 Research 执行权通过 Redis Lease 协调，而不是假设某个进程中的 `_tasks` 字典全局唯一。

## 八、与原题中 Multi-Agent 场景的边界回答

### 43. 单 Agent 与 Multi-Agent 有什么区别？本项目为什么没有全量 Multi-Agent？

单 Agent 状态简单、成本低、调试容易，但上下文和职责容易变大；Multi-Agent 可按角色分解、并行和隔离上下文，但会带来通信协议、结果冲突、重复调用、全局目标漂移、成本和观测复杂度。

本项目优先使用“一个受控 Agent + 可并行任务 DAG”。只有当子任务需要不同工具权限、独立上下文、不同模型或可独立评测时，才值得升级为真正 Sub-Agent。例如未来可以把外部研究、财务表格核验和合规审查拆成独立 Agent，但主控仍应以结构化任务和证据通信，不应共享整段自由对话。

### 44. 如果设计 Multi-Agent 拓扑和通信，会怎么做？

适合本项目的是 Supervisor + DAG Workers，而不是所有 Agent 两两通信：Supervisor 持有目标、预算、ACL 和状态机；Planner 只产出任务；Retriever、Table Analyst、Web Researcher 和 Compliance Reviewer 接收结构化 task envelope；Aggregator 只消费证据和质量报告。

通信字段至少包含 task ID、parent ID、tenant/user、允许的数据源、输入引用、输出 schema、deadline、idempotency key、status、progress 和 error。Agent 不直接修改同一文件或全局 MessageList；结果写入版本化 artifact，再由 Supervisor 合并。需要修改同一资源时采用 owner 分区、乐观锁或串行 merge 阶段。

### 45. MessageList fork 怎么处理？

分叉时不要把可变 list 引用直接共享。建立 immutable base transcript，每个分支只记录增量消息和 branch ID；合并时提取结构化结论、证据与冲突，不把所有分支原始 chain-of-thought 拼回主上下文。用户身份和 ACL 必须随 fork 复制但不可被分支修改。

本项目比较题并行的是独立检索 query，使用请求上下文副本；不是完整 MessageList fork。Deep Research 子任务通过 Job/Task/Evidence 通信，这正是为了避免对话分支合并问题。

## 九、面试中应明确说“本项目未采用”的题目

以下问题可以说明原理，但不要包装成项目实现：

- **LangGraph 二次封装**：未使用，自研有界 Runner 和 Research 状态机。
- **Redis Stream 断线重连**：未使用；当前是数据库持久事件 + cursor SSE。
- **Redis Pub/Sub 游戏平台**：与项目无关，也未使用。
- **MCP**：了解协议，但项目是内部 Tool Registry。
- **沙箱设计、Coding Agent、多人修改同一文件**：不属于该金融知识 Agent。
- **Hermes Skill 自进化、Agentic RL、领域 SFT**：未落地。
- **OpenClaw、Claude Code 源码比较**：除非确实读过并能引用代码，不应借本项目回答。
- **电商订单、价保、退款；车载 Agent；订机票；游戏平台**：可讲通用设计方法，但不是项目经历。
- **算法题**：翻转整数、平衡二叉树、重排链表应单独准备，不属于项目回答。

## 十、可直接使用的两分钟项目回答

我做的是一个面向金融企业内部知识的全栈 Agent 平台。它解决的不是简单聊天，而是复杂金融文档接入、准确检索、权限隔离和可信回答四个问题。

Agent 架构没有直接套 LangGraph，而是采用两条链路：普通问答是有最大迭代、工具预算和重复调用检测的 ReAct Loop；Deep Research 是可持久化的任务 DAG，在计划、范围变化、证据和最终报告节点支持人工审批。长任务通过事件、checkpoint、幂等键和 Redis Lease 支持断点续跑与多实例防重。

RAG 侧先对 PDF、Word、Excel 等做结构化解析、语义切分和 Parent-Child 建模，再融合 BGE 向量、BM25、RRF、Embedding 重排和表格检索。权限方面，JWT 身份会转换为用户、部门和文档 ACL 白名单，过滤直接发生在 BM25 和 Milvus 召回阶段，因此未授权内容不会进入重排、模型上下文、答案或引用。

为了生产化，我还实现了会话摘要、按用户隔离的长期画像和语义记忆、LLM 有界并发、singleflight、熔断、Redis 流量治理、SSE 进度和分层自动化评测。当前 Agent 测试 388/388；统一在线集 8/8，事实覆盖 95.42%，引用来源准确率 95.83%；FinanceBench 150 题 Recall@5 为 84%，相对纯向量基线提升 8.67 个百分点；10 并发门禁 P95 为 29.46 秒。项目下一步主要是原生 token streaming、模型侧 Prompt Cache、记忆 embedding 升级，以及 PostgreSQL 多实例持久化进一步加固。
