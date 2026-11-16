# Agent 服务协作指南

本文件适用于 `agent/` 下的代码、测试和文档，并补充[仓库协作指南](../AGENTS.md)。当前 Agent 已覆盖 M0–M6 的问答、版本化知识、多模态、Wiki 和研究协作链路。

## 必读入口与文档优先级

| 工作 | 阅读入口 |
| --- | --- |
| 当前能力、部署与全栈接口 | [仓库 README](../README.md) |
| 当前架构与业务链路 | [项目完整说明](../docs/PROJECT_COMPLETE_ARCHITECTURE_AND_ITERATION_ZH.md) |
| 阶段目标与后续规划 | [升级总计划](../docs/MULTIMODAL_KNOWLEDGE_WIKI_UPGRADE_PLAN_ZH.md)及所改阶段和上一阶段的实际验收报告 |
| 受控验收、限制与 Wiki 启用记录 | [M6 验收报告](../docs/upgrade/M6_FINAL_ACCEPTANCE_20261024_ZH.md) |
| 历史接口兼容 | [Agent API 契约](docs/API_CONTRACT.md)、[跨层接口契约](docs/interface_contract.md)，结合当前路由、请求模型与调用方核对 |

本目录 `README.md`、`docs/cp1/`、`docs/cp2/` 保留早期阶段设计与证据。Q1/CP2 的 Mock 默认值、流式预留和进程内记忆等描述属于对应阶段。当前行为以全栈 README、实际实现、部署配置及相应验收记录共同核对。发现差异时修正本次任务涉及的说明。

## 模块职责

以下路径相对本目录。

| 模块 | 职责与检查点 |
| --- | --- |
| [app.py](app.py)、[agent/api](agent/api) | 启动与就绪、Chat/SSE、知识库、解析复核、视觉、Wiki、记忆及研究接口，检查身份、请求模型和错误返回 |
| [agent/orchestration](agent/orchestration)、[agent/query](agent/query)、[agent/policy](agent/policy) | 查询规划、有界 Agent Loop、工具选择、补检索与答案流程，保留用户明确的主体、期间、单位和来源限制 |
| [agent/tools](agent/tools)、[agent/evidence](agent/evidence) | 工具执行、证据覆盖、引用检查，与仓库 Toolset 检索契约配合 |
| [agent/authz](agent/authz)、[agent/knowledge/runtime.py](agent/knowledge/runtime.py) | 身份、租户、所有者、ACL 和当前来源清单，约束工具及原文读取 |
| [agent/knowledge](agent/knowledge) | 来源目录、不可变版本、解析复核、索引激活、视觉、单元格计算、Wiki、版本记忆和生命周期 |
| [agent/jobs](agent/jobs)、[agent/research](agent/research) | 任务投递、租约、取消、恢复、计划/证据/报告审批与导出 |
| [agent/memory](agent/memory)、[agent/knowledge/memory_v5.py](agent/knowledge/memory_v5.py) | 上下文与版本记忆，确认、撤销、有效期、消息变更和来源失效 |
| [agent/traffic](agent/traffic)、[agent/llm](agent/llm)、[agent/observability](agent/observability) | 模型传输、并发、限流、熔断、观测及用量 |

## 修改时保持的行为

### 来源与权限

- 服务端真实身份决定租户、用户、库和来源范围。检索、父级展开、工具、原件、Wiki、报告与记忆均复核依赖。
- 企业、个人及附件具有明确访问边界，管理员管理操作受个人资料所有者约束。
- 更新、撤权、删除、用户状态变化或附件过期后，先失效相关读取与派生依赖，再通过既有流程清理对象和索引。
- 历史、收藏、Topic、分享和会话分支同样检查来源依赖。

### 任务与持久化

- 复用 PostgreSQL 目录、事务内任务登记（Outbox）、Redis 队列及现有 Worker。业务状态、原件、派生对象和可重建索引按既有职责持久化。
- 异步处理检查幂等、租约和版本围栏。版本围栏阻止过期 Worker 提交迟到结果。
- 候选解析和独立索引通过检查后原子激活。失败、重复请求、取消、重领及重启后的结果须一致。
- 数据变更使用已有迁移机制，核对旧数据、旧任务及回滚路径。

### 多模态、Wiki 与记忆

- 原件字面值、展示/结构表示和检索表示保留各自来源关系，明确记录解析失败、表格歧义、坐标与公式缓存缺失。
- 单元格计算读取已接受证据，保留单位、币种、期间、公式及完整叶子来源，沿用 Decimal 和受限运算规则。
- 区域视觉遵守外发授权、来源范围与预算，结果保持待复核派生观察资格。
- Wiki 声明、标题和别名绑定支持摘录。复核及发布检查来源和预期发布代次，在线按完整来源依赖授权，再回原文取证。
- 记忆按本人确认、修订号、有效期、会话及来源约束读取。编辑、重新生成或删除会话时失效旧上下文。
- 私人/混合研究由本人审批计划、来源、证据和最终报告，来源与预算扩展先批准，报告批准绑定当前修订。

## 功能开关与使用范围

配置入口为 `agent/.env` 和 `deploy/docker-compose.*.yml`，最终状态核对叠加配置及容器实际值。

- M6 企业/个人 Wiki 在线默认开启，分别可用 `M6_ENTERPRISE_ONLINE`、`M6_PERSONAL_ONLINE` 覆盖。有效来源、构建、复核与发布共同决定页面是否可用。
- 增强版本记忆和 Research V5 默认关闭，由 `M6_PERSONAL_MEMORY`、`M6_RESEARCH_ONLINE` 控制。
- 当前 Wiki 每库最多 8 份来源，29 份英文业务原件全量 V2 迁移及业务 Wiki 发布需按实际数据状态完成。
- 修改配置时检查 API、Worker、Dispatcher 的一致性，记录已有验收证据的适用范围。

## 运行与验证

本机 Python 使用 `D:\miniconda3\envs` 下本项目专用环境，执行前确认解释器及依赖。以下 `bank_agent` 为项目环境名称示例，从仓库根目录运行。

```powershell
& D:\miniconda3\envs\bank_agent\python.exe -m pytest -c agent\pytest.ini agent\tests -q
.\deploy\start-bank-agent.ps1 -Stage M6
Invoke-RestMethod http://localhost:8000/ready
```

优先验证改动涉及的契约和失败分支，跨层接口需核对 Web、Toolset、Data Pipeline 与持久化调用方。阶段验收使用统一入口和冻结协议。

```powershell
& D:\miniconda3\envs\bank_agent\python.exe deploy\upgrade_acceptance.py --stage M6 --run-id <新的唯一编号>
```

保留执行配置、原始结果、失败及复测证据，区分组件、真实依赖、浏览器、模型内容审查、质量题与性能样本的覆盖范围。

## 交付与协作

- 根据总计划和上一阶段报告维护本阶段唯一主执行计划，执行前确定可验证工作包与验收条件。
- 完成后更新本阶段唯一主实施与验收报告，解释入口、任务链路、关键代码、持久化、恢复、复现、证据和限制，原始日志作为支撑证据保留。
- 跨层联动按调用契约开展，修改范围围绕当前任务。阶段目标、写权限、新付费服务或预算变更依照仓库指南处理。
- 凭据、原件、索引及数据库备份保存在本地，日志和提交内容避免泄露令牌与敏感数据。
