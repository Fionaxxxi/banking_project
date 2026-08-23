# Bank Agent 完整架构、能力设计、测试结果与迭代流程

> 文档版本：2026-08-22  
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
│  SearchTool                                                         │
│    ├─ BM25：关键词与专有名词匹配                                    │
│    ├─ Milvus：语义向量匹配                                          │
│    ├─ Hybrid：关键词与向量结果融合                                  │
│    ├─ Document Store：正文、结构与来源元数据                         │
│    └─ 强制 doc_ids_filter：越权分块不得返回                          │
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
Agent 查询理解
 │
 │ 8. 识别知识问答、文档查找、总结等意图
 │ 9. 判断是否需要澄清、查询分解或查询改写
 │ 10. 选择工具、检索模式、Top K 和过滤条件
 ▼
SearchTool
 │
 │ 11. 将 doc_ids_filter 强制注入 BM25、Milvus 或 Hybrid 检索
 │ 12. 召回候选分块，并进行分数归一化、融合和去重
 │ 13. 再次检查每个结果是否属于当前用户白名单
 ▼
证据门
 │
 │ 14. 检查来源、有效性、问题覆盖程度和最低证据数量
 │ 15. 证据不足时进行纠正检索；仍不足则明确告知限制
 ▼
LLM 答案生成
 │
 │ 16. 只接收通过权限与证据门的材料
 │ 17. 生成正文，并把事实关联到 citation/doc_id/chunk_id
 ▼
Agent 响应整理
 │
 │ 18. 校验引用，计算检索数量、来源分布和 Hit Rate
 │ 19. 返回进度、答案、引用、traceId、retrieval_metrics
 ▼
Nitro BFF / Web 页面
 │
 │ 20. 保存消息和结构化 UI parts
 │ 21. 实时展示回答、溯源卡片、Hit Rate 和来源分布
 ▼
用户看到最终回答，并可打开原文、划词追问或继续多轮对话
```

安全不变量：没有通过 ACL 的 `doc_id` 不得进入候选、证据、提示词、答案引用或主题文档池。

### 3.2 Deep Research

1. 用户主动选择 Deep Research 模式。
2. BFF 创建 Research Job，Agent 立即返回 `research_id`。
3. 后台任务生成研究计划，按 DAG 并行执行子任务。
4. 前端轮询/事件流持续显示 queued、researching、task completed、synthesizing、verifying 等状态。
5. 每条材料写入 Evidence Store，报告只引用该研究任务的证据。
6. 用户可取消任务；任务所有权按租户和用户校验，普通用户不能读取他人的任务。
7. 完成后可导出 Markdown、JSON、DOCX 和 PDF。

### 3.3 附件与知识库联合检索

1. 聊天页选择文件及可见范围：仅自己、本部门或全员。
2. BFF 以 multipart 方式转发文件，同时透传当前登录身份。
3. Agent 校验大小、扩展名和权限范围，普通用户不能替其他用户或其他部门授权。
4. Parser 输出统一 Document IR；结构化切片后生成向量。
5. 文档写入 Document Store、Milvus 和 BM25，并写入 ACL。
6. 后续提问时，该附件与企业知识库走同一检索器；是否可见仍由当前用户白名单决定。

### 3.4 Confluence 增量同步

1. 定时任务分页读取空间页面及版本号。
2. 状态文件保存每个页面版本、关联文档 ID、同步时间和最近 100 次运行记录。
3. 只处理新增或版本变化页面，调用既有 Stream 直连解析管道。
4. Confluence 已删除页面会触发 Document Store 删除、Milvus 按 `doc_id` 删除以及 BM25 重建。
5. 空间级锁防止同一空间并发同步；失败写入审计状态，下次运行可重试。

运行一次：

```powershell
.\deploy\confluence_sync.ps1 -Space "test"
```

持续运行（示例：每 15 分钟）：

```powershell
.\deploy\confluence_sync.ps1 -Space "test" -IntervalSeconds 900
```

### 3.5 飞书知识库增量同步

飞书连接器使用企业自建应用身份递归读取 Wiki 空间和新版文档块，按 `revision_id` 增量更新；删除节点同步清理 Document Store、Milvus 和 ACL，运行状态保留最近 100 次审计。配置与运行方式参见 `docs/FEISHU_SYNC_CONFIGURATION_ZH.md`。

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

主要职责：

- Chat/Deep Research 模式开关、会话创建和消息展示。
- 流式 UI 消息协议、研究进度、引用标记和来源面板。
- 附件上传及可见范围选择。
- `/admin` 用户、部门、文档权限管理。
- 会话、主题空间、主题文档池、收藏和反馈持久化。
- CSRF 防护、会话 Cookie 和 Agent JWT 桥接。

关键模块：

- `web/src/pages/chat/[id].vue`：主问答页、模式选择和附件上传。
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
- 配置详见：`docs/FEISHU_SYNC_CONFIGURATION_ZH.md`。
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
5. Runner 进入有迭代上限的 Agent 循环，由模型决定是否调用工具。
6. SearchTool 只返回当前身份允许的 BM25/Vector/Hybrid 候选。
7. Evidence Gate 检查分数、来源、去重和问题覆盖；证据不足时纠错检索或拒答。
8. 根据问题复杂度选择 fast/complex 答案路径，只把合格证据交给 LLM。
9. Completeness 和 Citation Checker 检查关键内容及 `[N]` 与 Evidence 的对应关系。
10. BFF 将 `[N]` 转成可交互引用组件，写入来源工具结果、保存消息并更新主题证据池。
11. 前端展示答案、引用、来源和操作按钮。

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
5. 本地任务调用权限化 SearchTool，互联网任务调用 WebResearch；结果统一写 Evidence Store。
6. 每个阶段产生 plan/job/task 事件，BFF 持续向前端发送 Research 状态。
7. 任务完成后合成报告并进行证据充分性验证；关键任务无证据时失败。
8. 用户可取消，任务写入 CANCELLED；普通用户只能访问本人同租户任务。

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
