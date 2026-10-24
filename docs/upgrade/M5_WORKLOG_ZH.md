# M5 工作记录

本轮在现有业务容器中实现和验收，没有为每次验收新建临时容器。保留此前全部阶段结果，仅新增受控样本与失败项复测。

主要修复：研究 Worker 的 MinIO 与多模态工具配置；原文全文/表格读取的 SourceRef；并发预算预留；报告修订必须经过 Worker；报告/审批双版本保护；合法 Markdown 标题误拒；货币、正负号、百分号与 percent 等价、数值子串及执行元数据计数；私人分支 Topic 边界；消息编辑/删除/重新生成的记忆失效；前端焦点复核与发布代次。

最终结果与限制见 [M5 最终开发验收](M5_FINAL_ACCEPTANCE_20261023_ZH.md)。验收入口：`python deploy/upgrade_acceptance.py --stage M5 --run-id <new-id>`，新 run ID 保留旧报告，不覆盖失败尝试。
