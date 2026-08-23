# 飞书知识库同步配置

## 1. 当前能力

飞书同步器提供：

- 企业自建应用 `tenant_access_token` 自动获取与缓存。
- Wiki 空间树递归遍历及分页。
- 新版飞书文档（`docx`）块级提取，支持标题、段落、列表、公式文本和表格单元格。
- 按 `revision_id` 增量更新。
- 文档删除后同步删除 Milvus 分块、Document Store 文件和本项目 ACL。
- 每个空间独立并发锁、失败记录以及最近 100 次运行审计。
- 自动重建 BM25，并写入 Milvus、Document Store 和权限表。
- 非 `docx` 节点不会静默丢弃，会记录在状态文件的 `unsupported_nodes` 中。

## 2. 飞书开放平台配置

1. 在飞书开放平台创建“企业自建应用”。
2. 在权限管理中申请知识库和云文档只读权限。权限名称会随开放平台版本调整，应至少能够：读取知识空间节点、读取新版文档元数据、读取文档所有块。
3. 发布应用版本并由企业管理员审核。
4. 将应用或应用机器人加入目标知识库成员，并授予可阅读权限。只有申请 API scope 但未把应用加入知识库，仍可能返回无权限或资源不存在。
5. 在“凭证与基础信息”复制 App ID 和 App Secret。

飞书文档以 Block 组织内容，本同步器按块恢复结构；使用应用身份调用时，可访问的数据范围仍由应用自身权限控制。[飞书开放平台](https://open.feishu.cn/)

## 3. 本地配置

```powershell
cd D:\bank_agent
Copy-Item .\data-pipeline\.feishu.env.example .\data-pipeline\.feishu.env
notepad .\data-pipeline\.feishu.env
```

填写：

```env
FEISHU_APP_ID=cli_xxxxxxxxxxxxxxxx
FEISHU_APP_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
FEISHU_BASE_URL=https://open.feishu.cn
FEISHU_WEB_BASE_URL=https://your-company.feishu.cn
FEISHU_TENANT_ID=default
FEISHU_VISIBILITY=all
FEISHU_SUBJECT_IDS=
```

权限映射：

- `all`：当前 `FEISHU_TENANT_ID` 的全员可见。
- `users`：`FEISHU_SUBJECT_IDS=user-a,user-b`。
- `departments`：`FEISHU_SUBJECT_IDS=dept-a,dept-b`。

`.feishu.env` 已加入 `.gitignore`，不要提交 App Secret。

## 4. 获取 Space ID

Space ID 不是 Space 名称。可在飞书 API 调试台调用“获取知识空间列表”，复制目标空间的 `space_id`；也可以从知识库节点接口返回结果中取得。应用必须已经成为该知识库成员。

## 5. 运行

单次同步：

```powershell
.\deploy\feishu_sync.ps1 -SpaceId "你的_space_id"
```

每 15 分钟同步：

```powershell
.\deploy\feishu_sync.ps1 -SpaceId "你的_space_id" -IntervalSeconds 900
```

状态文件：

```text
D:\bank_agent\data-pipeline\data\feishu-sync\<space_id>.json
```

查看最近结果：

```powershell
$state = Get-Content ".\data-pipeline\data\feishu-sync\你的_space_id.json" -Raw | ConvertFrom-Json
$state.last_run | ConvertTo-Json -Depth 10
```

首次运行处理所有 `docx`；后续只处理 `revision_id` 变化的文档。删除节点将在下一轮同步中传播到本地索引和 ACL。
