# M2 当前进度（2026-10-23）

以下为最新状态；后文2026-10-22首批实现章节保留为历史，不代表当前尚未接入。

统一 ParserV2 已接入企业/个人共同 Worker；004迁移、不可变解析/预览对象、质量复核审计、发布前保持旧版本、Chunk→检索→引用区域、BFF与原文阅读器均已部署。新增本地英文 OCR 训练数据挂载与 PNG/JPEG/WebP 入库；三个常规 compose 文件包含 M2。没有新增临时容器，现有29原件未重解析替换。

已完成实测：

- 49项解析/定位/工具回归、12项真实格式/旋转/加密损坏/预算/OCR表格、46项旧检索与精确词、23项真实隔离SQL目录边界、40项日期约束与Agent回归通过。
- 最终真实企业/个人44项：`datasets/m2_acceptance/m2-11723233f4f3-live.json`；四格式与TTL32项：`m2-formats-82a62e2af1.json`；对象写入失败恢复/租约围栏12项：`m2-recovery-35fd025fd4.json`。隔离测试资料清理完毕，首次失败 fixture 已按确切 tombstone 重试物理删除。
- 浏览器复核11项、图片问答/引用定位/撤权8项通过，桌面与390px移动截图已检查，类型检查与生产构建成功。`outputs/upgrade/m2-browser*` 保存证据。
- 固定合成英文扫描金标准四旋转：CER0、区域召回1、重复0。首次金标准发现旋转页面阅读顺序错误；修复逻辑排序坐标，保留独立预览坐标，原阈值复测通过。首次失败与复测结果并存。
- 59题开发回归已受托逐题审查通过，来源聚类bootstrap10000次：回答差值0pp/下界0pp，引用准确率差值+1.3889pp/下界0pp。20题留出与EN-066未使用。Qwen3.7额度耗尽后用户指定qwen-max接续，所有响应/模型/失败尝试保留。
- 表格检索补充修复：qwen-max在EN-041两条性能请求的工具参数中删去HSBC，错误召回其他企业；已对文档/表格检索统一绑定canonical query，41项组件回归通过，保留两条语义失败，仅补测这两条后正确回答32309。新增企业目录通用复核入口并执行浏览器确认。
- 日期替代缺陷：EN-073问2030却答2023，已保存失败裁决并修复通用显式日期一致性检查，仅补测失败题后正确拒答。另两次HTTP404来自企业临时测试资料清理与并行问答来源校验竞争；隔离资料清理后仅重测两题并继续剩余。
- 初次宿主机测试缺psycopg、SQL测试漏设测试DSN均为setup失败，改在既有Agent容器/隔离SQL schema运行后通过，未将setup失败计为产品通过。

最终更新：M2已恢复，模型五个别名均为qwen-max，29原件逐一对象哈希一致，服务/网页HTTP200。M2有效24条P9535189.99ms；含共享查询约束修复的M1同模型对照有效24条P9537112.46ms，比例0.9482，绝对/相对门槛通过；双方原始26次尝试全部保留。原始M1对照的两次错误响应与漏资源预热500保留，只补测两条失败。M1归档未修改；共享修复只在隔离副本的同一函数上，协议/原始与修订manifest均保留。该比较是累计开发基线，不称未经修改M1的因果对照。最终统一门禁143通过、0失败，**M2放行**，见 [最终验收记录](M2_FINAL_ACCEPTANCE_20261023_ZH.md)。原qwen3.7门槛保留，不用异模型历史结果充当qwen-max同模型对照。

---

# M2 结构化解析与 OCR 实施记录

2026-10-22 开始。基线为已放行 M1：`outputs/upgrade/m1-final-20261022-qwen37/report.json`、`source_snapshot.zip`、`archive_manifest.json`。本阶段不覆盖该基线，不重解析替换现有 29 份业务原件；新能力先在隔离样本中验证。

## 参考实现核对

按用户指示，以 [AI-QA-Assistant optimization](https://github.com/SCUT-Elite-Camp/AI-QA-Assistant/tree/optimization) 为整个升级的设计参考。本地快照位于 `.tmp/repo-comparison/AI-QA-Assistant-optimization`。已通过 GitHub 连接器读取当前目录并比对 Git blob 指纹：

| 参考文件 | 上游 blob | 采用的设计 |
| --- | --- | --- |
| `data-pipeline/parsers/ocr_backends.py` | `c9dc190f70e782132482c131f962753318283fb4` | 页质量、区域候选、原生/OCR 去重、不可用诊断 |
| `data-pipeline/parsers/table_router.py` | `7ac50f4642a3dbe563fbe2755588581f1bfdacc5` | 解释性质量证据、备用后端路由、accepted/review/rejected |
| `data-pipeline/parsers/pdf_layout.py` | `e1720fdce96c65a88ec4d25f237d0de30fb8722f` | 布局与来源区域映射 |
| `data-pipeline/parsers/table_backends.py` | `3f1adf57c290536ed7c85a4611adfae855ee7d59` | 已补读上游更新：无框表格信号、原生字符顺序恢复、合并表头几何检查 |

前三项本地快照与当前上游一致；表格后端快照较旧，已补读上游。参考仓库根目录未发现明确 LICENSE 文件，因此当前为参考机制独立适配，没有整文件复制。未来如直接引入源码，应先明确适用授权。用户已授权参考设计，不因此额外暂停开发。

坐标适配依据 [PyMuPDF Page 官方说明](https://pymupdf.readthedocs.io/en/latest/page.html)：提取坐标为未旋转页坐标，使用 `rotation_matrix` 映射至标准预览。测试覆盖 0/90/180/270 度及裁切框；归一化 bbox 与 native pt 坐标分开保存。

## 已落地的首批代码

- `data-pipeline/parsing/contracts.py`：严格 ParseRequest/ParseResultV2、PageIR、Region、ParsedBlock、CellV2、TableArtifact；逐页核对完整性，禁止未计入页面、错误的 complete 或带失败页的 accepted。
- `quality.py`：原始值与 Decimal 标准化分开；歧义分隔符不猜测；公式缓存未经核对不作为确定值；越界/重叠 span 为拒绝条件，而非平均分掩盖。无表格时不编造表格满分。
- `ocr.py`、`ocr_worker.py`：可选 Tesseract CLI / PyMuPDF-Tesseract 独立子进程的能力检测、硬超时、输入字节/像素上限、行聚合和空间/文字去重；不伪造默认 OCR 置信度。PyMuPDF 未提供识别分数时明确记录 null/unavailable。
- `service.py`：可选新解析入口，保留原生正文，页预算超限显式计入 failed_pages；预览像素预算；缺失/失败/空 OCR 单独诊断；保留原始 PDF 单元格几何、DOCX/XLSX 原生锚点；parser/dependency/config 指纹。
- `chunks.py`：复用旧切片器，将版本、解析 run、区域和 Unicode code point 原文 span 带入 Chunk 元数据；无法精确映射时不伪造 offset。

代码为 opt-in API，尚未接管正式 Worker。运行中的 M1 服务及其发布、权限、清理逻辑未修改。

## 已执行验证

`outputs/upgrade/m2-development/parse-core-regression-v3-junit.xml`：**28/28 通过**，包括 22 个新契约/解析边界用例及 6 个既有 PDF、CellIR、CSV/XLSX 保留回归。使用工作区隔离临时目录，未向业务库写入。初次默认 pytest 临时目录因沙箱不可写发生 setup 错误，改用工作区 basetemp 后测试通过；不把 setup 错误算作产品通过。

真实原生 PDF 表格与 XLSX 样本在测试内生成、解析；OCR 缺失/超时/空结果使用显式替身。另已执行独立真实 OCR：`eval/upgrade/run_m2_parse_smoke.py --output outputs/upgrade/m2-development/real-ocr-repeatable`，**6/6 通过**，实际扫描 PDF 恢复金额 12,345 与 6,789、识别方法/区域/页面完整性正确，无伪造表格。报告 `real-ocr-repeatable/report.json` 及 `parse-result.json` 保存完整结果。该样本为自行生成的单页英文财务扫描页，不代表复杂扫描或企业/个人入库端到端通过。

训练数据来自 `https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/eng.traineddata`，下载到项目 `models/tessdata/eng.traineddata`；SHA256 `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2`。未安装全局软件。默认 CLI 路由仍显式报告缺失；真实样本显式选用 PyMuPDFOCR，识别进程有硬超时，原生 PDF 提取本身的进程隔离仍待完成。

## 尚待完成的 M2 范围

- 真实 OCR 后端和训练数据的可复现安装、扫描/混排/页眉有字正文图片样本；区域裁剪/合并、低质量原生块替换、双栏与小字阅读顺序、OCR 质量实测。
- 表格多后端真实路由、多层/合并表头、span 精确恢复和跨页拼接/冲突拒绝；OCR 表格不得凭文字识别通过而 accepted。
- 原生解析整体/逐页硬超时进程隔离；当前仅在页间检查整体 deadline，OCR 子进程使用硬超时。
- 质量复核原结果/修订/操作者/时间/原因记录，预览对象持久化、删除清理和当前授权访问。
- 将新 IR、三表示、区域和复核状态接入企业/个人共同 Worker、索引、检索、引用与前端；未放行的结构化结果不得进入确定性数值取数路径。
- 固定 M2 样本/阈值/契约及独立验收入口；企业/个人同原件的真实端到端隔离、旧检索/Parent/精确词质量与性能回归。

**阶段状态：开发中，未完成 M2 验收，不宣称 M2 放行。**
