# M1 验收检查点：等待模型额度

2026-10-22，M1 **尚未通过完整验收**。统一入口输出 `release_eligible=false`，不得据局部测试或接口 success 宣称放行。

## 最新追加：glm-5 补测与修复

### 后续：用户切换 qwen3.7-max-2026-05-20

已切换五个业务模型别名并刷新既有 Agent/研究工作进程。仅补测已知失败题；两次上游 HTTP 502 原样保留，重试后取得有效响应。补充修复百分比降幅公式的正负号一致性，最后单题补测通过。

59/59 有效开发题已逐题审查答案和完整引用上下文，均满足答案与所需事实支持要求。引用仍逐条区分支持与无关，未将相关文档标题视为事实支持。原始响应、每次失败与修复前后的审查均保留。配对质量报告：答案差值 0pp，来源文档聚类 bootstrap 10,000 次的下界 0pp；引用精度下界 −0.1502pp，均达到 −2pp 门槛。证据位于 `en_m1_candidate_v3/paired_quality_report.json`。这是已披露多模型分段的开发修复回归，不是 holdout 或单模型因果实验。

另建 `en_m1_performance_qwen37`，对最终模型/固定配置执行预先规定的 24 次串行性能实验；此前 37 次累计性能尝试仍保留。同模型 M0 对照及最终统一门禁尚待完成，M1 仍未放行。

已按用户要求将业务模型及查询准备、快速回答、完整性检查、研究模型别名切换为 `glm-5`，沿用本地服务配置。质量集 59 道有效开发题均已有响应；未使用隔离题 EN-066 或 holdout。原有 Qwen、MiniMax 记录和错误均保留，不能称为单一模型质量实验。

修复财务报表检索遗漏：同时查询净销售额及归属于企业的净利润时，保护包含两项直接报告数值的原文；不能以只包含净利润的 EPS 注释代替完整报表。增加含数字企业名及叙述误匹配的边界验证，5/5 通过，证据 `datasets/m1_acceptance/financial-row-glm-repair-junit.xml`。

回答规则要求使用计算工具并仅在最终结果舍入；引用必须依据正文或原始表格行，禁止凭标题证明事实或编造页码、章节归属。五道已知失败题 EN-003/023/031/032/038 已声明定向修复，补测前两道时 glm-5 返回 HTTP 403 / insufficient_quota，脚本停止剩余请求。未以额度失败覆盖或删除历史响应，亦未将修复后的质量标为通过。

追加人工核对还发现 EN-068 拒答中存在未经引用证实的精确日期与整份报告范围断言，应加入后续补测。质量审查尚未全部完成，严格同模型性能对照尚待建立；此前混合模型最新 24 次性能 P95 不能据此证明同模型性能非劣。恢复额度后继续失败题、未完审查及正式门禁。

## 本轮结果

| 验证范围 | 结果 | 证据 |
| --- | --- | --- |
| 来源范围修复后的组件回归 | 148/148 | `datasets/m1_acceptance/component-final-scope-retest-junit.xml` |
| LLM 传输、授权、记忆身份边界 | 12/12 | `datasets/m1_acceptance/boundary-final-junit.xml` |
| 实际 PostgreSQL 目录集成 | 23/23 | `datasets/m1_acceptance/catalog-junit.xml` |
| 研究报告及审批回归 | 28/28 | `datasets/m1_acceptance/research-final-junit.xml` |
| 实际原生文件入库、版本及清理 | 46/46 | `datasets/m1_acceptance/m1-6b0db39f3c00-live-storage.json` |
| 研究权限负例 | 14/14 | `datasets/m1_acceptance/m1-research-bae67df38c.json` |
| 浏览器附件、历史与引用撤销 | 21/21 | `outputs/upgrade/m1-browser-history-v3-2026-10-22T01-07-18-037Z/observations.json` |
| 企业 Topic 实际链路及英文摘要 | 6/6 | `outputs/upgrade/m1-enterprise-2026-10-22T01-18-47-391Z/observations.json` |
| 企业研究实际执行与报告审批 | 7/7 | `datasets/m1_acceptance/m1-workflow-ee03f1c2cf.json` |
| 实际检索来源交集及封面原文召回 | 4/4 | `datasets/m1_acceptance/retrieval-scope.json` |

目录集成的对象层为显式测试替身；46 项实际存储链路另行验证 Minio、Milvus、BM25。研究真实报告走已披露的英文“证据摘录”降级路径，不能据此声称模型综合报告质量通过。委托来源审查见 `datasets/m1_acceptance/workflow-adjudications.json`，不声称独立人审。

## 本轮修复

1. 加载强类型 AuthorizedManifest、规范版本原件链接及悬停时的当前权限复核。浏览器确认删除附件后，既有引用、历史、收藏和派生标题不能继续读取。
2. 修复 Topic 返回 `soulContent` 而 BFF 读取 `soul_content` 导致正文被占位文本覆盖；英文讨论的元数据和摘要使用英文。
3. 英文研究报告及降级摘录使用英文；降级说明模型汇总不可用。生成报告必须引用已知证据标识。
4. 恢复原有 Milvus、研究 Dispatcher/Workers，并给研究 Worker 启用 M1 来源目录守卫。
5. 修复 M1 把全部授权文档作为过滤条件时绕过原有点名来源推断的问题。先识别用户点名来源，再与授权文档取交集；空交集不回退全库。
6. 增加 M1 独立门禁、九类契约快照及逐记录哈希绑定的委托审查入口，不重写冻结 M0 归档或门槛。

## 质量与性能的真实状态

开发候选 v2 在 EN-001 检索到错误展品索引并拒答。保留三个已记录样本、失败判定及中断说明；一个在途请求中断，未形成采样记录。修复后的最终候选改用 `en_m1_candidate_v3`，不覆盖 v2。

v3 已记录 10 个性能请求：前 9 个答案经逐条审查正确，第 10 个 `EN-062-r1` 因模型额度失败。EN-050-r1 的一条 stats 规则引用不支持版本月份，明确记作不支持；答案事实由另外两条 Note 引用支持。不能把文档 ID 命中等同于引用支持。

当前阻断为 MiniMax-M2.5 返回 HTTP 403 / `insufficient_quota`，服务商提示免费额度耗尽。尚有 14 个未执行性能请求及该失败请求需要补测；59 个开发质量题尚未启动。EN-066 预隔离和 20 个留出题不变。尚无完整 P95 或质量非劣结论。

恢复同一服务额度后执行：

```powershell
docker exec deploy-agent-1 python /app/eval/upgrade/run_m1_candidate.py --phase performance --retry-request-id EN-062-r1
docker exec deploy-agent-1 python /app/eval/upgrade/run_m1_candidate.py --phase quality
```

程序跳过已完成请求，追加失败题的新尝试并绑定前次记录哈希。不得清空结果、重跑前九题选快样本、放宽 51,907.03 ms 绝对门槛，或用关键词规则代替语义和引用审查。若更换模型，必须披露新配置段并重新判断同模型对照是否有效。

完整质量与性能完成后，还须补齐所有逐记录判定、按来源文档聚类的配对 bootstrap、最终源码证据归档及统一门禁。当前门禁检查点位于 `outputs/upgrade/m1-checkpoint-20261022-quota/report.json`（不放行）。

## 失败记录及环境清理

Docker 启动、独立 Milvus 未恢复、浏览器来源面板默认折叠造成的脚本断言、一次 Agent 重启中断组件执行、Topic 正文缺陷和 v2 检索退化记录均保留。后续实际复测记录独立存放。

本轮超时遗留的一份 Cobalt 附件已按创建日期、固定文件名、唯一文档及精确内容哈希核验后墓碑清理；记录见 `datasets/m1_acceptance/browser-timeout-cleanup.json`。未改动 29 份冻结企业原件。没有新建临时验收容器。
