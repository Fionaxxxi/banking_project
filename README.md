# Banking Knowledge Agent

面向金融企业内部知识管理场景的智能问答平台，用于解决制度文件、研究报告、财务报表和协作文档数量庞大、格式复杂、分布分散，以及用户和部门之间存在严格访问边界的问题。

系统覆盖多源文档接入、结构化解析、层级检索、权限过滤、Agent 编排、答案溯源、质量评测和容器化部署，支持普通问答、划词提问、附件联合检索与用户主动选择的 Deep Research 模式。

## 核心能力

### 多源知识接入

- 支持 PDF、Word、Excel、CSV、Markdown 和 TXT 等本地文件。
- 保留页码、标题层级、表头、行区间、单位和来源地址等溯源信息。
- 支持扩展 Confluence、飞书知识库的增量同步与远端权限映射。
- 支持上传附件与企业知识库联合检索。

### 金融文档检索

- 根据标题结构与语义边界切分长文档，降低固定长度切分造成的上下文割裂。
- 使用 Parent-Child 层级索引，以子块精确召回并补充父级章节上下文。
- 融合 BGE 向量召回、中英文 BM25、RRF、Embedding 重排和父级去重。
- 对大型表格按行组切分并重复表头，支持金额、比例和财务指标检索。

### 权限隔离

- 使用 JWT 识别用户，通过用户、部门和文档 ACL 计算可访问范围。
- 在 BM25 和 Milvus 检索阶段过滤未授权内容，而不是仅在页面隐藏结果。
- 未授权文本不会进入候选片段、模型上下文、最终回答或引用。
- 管理后台支持用户、部门、文件可见范围和权限配置。

### 可信问答与 Agent

- 支持普通问答、划词提问、附件联合检索和多轮会话。
- Deep Research 由用户主动选择，可执行问题拆解、多轮检索、证据聚合和报告生成。
- 回答可关联原始文档、页码、段落及命中片段。
- 展示本地知识库、附件、Confluence、飞书和互联网来源的命中情况。

## 系统架构

```text
用户 / 管理员
    |
Vue 3 + TypeScript 用户端与管理后台
    |
FastAPI Agent 服务
    |-- 身份认证与文档权限过滤
    |-- 意图识别、查询改写与任务规划
    |-- 普通问答 / 划词提问 / Deep Research
    |-- 证据门禁、答案生成与引用检查
    |
    +-- 检索工具层
    |     |-- BM25 关键词检索
    |     |-- Milvus 向量检索
    |     |-- RRF 融合与 Embedding 重排
    |     `-- Parent-Child 聚合与表格检索
    |
    +-- 数据处理层
    |     |-- 多格式解析与结构化抽取
    |     |-- 语义切分与层级索引
    |     `-- 本地 / Confluence / 飞书同步
    |
    `-- PostgreSQL + Redis + Milvus
```

## 快速启动

前置条件：Windows 10/11、Docker Desktop（Linux Containers），并根据 `agent/.env.production.example` 创建本地生产配置。

```powershell
cd D:\bank_agent

# 日常启动，不重新构建镜像
docker compose -f deploy\docker-compose.production.yml up -d --no-build

# 首次启动或代码更新后构建
docker compose -f deploy\docker-compose.production.yml up -d --build

# 检查状态
docker compose -f deploy\docker-compose.production.yml ps
Invoke-RestMethod http://localhost:8000/health
Invoke-RestMethod http://localhost:8000/ready
```

真实密码和 API Key 只保存在本地 `.env` 文件中，不要提交到 Git。

## 数据处理流程

```text
原始文件
  -> 格式校验与正文提取
  -> 标题、段落、表格和页码结构化
  -> 语义切分与 Parent-Child 构建
  -> BGE 向量化与 BM25 建索引
  -> 文档权限写入
  -> 在线检索与引用
```

更多说明：

- [完整架构、功能与迭代说明](docs/PROJECT_COMPLETE_ARCHITECTURE_AND_ITERATION_ZH.md)
- [飞书同步配置](docs/FEISHU_SYNC_CONFIGURATION_ZH.md)
- [接口文档](docs/api.md)

## 测试与评测

```powershell
# 生产端到端测试
& D:\miniconda3\envs\htc_project\python.exe deploy\production_e2e_eval.py

# 在线并发测试
.\deploy\online_load_test.ps1

# 项目知识库检索评测
.\deploy\retrieval_eval.ps1 -Mode hybrid -TopK 5

# FinanceBench 金融检索评测
.\deploy\financebench_retrieval_eval.ps1 -TopK 5
```

当前验证结果：

- Agent 自动化测试：316/316 通过
- 生产端到端测试：13/13 通过
- 在线压力验证：10/50/100 并发，共 160 次请求
- FinanceBench 开放集 150 题：Recall@5 84.00%，MRR 0.6856

FinanceBench 指标基于官方开放证据页语料的检索评测，不代表完整年报端到端答案准确率。

## 项目结构

```text
agent/              Agent 编排、API、权限、研究与测试
