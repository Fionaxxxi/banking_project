# ADR M0-001：来源契约与验收基线

日期：2026-10-19。状态：代码/契约草案已实现；在线基线及人工评审未完成，M0 未放行。

最终状态（2026-10-21）：M0 在用户授权的累计回归及模型分段范围内已放行。详见 [最终验收记录](M0_FINAL_ACCEPTANCE_20261021_ZH.md)，包括同模型实验前提不成立的明确限制、全部失败历史和冻结阈值。上面的日期状态及下文环境尝试均为历史记录。

2026-10-21 继续执行说明：上述为最初状态，当前进度见 [恢复与阻断记录](M0_STATUS_20261021_ZH.md)。用户明确授权代理判断答案与溯源，并要求保留有效结果、仅补测剩余及失败题；因服务额度先后要求切换 GLM-5.3、MiniMax-M2.5。因此验收采用可追溯的累计回归和分段性能记录，明确模型及代码差异，不称为同模型配对性能实验。历史 B0、全部失败尝试、冻结门槛均保留；51,907.03 ms 的绝对 P95 上限及 2 个百分点的引用非劣门槛不因模型切换而放宽。后续阶段需要按实际当前模型另建统一配置的性能比较基线。

最新实施与真实执行记录见 [M0 验收记录](M0_ACCEPTANCE_ZH.md)。后续补齐 13 个草案模型、64 个契约例、18 个状态例、11 个原件样本、源码/API/SQL 盘点、20 个模块任务及真实模型/存储/HTTP 报告。旧环境阻断已通过固定验收容器绕开；M0-D01 在用户要求修复后已通过 125 项相关/兼容回归及原问题 8 项真实 HTTP 复测。完整放行仍等待浏览器、人审与性能基线。

## 决策与边界

M0 不迁移线上 schema/数据库。用户要求修复真实验收失败后，对现有 Runner 增加了受预算/权限/证据约束的检索兜底及无证据拒答，未新增来源域或扩大授权。草案定义位于 `eval/upgrade/contracts.py`，导出的 JSON Schema 位于 `evals/upgrade/schemas/`。M1 先升级消费者和 adapter，再启用生产者；目前向旧 Evidence 传新字段仍会被拒绝。未知版本不得映射成当前版本，旧记录无法定位时为 unavailable；缺失 lineage 不得填造。

省略 SourceSelection 保留 enterprise_only 语义，只能使用当前身份已获授权的企业默认集合。个人/附件必须显式选择 ID；mixed 至少明确选择两个 scope，不提供 all。客户端只表达选择意图，不能生成授权 manifest。

tenant/user 来自服务端会话与已验证 JWT；KB/owner/版本/当前有效性来自目录。管理员不能凭角色读取个人正文。enterprise/personal 为持久资源；attachment 必须带 owner、绑定上下文和 expires_at_ms。TTL 的实际时长由服务端策略决定，不在 M0 凭空设置统一时长。附件转个人库需显式保存、当前读权限及复制许可，创建独立永久版本与依赖；失败补偿清理，新副本不得继承过期 TTL。企业材料不自动转私人库。

原件 SHA-256 与 projection_hash 分开；版本 ID 不重定向；PDF 页码从 1 开始，bbox 为旋转裁切后的归一化左上坐标。多页使用独立 regions。Unicode 文本 offset 未来使用 code point 半开区间。未知位置如实标记，不计为定位完整。

视觉、摘要、计算、Wiki 是派生产物，必须携带完整依赖。Wiki 仅导航，不能作为最终事实引用。结构校验仅检查声明格式，不能证明来源获授权、hash 真实或依赖完整；M1 的目录复核不可省略。

## 源码核对与字段所有权

| 跳点/权威 | 当前实现 | M1 起所需变化 |
| --- | --- | --- |
| Web 会话 → JWT | `web/server/utils/agentClient.ts`：user 来自 session，tenant 来自 WEB_TENANT_ID，JWT 5 分钟 | 禁止浏览器覆盖身份；在线核对匿名 session、禁用账号和真实登录配置 |
| BFF 上传 → Agent | `web/server/routes/api/documents/upload.post.ts`：file/visibility/subject_ids；createAgentHeaders 包含 JSON Content-Type | multipart 删除 JSON header；增加 KB/scope/幂等/version，支持 202 和轮询 |
| Chat → QueryPlan | `agent/agent/schemas/chat.py`：query/filter/topic；无 SourceSelection | 服务端选择授权并冻结 manifest；客户端不得声明 trusted context |
| Tool → Evidence | `agent/agent/schemas/tool_execution.py`：extra=forbid；doc/chunk/score，无版本、位置与依赖 | 升级读者/adapter，拆分三类 score，工具执行前复核 |
| Evidence → Citation | Citation 仅 doc/chunk/snippet/score | 保留 version/region/type/trace，输出前复核 |
| 目录 → 上传事务 | `agent/agent/service/document_lifecycle.py`：新 doc，version=1，SQL 版本/ACL/job/outbox 事务 | 独立版本入口；幂等增加 actor/operation/request digest；并发唯一冲突与孤儿补偿 |
| SQL 权威 | `deploy/postgres/002_platform.sql`：documents 复合 tenant/doc 主键；versions 唯一 tenant/doc/version | KB/scope/附件域、依赖与 manifest；owner 不自动证明个人归属 |
| 异步处理 | `agent/agent/jobs/worker.py`：ingestion/deletion；线程运行 | 复用队列；新增取消、续租、fencing、失效传播，不能只新增 handler |
| 解析与分块 | `data-pipeline/models/document.py`：document-ir.v1、CellIR、Parent；page 可空 | 三表示/region/parse run 贯通；FIGURE 当前渲染返回空字符串 |
| 检索投影 | `data-persistence/storage/milvus_store.py`、`toolset/retrieval/bm25_index.py` | scope/KB/owner/version/manifest 约束，Parent 限同版本，授权前不得发 reranker |
| 历史/记忆/研究 | `agent/agent/memory/`、`agent/agent/research/`、Web 持久化 | 依赖闭包读取复核、审批来源清单、导出/共享复核；M5 端到端验收 |

## 风险登记与任务

| ID | 证据与风险 | 责任目录/阶段 | 完成证据 |
| --- | --- | --- | --- |
| R01 | SQLite allowed_doc_ids 空目录返回 None；严格 helper 仍透传，需逐调用点核对是否放行 | agent/authz，M1 | 空目录/跨租户/撤权负例 |
| R02 | BFF multipart 携带 application/json | web/server，M1 | 真实浏览器上传和请求头断言 |
| R03 | 幂等按 tenant/job_type/key；未校验请求摘要，未含 actor | service/SQL，M1 | 双 owner 相同 key、不同内容冲突及并发回放 |
| R04 | 删除 tombstone 与 job 创建分事务，投影删除只按 doc_id，派生清理不全 | jobs/service/storage，M1/M4 | 故障恢复、无复活、全部版本依赖失效 |
| R05 | object store 默认 filesystem；Minio 初始化可能建 bucket | storage/deploy，M0/M1 | 隔离真实存储配置与读写复核；M0 只探测端口不初始化客户端 |
| R06 | 缺少真实硬件/模型/语料基线和人工标注 | eval/deploy，M0 | 配对在线报告和人工签署，不以 mock 替代 |

其它模块适配项沿用主计划第 24 章，均为未实施，不能因本 ADR 计为完成。

## API / 状态 / 错误草案

未来上传输入为文件流、KB、scope、幂等键、可选目标 document/expected version；身份由服务端单独绑定。异步成功 202：schema_version=knowledge.upload.v1、document_id、document_version_id、version、job_id、status=queued、content_hash、duplicate_of；不输出 object key。当前接口仍返回 doc_id，未实现新契约。

版本状态与 JobStatus 分离：uploaded→validating→parsing→quality_review→chunking→indexing→ready→active；needs_review/failed/cancelled/stale/deleted 为分支。新版本失败保留旧活动版本；删除逻辑拒绝先于清理；过期任务不得发布。M0 样例验证状态枚举，状态迁移与竞态将在 M1 验证。

错误字典见 `evals/upgrade/errors.json`。retryable 仅表示可以在预算内重试基础设施操作，不得跳过当前权限复核。返回错误应含 trace_id，禁止泄露路径或敏感标题。M1 对旧接口 adapter 做明确兼容，不静默丢弃新字段。

## 基线、门槛与剩余工作

合成标注集分 E、Alice A、Bob B、T2，同名文件；A/B 字节相同而 owner 不同。包含不同单位、期间和括号负数，无真实私有数据。标签由机器编写，待人工确认；扫描/图片/PDF 与过期生命周期样本仍需 M2/M3 补充，不能用 Markdown 样本声称已覆盖 OCR。

固定六项旧链路场景见 baseline_cases.json。L0 为契约/样本完整性；L1 为真实隔离存储队列；L2 为真实后端 HTTP；L3 为浏览器与人工。当前 runner 不执行后面三层，因此一律 blocked/pending，非零退出。在线 readiness/TCP 不能代替业务回归。不能覆盖真实索引/对象/数据库，不能读取凭据到报告。

安全负例与确定性用例全部通过；结构完整率 100%；事实/引用下降最多 2 个百分点及 p95 ≤ B0×1.15 是待真实基线校准的候选门槛。绝对毫秒预算尚未确定，thresholds.json 明确 null，阻断放行；样本不足不能宣称非劣。此处未虚构测量结果。

周期重估：M0 本地工件已进入实现，剩余真实环境基线与人审时间未知；M1–M6 在真实依赖、人审资源及 M0 问题关闭后重新估算，不沿用 8–12 周承诺。

实际环境尝试：系统 `python` 无法启动；使用桌面捆绑 Python 3.12.14 + Pydantic 2 完成离线工具测试。`D:/miniconda3/envs/agent-layer/python.exe` 为 3.10.20，运行现有 chat schema/evidence gate/citation checker/conversation memory/document source access 五文件回归，在收集阶段出现四个 StrEnum 导入错误，未进入测试执行。该环境不能用作 B0 验收环境；需要 Python ≥3.11 且完整安装项目依赖。没有通过修改业务代码或模拟 StrEnum 将其计为通过。报告中的能力探测只代表执行工具的 Python 环境。

首次执行记录：`outputs/upgrade/m0-20261019-local-001/`，38 项契约正负例及 4 项样本完整性通过；6 项在线业务基线 blocked，1 项人工复核 pending，runner 按设计返回 2。新增 unittest 共 5 项通过。该进程未检测到 GPU/项目后端依赖，默认本机五个服务端口均不可达；这不证明其它环境或远程服务不存在。源码指纹属于本次执行快照，后续文档/代码变更需要新 run-id 重跑。

回滚：离线契约/验收工具可独立撤回，未做数据库迁移。Runner 安全修复没有新增开关，不应通过回滚恢复“无证据也返回事实成功”的漏洞。后续启用新能力开关必须独立区分企业/个人；回滚不关闭授权检查、不恢复失效内容。
