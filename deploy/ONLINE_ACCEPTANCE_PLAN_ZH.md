# Agent 在线验收测试方案

## 测试入口

```powershell
cd D:\bank_agent
.\deploy\online_acceptance.ps1
```

脚本同时生成 JSON 原始结果和 HTML 展示报告，输出目录为 `deploy\test-reports`。

## 覆盖范围

| 层面 | 验收内容 |
|---|---|
| 服务基础 | `/health` 存活、`/ready` 检索和意图模型就绪 |
| 权限隔离 | 无 JWT 访问业务接口必须返回 401/403；有 JWT 才能访问工具和业务链路 |
| 向量检索 | Chat 使用 hybrid/vector/bm25 路由并返回引用 |
| Chat | 真实模型调用、回答状态、trace_id、引用完整性 |
| Research | 创建、执行、事件、Evidence 和报告生成 |
| Web Research | 配置 Provider 后验证搜索、抓取、来源安全和 Evidence；未配置时验证安全空结果 |
| 结构化内容 | CSV/XLSX/DOCX/PDF 表格解析、CellIR、表格定位和数值复算 |
| 质量门禁 | 任务覆盖率、证据覆盖率、引用支持率、无依据声明率 |
| 生产运维 | Docker healthcheck、容器重启、PostgreSQL 备份与恢复演练 |

## 执行分级

1. **每次发布**：健康、就绪、未授权拦截、工具目录。
2. **候选发布**：加入 `-Token`，执行 `-RunLiveChat -RunResearch`。
3. **生产演练**：执行备份、容器重启、恢复后再次运行完整验收。

示例：

```powershell
.\deploy\online_acceptance.ps1 -Token $jwt -RunLiveChat -RunResearch
```

JWT 只通过 PowerShell 参数传入，不写入报告和仓库。正式 Web Search 未配置时，不应把“外网搜索成功”作为本次发布阻断项，但必须记录为未启用能力。
