# Banking Knowledge Agent

> 面向金融企业的多模态知识问答与研究平台，集多源接入、版本化入库、可信 RAG、区域视觉、单元格计算、Wiki 导航、权限治理与可复验评测于一体。

## 项目简介

金融企业内部通常同时存在制度文件、研究报告、财务报表、会议资料和在线协作文档。传统关键词搜索难以理解语义，通用大模型又无法直接访问企业知识，同时还可能带来权限越界、答案幻觉和来源不可核验等问题。

Banking Knowledge Agent 将原件、解析结构、检索索引与派生知识组织为一条可追溯链路。用户可以在授权范围内查询制度、核对财务指标、分析图表、导航概念并组织多步研究。

```mermaid
flowchart LR
    A[本地文件 / 附件 / Confluence / 飞书] --> B[原件存储与版本目录]
    B --> C[原生解析 / 区域 OCR / 表格结构]
    C --> D[候选复核与版本激活]
    D --> E[BM25 / 向量 / 表格检索]
    D --> F[Wiki 编译 / 复核 / 发布]
    F --> G[概念导航与回原文取证]
    G --> E
    E --> H[Agent 规划 / 工具 / 证据门]
    H --> I[有引用的回答 / 受审批的研究报告]
    J[身份 / 来源权限 / 预算 / 失效治理] -.-> B
    J -.-> E
    J -.-> H
```

## 能力状态

| 能力 | 已交付内容 | 启用与使用条件 |
| --- | --- | --- |
| 企业库、个人库与附件 | 统一来源目录、租户/所有者/范围、不可变版本、附件有效期 | 身份与来源权限逐次复核 |
| 可靠入库与索引激活 | 原件保存、事务内任务登记、异步 Worker、独立候选索引、活动指针切换 | 新版本完成检查后激活，失败保留旧活动版本 |
| 多格式与扫描件解析 | PDF、DOCX、XLSX、CSV、MD、TXT，原生文本优先、区域 OCR、旋转/裁切坐标与阅读顺序 | OCR 依赖与页数/时间预算须满足部署配置 |
| 表格复核与精确计算 | 合并表头、期间/单位、单元格来源、原文预览、接受/修订、确定性取数与计算 | 已接受单元格可作为计算操作数，缺失公式缓存保留缺失状态 |
| 区域视觉 | 框选图表、明确外发授权、预算、任务进度、取消、隔离缓存 | 配置视觉理解服务，观察保持待复核状态 |
| 可信 RAG | BM25、BGE、RRF、CrossEncoder 重排、Parent-Child、表格行组、证据及引用检查 | 按当前授权来源检索和展开上下文 |
| Wiki 构建与在线导航 | 概念/实体/主题目录、别名搜索、原文支持摘录、增量复用、复核与原子发布 | 企业和个人导航默认开启，有效发布版本才可命中，每库最多 8 份来源 |
| 普通 Chat 与多轮交互 | 流式回答、附件联合检索、划词提问、引用回溯 | 内部快/复杂答案路由可配置，前端提供 Chat / Deep Research 业务模式 |
| Deep Research 与增强审批 | 持久任务、计划/来源/预算/证据/报告审批、恢复、修订与导出 | 增强 Research V5 默认关闭，当前受控私人/混合研究范围为本地授权来源 |
| 版本记忆 | 来源绑定摘要、近期有效上下文、本人确认条目、撤销、过期与会话失效 | 增强版本记忆默认关闭，启用后按用户、会话和来源版本约束读取 |
| 权限与生命周期治理 | JWT、RBAC、部门/文档 ACL、私人隔离、撤权/删除传播、派生内容清理 | 检索、工具、原文读取、报告和历史访问均检查依赖 |
| 外部平台 | Confluence / 飞书增量同步、删除传播、远端权限映射 | 配置真实企业实例、应用凭据与身份映射 |
| 评测与恢复 | M0–M6 冻结协议、质量/引用/权限/性能门禁、断点续测、恢复/回滚与指纹归档 | 具体通过范围见阶段验收报告 |

M0–M6 已完成受控开发验收。最近核对的本机业务语料为 29 份英文原件，尚使用原检索投影。旧 Wiki 验收资料清理后构建已失效，业务原件仍需构建、复核并发布 Wiki。开关、构建状态和有效发布状态分别核对。

## 核心设计

### 1. 多源知识接入

数据处理层负责将不同来源和格式转换为统一文档模型：

- 本地文件支持 PDF、DOCX、XLSX、CSV、Markdown 和 TXT。
- 上传时记录身份、库范围、内容指纹和不可变原件，事务内登记后台任务，随后异步解析、复核并构建独立索引。
- 保留标题、页码、区域坐标、表格/单元格来源及版本指纹。需复核候选支持接受和修订，活动版本切换采用原子操作。
- Confluence 和飞书连接器支持扩展定时同步、增删改更新及权限映射。
- 上传附件既可以独立参与当前会话，也可以与企业知识库联合检索。

### 2. 金融长文档与表格检索

固定长度切分容易截断章节关系、表头和财务指标上下文。项目采用层级检索设计：

- 根据标题结构和相邻内容语义变化确定切分边界。
- 使用 Child Chunk 执行精确召回，命中后补充对应 Parent 章节。
- 对同一 Parent 的结果限制重复数量，减少相似片段挤占 Top K。
- 大型表格按行组拆分，每个分块重复表头并保留页码和行区间。
- 使用 BGE 向量检索覆盖语义表达，BM25 覆盖金融术语、缩写和精确字段。
- 使用 RRF 融合多路结果，再通过 CrossEncoder 重排 调整候选顺序。

### 3. 检索级权限隔离

权限控制不是在前端隐藏文档，而是在检索证据进入模型前完成：

```text
JWT 用户身份
   -> 查询用户与部门
   -> 读取文档 ACL
   -> 生成可访问 doc_ids
   -> BM25 / Milvus 注入过滤条件
   -> 仅授权片段进入重排和模型上下文
   -> 回答和引用只包含授权来源
```

系统支持全员、指定部门和指定用户三类可见范围。未授权内容不会出现在搜索结果、模型提示词、回答正文或引用中。

### 4. Agent 与可信问答

Agent 服务负责根据问题类型组织检索和生成流程：

- 意图识别：区分知识问答、澄清、总结、研究等任务。
- 查询准备：执行查询改写、子问题拆解和检索路径选择。
- 工具调用：按问题与权限裁剪检索、原文读取、Wiki 导航、单元格、计算及区域视觉工具。
- 证据门禁：证据不足时触发补检索或明确说明信息不足。
- 答案生成：根据授权证据生成回答，并绑定引用。
- Deep Research：先审批目标、子任务、来源和预算；执行中新增来源或超预算会再次暂停，用户可批准扩展或按现有证据生成；checkpoint 支持容器重启后恢复任务。
- 命中率展示：展示企业知识源命中情况和引用利用情况，帮助判断回答依据。

### 5. 多模态取证与数值可靠性

- 原生文本优先保留，扫描区域进入有界 OCR，旋转、裁切、去重与阅读顺序恢复共享原件坐标。
- Word / Excel 保留合并表头、单元格字面值、公式和已有缓存。PDF 表格保留页码和可用位置，跨页关联保留歧义状态。
- `query_table_cells` 读取已接受的单元格，`calculate_from_evidence` 使用 Decimal 和受限运算检查单位、币种、舍入规则，返回公式与完整叶子证据。
- `inspect_document_region` 在明确意图、外发授权和预算内分析区域。视觉观察保存为待复核派生内容，精确金融数值依照原文及已接受单元格核验。
- 更新、撤权、删除或附件过期后，相关预览、视觉结果、Wiki、报告访问和来源事实记忆随依赖失效，再异步清理对象和索引。

### 6. Wiki、记忆与研究协作

Wiki 从有界来源中提议概念、实体与主题目录，以原文摘录支撑声明、标题和别名。草稿复核后通过预期发布代次检查切换活动版本，增量构建复用兼容内容。

在线提供 `wiki_search`、`wiki_read_page`、`wiki_read_sources` 与 `wiki_search_evidence`。Agent 先导航概念，再回原文检索事实。来源范围不足、版本失效或投影缺失时回退原文检索。企业与个人分别配置在线开关。

增强记忆分为来源绑定摘要（Snapshot）、近期有效上下文（Tail）和本人确认条目（Fact）。来源事实由服务端回答轨迹生成，确认、撤销、有效期和修订号控制其使用。编辑或删除会话后失效旧上下文，私人依赖贯穿分支、收藏、Topic、分享和研究访问。

增强研究将计划、工具执行、证据审核、报告修订和最终批准保存为持久状态。个人/混合研究由本人审批，来源扩展及预算变更先批准再执行。以上增强记忆与 Research V5 通过独立开关启用。

## 系统架构

```mermaid
flowchart TB
    U[用户 / 管理员] --> W[Vue 3 工作台\nChat / 研究 / 企业和个人库 / 原文复核]
    W --> B[Web BFF\n身份透传 / 会话 / 上传 / API 代理]
    B --> A[FastAPI\nJWT / 租户 / 所有者 / 文档 ACL / 来源版本]
    A --> C[Chat Agent\n查询规划 / 有界循环 / 证据门 / 引用检查]
    A --> R[Research\n计划 / 审批 / 预算 / 检查点 / 报告]
    A --> K[知识目录\n原件 / 版本 / 候选 / 复核 / 激活]
    C --> T[统一工具执行\n检索 / 原文 / 单元格 / 计算 / 区域视觉 / Wiki]
    R --> T
    K --> Q[事务内任务登记 / Dispatcher / Redis 队列 / Worker\n租约 / 版本围栏 / 幂等 / 取消 / 恢复]
    Q --> P[ParserV2\n原生文本 / 区域 OCR / 表格与坐标 / 结构质量]
    P --> X[独立 BM25 / Milvus 索引\n语义子块 / 父级 / 表格行组 / 重排]
    Q --> V[视觉派生 / Wiki 编译与复核 / 原子发布]
    T --> X
    T --> V
    C --> M[版本记忆\n摘要 / 有效近期上下文 / 确认事实]
    K --> S[(PostgreSQL\n身份 / 来源目录 / 版本 / 任务 / 审批 / 依赖)]
    R --> S
    M --> S
    Q --> O[(对象存储\n不可变原件 / 预览 / 解析 / 派生对象)]
    B --> L[(Web SQLite\n前端会话等状态)]
    Q --> D[(Redis\n队列 / 租约 / 限流 / 短时协调)]
    E[Confluence / 飞书连接器\n增量同步 / 删除与远端权限映射] --> K
    G[横向治理\n权限与来源复核 / 调用前预算 / 熔断 / 观测 / 失效与回收] -.-> A
    G -.-> T
    G -.-> Q
```

PostgreSQL 保存业务事实与依赖，对象存储保存原件和派生文件，BM25/Milvus 是可重建的检索表示。后台处理以租约和版本围栏约束重复投递及迟到结果，避免旧任务覆盖新版本。

## 技术组成

| 层级 | 主要实现 |
| --- | --- |
| 用户端与管理后台 | Vue 3、TypeScript、Vite |
| Agent 与 API | Python、FastAPI、Pydantic、Uvicorn |
| 检索 | Milvus、BGE Embedding、BM25、RRF、CrossEncoder 重排 |
| 数据处理 | ParserV2、原生解析、区域 OCR、旋转/裁切、TableIR、单元格来源、候选复核 |
| 权限 | JWT、用户/部门关系、文档 ACL、检索白名单 |
| 数据与状态 | PostgreSQL、MinIO 对象存储、Redis、Web SQLite、可重建 BM25/Milvus 投影 |
| 部署 | Docker Compose |
| 质量保障 | Pytest、真实依赖与浏览器、金标准原文复核、权限负例、配对性能、恢复演练、M0–M6 门禁 |

## 项目结构

```text
bank_agent/
|-- agent/
|   |-- agent/api/          问答、文档、研究和管理接口
|   |-- agent/authz/        JWT、ACL、权限策略和审计
|   |-- agent/query/        意图识别、改写、规划与澄清
|   |-- agent/knowledge/    版本目录、解析、视觉、Wiki、记忆与生命周期治理
|   |-- agent/research/     Deep Research 任务与报告
|   |-- agent/evidence/     证据门禁、引用与溯源
|   `-- tests/              Agent 单元与集成测试
|-- data-pipeline/
|   |-- pipeline/           解析、切分与向量化
|   |-- parsers/            多格式文档解析
|   |-- confluence_pull.py  Confluence 同步
|   `-- feishu_sync.py      飞书同步
|-- data-persistence/       Milvus 与持久化服务
|-- toolset/
|   |-- retrieval/          BM25、融合、路由和重排
|   `-- tool_layer/         检索工具注册与权限过滤
|-- web/
|   |-- src/                Vue 用户界面
|   `-- server/             BFF、会话和管理接口
|-- deploy/                 Docker、生产检查和在线评测
|-- eval/                   Agent 与检索评测框架
|-- evals/upgrade/          M0–M6 冻结协议、契约及验收用例
`-- docs/                   架构、接口、接入和迭代说明
```

## 快速启动

### 前置条件

- Windows 10/11
- Docker Desktop，使用 Linux Containers
- Git
- 本地开发使用本项目独立 Conda 环境，例如 `D:\miniconda3\envs\bank_agent`，按 `requirements.txt` 安装依赖
- 首次构建镜像及下载 Milvus 依赖时需要网络

### 1. 克隆项目

```powershell
git clone https://github.com/Fionaxxxi/banking_project.git
cd banking_project
```

下文仍以本机目录 `D:\bank_agent` 为例，请按实际克隆目录调整。

### 2. 配置环境

复制 Agent 示例配置：

```powershell
Copy-Item agent\.env.example agent\.env
```

至少配置实际使用的模型：

```dotenv
LLM_API_KEY=YOUR_API_KEY
LLM_API_BASE=YOUR_OPENAI_COMPATIBLE_ENDPOINT
LLM_MODEL=YOUR_MODEL_NAME
```

生产模式还需要 JWT、PostgreSQL 和 Redis 配置，可参考 `agent/.env.production.example`。Docker Compose 当前读取 `agent/.env`，因此应将最终运行配置写入该文件。

创建 `deploy/.env`：

```dotenv
POSTGRES_PASSWORD=CHANGE_TO_A_STRONG_PASSWORD
REDIS_PASSWORD=CHANGE_TO_A_STRONG_PASSWORD
```

创建前端生产配置 `web/.env.production`，需要时填写 AI Gateway、GitHub OAuth 和会话密钥。未启用对应能力时，可选项可以留空。

所有真实密钥文件均已加入 `.gitignore`，不要将其强制提交到 Git。

### 3. 启动 Milvus

```powershell
docker compose -f data-persistence\docker-compose.yml up -d
```

检查 `milvus-etcd`、`milvus-minio` 和 `milvus-standalone` 已启动。

### 4. 启动 Agent、数据库和前端

已有本机镜像、模型与配置时，使用整栈入口加载 production、finance-en 和 M2–M6 的配置叠加。

```powershell
.\deploy\start-bank-agent.ps1 -Stage M6
```

首次克隆需要先准备基础镜像、模型及资产。`finance-en` 配置含本机模型挂载路径和重排资产路径，应按实际环境调整。前端阶段镜像为本地构建产物，基础 Compose 构建命令如下。

```powershell
docker compose -f deploy\docker-compose.production.yml build agent web
```

为当前前端生成 M5/M6 配置使用的镜像标签，再使用整栈入口启动。

```powershell
docker image tag deploy-web:latest bank-agent-m5-web:current
.\deploy\start-bank-agent.ps1 -Stage M6
```

M6 配置中企业/个人在线 Wiki 默认开启，`M6_ENTERPRISE_ONLINE`、`M6_PERSONAL_ONLINE` 可显式覆盖。版本记忆和 Research V5 默认关闭，分别由 `M6_PERSONAL_MEMORY`、`M6_RESEARCH_ONLINE` 控制。Wiki 需要有效来源及已复核发布的构建。

阶段升级还涉及数据库迁移、原件与索引资产，复现前请阅读对应验收报告。Git 仓库不包含本机凭据、业务原件及完整本地评测产物。

服务入口：

| 服务 | 地址 |
| --- | --- |
| 用户端 | http://localhost:3000 |
| Agent API | http://localhost:8000 |
| 健康检查 | http://localhost:8000/health |
| 就绪检查 | http://localhost:8000/ready |
| Milvus | localhost:19530 |

### 5. 验证状态

```powershell
docker compose -f data-persistence\docker-compose.yml ps
docker ps --filter name=deploy
Invoke-RestMethod http://localhost:8000/health
Invoke-RestMethod http://localhost:8000/ready
```

就绪接口应返回 `retrieval_ready=true` 和 `intent_ready=true`。首次加载 BGE 与重排模型需要预热。

## 使用流程

### 管理员

1. 打开 `http://localhost:3000/admin`。
2. 创建用户和部门。
3. 上传文件或选择已有文档。
4. 设置全员、指定部门或指定用户可见范围。
5. 验证不同用户只能检索和引用其有权访问的文档。

### 普通用户

1. 打开 `http://localhost:3000`。
2. 选择普通问答或 Deep Research。
3. 输入问题，也可以上传附件或选中文本进行提问。
4. 查看流式回答、引用来源和知识库命中率。
5. 点击引用回溯原始文档、页码和证据片段。
6. 在 `/knowledge-base` 使用企业库或个人库，查看入库任务、解析预览及需复核的表格候选。
7. 在原文阅读器中框选图表申请视觉分析，或选择已接受单元格取数与计算。

### Wiki 构建与使用

1. 在知识库中准备最多 8 份有权访问且已激活的来源。
2. 提交 Wiki 构建，确认远程处理授权，等待后台任务完成。
3. 逐页核对标题、别名、声明和支持摘录，完成复核后发布。
4. 使用概念/别名搜索和原文跳转。问答中的概览、跨文档或 Wiki 类问题可进入导航工具，再回原文取证。
5. 来源更新、撤权或删除后检查构建状态，按当前来源重建并重新复核发布。

## 数据接入流程

```mermaid
flowchart TD
    A[上传 / 平台同步] --> B[身份与库范围 / 幂等 / 原件指纹]
    B --> C[原件入对象存储 / 不可变版本 / 事务登记 Job 与 Outbox]
    C --> D[Dispatcher 投递 / Worker 租约执行]
    D --> E[原生解析 / 区域 OCR / 版面与表格恢复]
    E --> F[原文预览 / 结构质量 / 候选接受与修订]
    F --> G[构建独立语义子块 / 父级 / 表格行组及索引]
    G --> H{完整性与版本检查}
    H -->|通过| I[原子激活 / 授权检索与引用]
    H -->|失败| J[记录失败 / 保留旧活动版本 / 有界重试]
    I --> K[可选 Wiki 编译 / 复核 / 发布]
    I --> L[已接受单元格取数与计算]
    I --> M[明确授权的区域视觉观察]
    N[更新 / 撤权 / 删除 / TTL 到期] --> O[依赖读取失效 / 派生对象与索引回收]
    O -.-> I
    O -.-> K
```

原始表示保留原件与字面值，展示/结构表示提供预览、表格和接受状态，检索表示用于召回与重排。三者关联同一来源版本，各自承担不同职责。结构质量和数值正确性分别检查。

## 主要接口

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/health` | 进程健康检查 |
| GET | `/ready` | 检索与意图服务就绪检查 |
| POST | `/api/chat` | 普通问答 |
| POST | `/api/chat/stream` | 流式问答 |
| POST | `/api/documents/upload` | 兼容文档上传 |
| GET/POST | `/api/knowledge/libraries` | 企业与个人知识库 |
| POST | `/api/knowledge/libraries/{kb_id}/documents` | 版本化异步入库 |
| GET | `/api/knowledge/documents/{did}/versions` | 文档版本 |
| POST | `/api/wiki/builds` | Wiki 构建任务 |
| POST | `/api/wiki/builds/{bid}/review` | Wiki 复核 |
| POST | `/api/wiki/builds/{bid}/publish` | Wiki 原子发布 |
| POST | `/api/wiki/online/search` | 授权范围内的在线导航 |
| GET | `/api/access/documents` | 当前用户可访问文档 |
| POST | `/api/research/jobs` | 创建 Deep Research 任务 |
| GET | `/api/research/jobs/{id}` | 查询研究进度 |
| GET | `/api/research/jobs/{id}/export` | 导出研究报告 |
| GET/POST | `/api/admin/users` | 用户管理 |
| GET/POST | `/api/admin/departments` | 部门管理 |
| POST | `/api/admin/documents/acl` | 文件权限配置 |

具体请求结构以 [接口文档](docs/api.md) 为准。

## 测试与评测

### 自动化与阶段门禁

使用已创建并安装依赖的本项目 Conda 环境。

```powershell
& D:\miniconda3\envs\bank_agent\python.exe -m pytest agent\tests -q
& D:\miniconda3\envs\bank_agent\python.exe deploy\upgrade_acceptance.py --stage M6 --run-id <新的唯一编号>
```

验收入口支持 M0–M6，按阶段冻结协议检查证据、哈希和通过条件。缺失的本地产物需按报告复现，运行入口本身不代表已通过验收。Harness（评测执行与门禁框架）支持结果续测、失败保留、来源复核、性能采样和归档。

| 验证方向 | 已观察结果 | 样本范围 |
| --- | --- | --- |
| 确定性联合回归 | 558/558 通过 | M6 最终联合回归，隔离测试进程，真实依赖另行检查 |
| 英文问答与来源复核 | 80 题最终复核通过 | 59 开发题、1 歧义题及修复后的 20 道旧留出，保留失败及补测记录 |
| 新冻结题 | 20/20 | 与原题共享来源文档，审查由用户委托 Codex 完成 |
| 任务型问答金标准 | 8/8，事实覆盖 95.42%，引用来源准确率 95.83% | 原任务型小样本完整链路实验 |
| 合成扫描 OCR | CER 0，区域召回 100%，重复块 0 | 四种旋转的合成英文财务扫描样本 |
| M6 受控证据门禁 | 13/13 | 质量、权限、性能、浏览器、恢复、回滚、预算与清理 |
| 同条件串行性能 | P95 47.36 → 38.69 秒 | 24 对，8 道不同题各重复 3 次，保留配对和来源审查 |
| 并发来源隔离 | 24/24 检查通过 | 并发 1/2/4，保留一次 76.7 秒请求 |
| 数据库恢复 | 45 张表及 29 份原件目录核对通过 | 独立演练库，配合对象恢复、索引重建与队列恢复 |

开发修复后的结果按实际尝试归档。人工语义判断由用户委托 Codex 执行，独立第三方盲审尚未覆盖。串行配对样本量较小，M6 结论为受限灰度。

### 在线并发与性能

```powershell
.\deploy\online_load_test.ps1
```

保留升级前独立负载实验的完整指标。不同场景分别统计。

| 场景 | 结果 |
| --- | --- |
| 10 / 50 / 100 并发压力测试 | 共 160 次真实在线问答请求，160/160 成功 |
| 10 个独立用户热态问答 | 成功率 100%，P95 29.46 秒 |
| 10 并发专项优化 | P95 147.25 → 22.88 秒，吞吐 0.068 → 0.437 RPS |

### 项目知识库检索评测

```powershell
.\deploy\retrieval_eval.ps1 -Mode hybrid -TopK 5
```

### FinanceBench 金融检索评测

```powershell
.\deploy\financebench_retrieval_eval.ps1 -TopK 5
```

| 方案 | Recall@5 | MRR |
| --- | ---: | ---: |
| 定长切分 + 纯向量基线 | 75.33% | 0.5713 |
| 定长切分 + Hybrid | 84.00% | 0.7009 |
| 语义切分 + Parent + Hybrid + 受限重排 | 84.00% | 0.6856 |

完整链路相对纯向量基线的 Recall@5 提升 8.67 个百分点，MRR 提升 0.1143。该结果基于 FinanceBench 官方开放集 150 题及开放证据页语料，用于检索评测，不代表完整年报端到端答案准确率。

## M0–M6 交付与迭代

| 阶段 | 解决的问题与交付 | 验收记录 |
| --- | --- | --- |
| M0 基线与契约 | 29 份英文原件、问答与拒答金标准、引用核对、浏览器和性能基线，修复原生解析与财务口径问题 | [M0](docs/upgrade/M0_FINAL_ACCEPTANCE_20261021_ZH.md) |
| M1 来源与版本底座 | 企业/个人/附件统一目录，所有者与租户隔离，不可变版本、候选索引与激活、任务围栏、删除与 TTL 传播 | [M1](docs/upgrade/M1_FINAL_ACCEPTANCE_20261022_ZH.md) |
| M2 多模态解析 | ParserV2、区域 OCR、旋转裁切、阅读顺序、原生/扫描表格、合并表头、单元格来源、预览与质量复核 | [M2](docs/upgrade/M2_FINAL_ACCEPTANCE_20261023_ZH.md) |
| M3 视觉与计算 | 区域视觉授权与预算、任务隔离、确定性单元格取数、Decimal 计算、交互阅读器 | [M3](docs/upgrade/M3_FINAL_ACCEPTANCE_20261023_ZH.md) |
| M4 离线 Wiki | 概念/实体/主题目录、支持摘录、增量复用、逐页复核、原子发布与依赖清理 | [M4](docs/upgrade/M4_FINAL_ACCEPTANCE_20261023_ZH.md) |
| M5 在线知识协作 | 企业/个人 Wiki 导航、四类工具、版本记忆、私人研究本人审批、来源范围与调用前预算 | [M5](docs/upgrade/M5_FINAL_ACCEPTANCE_20261023_ZH.md) |
| M6 联合验收与恢复 | 金标准补测、同条件性能、权限负例、数据库/对象/索引/队列恢复、独立开关与回滚、证据归档 | [M6](docs/upgrade/M6_FINAL_ACCEPTANCE_20261024_ZH.md) |

## 项目文档

- [完整架构、功能、流程、测试与迭代记录](docs/PROJECT_COMPLETE_ARCHITECTURE_AND_ITERATION_ZH.md)
- [多模态知识库与 Wiki 升级总计划](docs/MULTIMODAL_KNOWLEDGE_WIKI_UPGRADE_PLAN_ZH.md)
- [M6 机器门禁结果](docs/upgrade/evidence/M6_REPORT_20261024.json)
- [M6 归档指纹清单](docs/upgrade/evidence/M6_ARCHIVE_MANIFEST_20261024.json)
- [接口说明](docs/api.md)
- [业务需求](docs/requirements.md)

## 当前边界

- 29 份英文业务原件保留原检索投影，全量 V2 重入库与业务 Wiki 发布仍待完成。已清理验收资料对应的旧 Wiki 已失效。
- Wiki 构建每库最多 8 份来源，页数、正文、输出和模型调用均有预算。线上只读有效发布且来源完整授权的版本。
- 区域视觉仍为待复核观察，表格取数依赖已接受单元格。真实复杂扫描件保留质量与位置缺失状态。
- 版本记忆与 Research V5 当前默认关闭。受控私人/混合研究仅覆盖本地授权资料，外部网络扩展需另行验证。
- Confluence 和飞书需要真实企业凭据与身份映射。OCR 和视觉服务需要相应运行时及配置。
- FinanceBench 指标使用官方开放 150 题及证据页语料。问答、检索和负载实验分别保留各自计分口径。
- Docker 部署面向本机单节点，本地 CPU 预热与性能受硬件影响。M6 受控验收允许受限灰度，全量生产容量与更大独立来源留出仍待验证。

## 安全说明

- 不要提交 `.env`、API Key、JWT 密钥、数据库密码、企业内部文档或索引备份。
- 公开部署前应替换所有示例密码并生成高强度 JWT 和 Session 密钥。
- Confluence、飞书和 OAuth 应用应遵循最小权限原则。
- 权限隔离必须在服务端检索阶段执行，不能用前端隐藏替代。
- 建议生产环境使用 HTTPS、外部密钥管理和定期凭据轮换。

## License

当前仓库尚未声明开源许可证。除第三方依赖与数据集各自适用的许可证外，未经许可不得复制、修改或用于商业分发。
