# M0 验收工件

入口：`python deploy/upgrade_acceptance.py --stage M0 --suite all --profile local --scope mixed --run-id m0-local-001`。

需 Python 3.11+、Pydantic 2；离线校验不访问业务存储。结果写入 `outputs/upgrade/<run-id>/`，拒绝覆盖。退出码 1 为失败，2 为基线/阈值/人审阻断，0 要求全部门禁通过。profile/scope 是请求记录，不表示已执行相应在线业务。suite 只选择契约检查，样本完整性及硬门禁不会被跳过。

可通过 `--regression-junit`（可重复）导入 L0 执行结果、`--integration-junit` 导入 L1 结果；`--model-report` 导入真实模型报告（重新评分并校验模型、样本及 prompt 哈希），`--live-report` 导入真实 Agent HTTP 报告。组件报告不能覆盖完整 BFF/浏览器、人审或性能门禁。

`--release-receipt` 接受实际操作人提供的回执：六项旧链路观察必须逐项有布尔断言、证据附件路径/hash；人审姓名/时间/决定、至少 20 个有效直接 RAG 性能样本、冻结预算与源码/样本 hash 必须齐全，且所有导入结果无失败、无跳过，才可能退出 0。模板见 `release_receipt.template.json`。回执仅限本地可信操作者，附件校验不等于证明语义质量；不能由代理自填人审批准，也不能用回执掩盖当前问答失败。

测试：`python -m unittest discover -s eval/upgrade -p "test_*.py"`。

`schemas/` 为 Pydantic 生成的 JSON Schema 草案，模型变更必须同步导出并通过 schema drift 检查。`contract_cases.json` 是正负例，`fixtures.json` 是合成数据来源/hash/权限域/预期数字与单位；机器标签尚未获人工验收。`baseline_cases.json` 保存旧能力动作与断言；`thresholds.json` 保存候选阈值与未决绝对预算。实际源码调用链、风险、兼容和转存规则见 `docs/upgrade/M0_ADR_ZH.md`。

`source_inventory.json` 冻结真实 API 挂载、模型字段和 SQL 声明；`module_tasks.json` 是后续适配任务。`state_contract.py` 是离线状态规格，不替代生产事务与 Worker fencing。完整实际执行、初轮失败与复验边界见 `docs/upgrade/M0_ACCEPTANCE_ZH.md`。

真实模型组件可直接用已有本机环境运行：`python eval/upgrade/model_baseline.py --model qwen-plus --config agent/.env --output outputs/upgrade/<new-model-run>`；只读取模型服务配置，使用合成样本，最多六次调用、每次 384 输出 token，无重试或服务回退。需要明示授权后运行，不由离线 runner 自动调用。

已有固定容器 `bank-agent-m0-runner` 可启动/复用，避免每次新建。真实存储环境为 `deploy/docker-compose.m0.yml`，必须使用独立项目及报告目录，不能改用生产卷；停止后内存数据清空，样本应重新导入。`live_agent_baseline.py` 必须在 tmpfs 数据挂载的隔离容器中运行；记录了真实模型 + BM25 + JWT，但不宣称生产 hybrid/BFF 已通过。

源码 manifest 只记录指定代码根下的源码文件路径与 SHA-256，不读取 Git 历史、环境文件或业务数据；配置只记录环境变量是否存在，不加载 .env，不输出 URL/密钥。CPU/GPU/依赖检测与本机端口探测仅代表当前进程环境，模型服务就绪必须另行验证。

## 用户委托评审（2026-10-20）

用户明确要求由 Codex 判定答案及溯源。v1 回执继续要求真实人审身份；v2 使用 quality_review、user_delegated_agent 模式及用户授权原文/hash，明确记录代理评审，不冒充独立人审。v2 额外读取真实质量汇总，要求 59 道有效开发题全部严格通过，并核对性能样本均答对、无传输错误及冻结的绝对/相对预算。未通过时不能生成放行结果。
