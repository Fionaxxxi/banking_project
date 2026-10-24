# M2 验收

M1 已验收源码、59题开发集、29份英文原件保持冻结；20题留出集和 EN-066 隔离题不参与调参。

真实依赖运行在现有 Agent/Worker、PostgreSQL、Milvus、MinIO 和 Web 容器。使用三份常规 compose 文件：production、finance-en、m2。M2 对照 override 只用于验收，脚本 finally 恢复普通 M2 挂载，不覆盖工作区源码。

执行顺序：

1. `run_m2_live.py`、`run_m2_formats_live.py`、`run_m2_review_recovery.py`：隔离的企业/个人、四格式、TTL、复核故障恢复。
2. `browser_m2.cjs`、`browser_m2_locations.cjs`：真实复核、发布、图片问答、服务端区域高亮与撤权；输出桌面/移动截图。浏览器资料自动清理。
3. `run_m2_gold.py --output <new-directory>`：固定英文合成扫描页四旋转的字符错误率、区域召回、重复块，首次失败及修复复测均保留。
4. `run_m2_candidate.py --phase quality`：保留全部尝试，只补测未完成或显式指定失败题。`review_m2.py --packet --compact` 输出完整审查材料；受托逐题审阅结果与原始响应 SHA256 绑定，再以来源聚类 bootstrap10000次对比 M1。
5. `run_m2_performance.ps1`：串行 M2 24请求及M1归档源码的 qwen-max24对照（表格查询实体约束为双方共享正确性修复）；正式样本保留全部耗时，预热单列。原始未修复M1对照发现相同HSBC语义失败，保留原始样本，冻结共享修复协议后只补测失败请求；因此结果是有共享修复披露的累计开发对照，不能称未经修改M1的因果实验。相对上限15%、绝对上限51907.03ms 在测量前固定。原 qwen3.7 的31158.3645ms门槛保留，不能当作 qwen-max 同模型基线。
6. 恢复 M2 后 `capture_m2_runtime.py` 校验运行配置及29原件哈希，再调用统一入口 `deploy/upgrade_acceptance.py --stage M2 --live-report ...`。缺失、失败、旧 hash 或未经内容审查的响应均不放行。

历史质量先用 qwen3.7-max，额度耗尽后用户指定 qwen-max 接续。结果属于有披露的分段开发回归，不是独立留出准确率或模型因果比较。OCR 金标准是可复现合成英文财务页面，不能代表任意扫描财报质量；困难页面、未确认公式、OCR 表格进入复核。视觉解释、确定性 Cell 查询/计算与 Wiki 属于后续阶段。
