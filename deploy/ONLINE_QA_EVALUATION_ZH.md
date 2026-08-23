# 在线问答性能与质量评测

这套评测直接调用真实 `/api/chat`，不是单纯检查 HTTP 存活。原来的 3 道题是链路冒烟题；完整展示请使用 `online_qa_cases_comprehensive.json`。

## 执行

```powershell
cd D:\bank_agent
$jwt = & D:\miniconda3\envs\htc_project\python.exe deploy\generate_test_jwt.py
$env:AGENT_JWT = $jwt
& D:\miniconda3\envs\htc_project\python.exe deploy\online_qa_eval.py
```

完整能力集：

```powershell
& D:\miniconda3\envs\htc_project\python.exe deploy\online_qa_eval.py --token $jwt --cases deploy\online_qa_cases_comprehensive.json
```

也可以临时传入：

```powershell
& D:\miniconda3\envs\htc_project\python.exe deploy\online_qa_eval.py --token $jwt
```

## 指标

- 首字节耗时：服务开始返回结果的时间。
- 总耗时：完整回答和引用返回的时间。
- P50/P95：典型与慢请求性能基线。
- 通过率：HTTP 成功、质量分达标且引用数量满足要求的题目比例。
- 引用完整性：回答是否返回可追溯 citations。
- 关键词命中：适用于有标准答案或必须出现的关键事实。
- 结构质量：答案是否为空或过短。
- 状态质量：是否返回成功状态。

完整能力集额外覆盖 Agent 意图识别、vector/BM25/hybrid 三种检索、Research 编排、表格结构化回答、工具使用说明、权限边界、不确定性表达和格式质量。

## 用户模式选择

普通问答：

```json
{"query":"请查找一个事实", "mode":"chat"}
```

Deep Research：

```json
{"query":"请系统比较两个方案并给出证据和结论", "mode":"deep_research"}
```

两种模式都使用同一个 `/api/chat` 入口，由用户明确选择；`deep_research` 会执行任务拆解、证据收集和报告生成。

## 全项目能力验收

如果希望一次性展示 Agent 层、Data Pipeline 层、工具层和在线问答层，执行：

```powershell
.\deploy\full_capability_test.ps1 -Token $jwt
```

该入口依次执行 Agent 全量回归、Data Pipeline 全量回归、生产健康检查和 12 道真实在线问答。任一层失败都会阻断验收。

## 在线问答并发压力测试

一键启动 Milvus 与生产服务、执行前置验收，并依次运行 10/50/100 并发：

```powershell
cd D:\bank_agent
.\deploy\online_load_test.ps1
```

低成本基线（10 并发、10 个真实问答）：

```powershell
.\deploy\online_load_test.ps1 -Concurrency "10" -RequestsPerLevel 10
```

也可以直接运行 Python，并自行指定档位：

```powershell
& D:\miniconda3\envs\htc_project\python.exe deploy\online_load_test.py --concurrency "10,50,100"
```

报告输出到 `deploy/test-reports/online-load-*.html/json`，包含成功率、吞吐量、P50/P95/P99、最大时延和错误分类。默认验收阈值为成功率不低于 95%、P95 不超过 180 秒。完整档位会产生 160 次真实在线问答及相应模型调用，建议在确认模型供应商配额后执行。

## 质量分构成

默认质量分为：关键词 35%、引用 30%、答案结构 20%、接口状态 15%。

生产验收时，应把 `online_qa_cases.json` 替换为真实业务题集，每题填写标准关键词、最低引用数和最低质量分。当前示例题只用于验证评测链路，不代表业务准确率。
