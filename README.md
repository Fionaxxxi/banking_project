# Banking Knowledge Agent

> 面向金融企业内部知识管理的全栈 RAG Agent 平台：让分散、复杂且受权限约束的企业文档能够被安全检索、可信问答和深度研究。

## 项目简介

金融企业内部通常同时存在制度文件、研究报告、财务报表、会议资料和在线协作文档。传统关键词搜索难以理解语义，通用大模型又无法直接访问企业知识，同时还可能带来权限越界、答案幻觉和来源不可核验等问题。

Banking Knowledge Agent 围绕这些问题构建完整闭环：

```text
本地文件 / 上传附件 / Confluence / 飞书
                    |
          解析、结构化、语义切分
                    |
       BM25 + Milvus 混合检索与重排
                    |
        用户 / 部门 / 文档 ACL 过滤
                    |
       Agent 规划、证据判断与答案生成
                    |
       引用溯源、知识命中率与报告导出
```

项目不是单一聊天页面，而是包含前端、Agent 服务、数据处理、检索工具、权限管理、持久化、在线同步、评测和部署能力的完整知识库系统。

## 能力状态

| 能力 | 状态 | 说明 |
| --- | --- | --- |
| 本地多格式文档接入 | 已完成 | PDF、Word、Excel、CSV、Markdown、TXT |
| 语义切分与 Parent-Child | 已完成 | 子块召回、父级上下文补全、相邻块关联 |
| 混合检索与重排 | 已完成 | BGE、BM25、RRF、Embedding Reranker |
| 表格结构化检索 | 已完成 | 保留表头、行区间、页码、单位和表格标识 |
| 普通问答与多轮会话 | 已完成 | 支持流式接口、会话记忆和失败降级 |
| 划词提问 | 已完成 | 结合选中文本、当前文档和会话上下文提问 |
| 附件与知识库联合检索 | 已完成 | 临时附件和企业知识库共同提供证据 |
| Deep Research | 已完成 | 执行前审批计划；新增来源或超预算再次暂停；checkpoint 支持容器重启后恢复 |
| 答案引用溯源 | 已完成 | 关联文档、页码、段落和命中片段 |
| 多知识源命中率 | 已完成 | 区分本地、附件、Confluence、飞书和互联网证据 |
| 用户、部门和文档 ACL | 已完成 | 检索阶段过滤，防止未授权内容进入模型 |
| 用户与权限管理后台 | 已完成 | 用户、部门、文件可见范围和 ACL 配置 |
| Confluence 同步 | 可选接入 | 代码已提供，需配置企业实例凭据与权限映射 |
| 飞书同步 | 可选接入 | 代码已提供，需创建飞书应用并配置知识空间 |
| OCR | 可选接入 | 默认文本与表格解析，可按部署环境接入 OCR 服务 |

## 核心设计

### 1. 多源知识接入

数据处理层负责将不同来源和格式转换为统一文档模型：

- 本地文件支持 PDF、DOCX、XLSX、CSV、Markdown 和 TXT。
- 文档上传后执行校验、正文提取、结构化解析、切分、向量化和索引写入。
- 保留标题层级、页码、表格、来源地址和更新时间，供回答溯源使用。
- Confluence 和飞书连接器支持扩展定时同步、增删改更新及权限映射。
- 上传附件既可以独立参与当前会话，也可以与企业知识库联合检索。

### 2. 金融长文档与表格检索

固定长度切分容易截断章节关系、表头和财务指标上下文。项目采用层级检索设计：

- 根据标题结构和相邻内容语义变化确定切分边界。
- 使用 Child Chunk 执行精确召回，命中后补充对应 Parent 章节。
- 对同一 Parent 的结果限制重复数量，减少相似片段挤占 Top K。
- 大型表格按行组拆分，每个分块重复表头并保留页码和行区间。
- 使用 BGE 向量检索覆盖语义表达，BM25 覆盖金融术语、缩写和精确字段。
- 使用 RRF 融合多路结果，再通过 Embedding Reranker 调整候选顺序。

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
- 工具调用：统一注册并调用知识库检索、附件检索和网络研究工具。
- 证据门禁：证据不足时触发补检索或明确说明信息不足。
- 答案生成：根据授权证据生成回答，并绑定引用。
- Deep Research：先审批目标、子任务、来源和预算；执行中新增来源或超预算会再次暂停，用户可批准扩展或按现有证据生成；checkpoint 支持容器重启后恢复任务。
- 命中率展示：展示企业知识源命中情况和引用利用情况，帮助判断回答依据。

## 系统架构

```text
用户 / 管理员
    |
    v
Vue 3 + TypeScript
用户端 / 管理后台 / 划词提问 / 命中率与引用展示
    |
    v
Web BFF
会话管理 / 身份透传 / 文件上传 / Agent API 代理
    |
    v
FastAPI Agent
    |-- JWT 认证、用户/部门/文档 ACL
    |-- 意图识别、查询改写、任务规划
    |-- 普通问答、流式回答、Deep Research
    |-- 证据门禁、答案生成、引用检查
    |
    +--> Toolset
    |      |-- BM25 关键词召回
    |      |-- Milvus 向量召回
    |      |-- RRF 融合与 Embedding 重排
    |      `-- Parent 聚合与表格增强
    |
    +--> Data Pipeline
    |      |-- PDF / Word / Excel / CSV 解析
    |      |-- 语义切分与 Parent-Child
    |      |-- 表格结构化
    |      `-- Confluence / 飞书同步
    |
    `--> Persistence
           |-- PostgreSQL：研究任务与业务数据
           |-- Redis：共享状态与缓存
           |-- SQLite：权限与管理数据
           `-- Milvus：向量索引
```

## 技术组成

| 层级 | 主要实现 |
| --- | --- |
| 用户端与管理后台 | Vue 3、TypeScript、Vite |
| Agent 与 API | Python、FastAPI、Pydantic、Uvicorn |
| 检索 | Milvus、BGE Embedding、BM25、RRF、Embedding Reranker |
| 数据处理 | 多格式解析、语义切分、Parent-Child、TableIR |
| 权限 | JWT、用户/部门关系、文档 ACL、检索白名单 |
| 数据与状态 | PostgreSQL、Redis、SQLite |
| 部署 | Docker Compose |
| 质量保障 | Pytest、E2E、越权验收、并发压测、FinanceBench |

## 项目结构

```text
bank_agent/
|-- agent/
|   |-- agent/api/          问答、文档、研究和管理接口
|   |-- agent/authz/        JWT、ACL、权限策略和审计
|   |-- agent/query/        意图识别、改写、规划与澄清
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
|-- evals/                  固定检索评测用例
`-- docs/                   架构、接口、接入和迭代说明
```

## 快速启动

### 前置条件

- Windows 10/11
- Docker Desktop，使用 Linux Containers
- Git
- 本地开发推荐使用 Python 环境 `D:\miniconda3\envs\htc_project`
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

首次启动或代码更新后：

```powershell
docker compose -f deploy\docker-compose.production.yml up -d --build
```

日常启动已有镜像：

```powershell
docker compose -f deploy\docker-compose.production.yml up -d --no-build
```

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
docker compose -f deploy\docker-compose.production.yml ps
Invoke-RestMethod http://localhost:8000/health
Invoke-RestMethod http://localhost:8000/ready
```

就绪接口应返回 `retrieval_ready=true` 和 `intent_ready=true`。首次加载 BGE 模型可能需要较长时间。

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

## 数据接入流程

```text
文件上传 / 在线平台同步
    -> 文件校验与幂等检查
    -> 正文、标题、表格和页码提取
    -> 语义切分与 Parent-Child 构建
    -> BGE 向量生成
    -> Milvus 与 BM25 索引写入
    -> 文档 ACL 写入或同步
    -> 在线检索、回答和引用
```

索引结构升级后可以执行：

```powershell
.\deploy\rebuild_hierarchical_index.ps1
```

## 主要接口

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/health` | 进程健康检查 |
| GET | `/ready` | 检索与意图服务就绪检查 |
| POST | `/api/chat` | 普通问答 |
| POST | `/api/chat/stream` | 流式问答 |
| POST | `/api/documents/upload` | 文档上传 |
| GET | `/api/access/documents` | 当前用户可访问文档 |
| POST | `/api/research/jobs` | 创建 Deep Research 任务 |
| GET | `/api/research/jobs/{id}` | 查询研究进度 |
| GET | `/api/research/jobs/{id}/export` | 导出研究报告 |
| GET/POST | `/api/admin/users` | 用户管理 |
| GET/POST | `/api/admin/departments` | 部门管理 |
| POST | `/api/admin/documents/acl` | 文件权限配置 |

具体请求结构以 [接口文档](docs/api.md) 为准。

## 测试与评测

### Agent 自动化测试

```powershell
& D:\miniconda3\envs\htc_project\python.exe -m pytest agent\tests -q
```

当前结果：316/316 通过。

### 生产端到端测试

```powershell
& D:\miniconda3\envs\htc_project\python.exe deploy\production_e2e_eval.py
```

当前结果：13/13 通过。

### 在线并发测试

```powershell
.\deploy\online_load_test.ps1
```

当前已完成 10、50、100 并发，共 160 次在线请求验证。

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

## 项目文档

- [完整架构、功能、流程、测试与迭代记录](docs/PROJECT_COMPLETE_ARCHITECTURE_AND_ITERATION_ZH.md)
- [接口说明](docs/api.md)
- [业务需求](docs/requirements.md)

## 当前边界

- Confluence 和飞书同步需要用户提供真实企业应用凭据后才能连接对应平台。
- OCR 运行时为可选能力；扫描件质量取决于实际配置的 OCR 服务或本地运行时。
- FinanceBench 当前评估的是公开证据页语料上的检索效果，不是完整财报端到端回答评分。
- 本地 BGE 模型默认使用 CPU，首次预热时间和吞吐受机器性能影响。
- 当前 Docker 部署面向单机环境；多节点扩缩容、集中式可观测和密钥托管仍可继续演进。

## 安全说明

- 不要提交 `.env`、API Key、JWT 密钥、数据库密码、企业内部文档或索引备份。
- 公开部署前应替换所有示例密码并生成高强度 JWT 和 Session 密钥。
- Confluence、飞书和 OAuth 应用应遵循最小权限原则。
- 权限隔离必须在服务端检索阶段执行，不能用前端隐藏替代。
- 建议生产环境使用 HTTPS、外部密钥管理和定期凭据轮换。

## License

当前仓库尚未声明开源许可证。除第三方依赖与数据集各自适用的许可证外，未经许可不得复制、修改或用于商业分发。
