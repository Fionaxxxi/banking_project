"""Publish only after planned runs and explicit semantic reviews are complete."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'datasets/finance_en_v1/evaluation'
RUN=BASE/'runs/en_baseline_v1'


def pct(n,d):return f'{n}/{d}（{100*n/d:.1f}%）' if d else '不适用'
def seconds(ms):return f'{ms/1000:.2f} 秒'


def main():
    s=json.loads((RUN/'summary.json').read_text(encoding='utf-8'))
    assert s['quality']['complete'] and s['performance']['complete']
    assert s['performance']['semantically_reviewed']==24
    q=s['quality']['overall'];p=s['performance'];lat=p['all_responses']
    rows=[]
    for f,v in s['quality']['by_format'].items():
        rows.append(f"| {f.upper()} | {v['answerable']} | {pct(v['answerable_correct'],v['answerable'])} | {pct(v['answerable_passage_grounded'],v['answerable'])} | {pct(v['correct_refusals'],v['unanswerable'])} |")
    failed=[r for r in s['quality']['rows'] if not r['strict_grounded_correct'] and r['eligible_for_primary']]
    failure_rows='\n'.join(f"| {r['case_id']} | {r['format']} | {r['rationale'].replace('|','/')} |" for r in failed)
    stages='\n'.join(f"| {stage} | {seconds(v['p50_ms'])} | {seconds(v['p95_ms'])} |" for stage,v in p['stage_timings'].items() if v)
    text=f'''# 英文金融资料测试集与首轮质量／性能基线

日期：2026-10-20。状态：测试集已冻结，计划内质量与性能运行完成，响应已由 Codex 按原件逐条评审。此处不声明独立人工评审或 M0 全量验收通过。

## 数据与执行条件

- 原件 29 份：20 PDF、3 DOCX、4 XLSX、2 Markdown；活动索引 28,771 片段、英文 BGE 384 维，无中文资料。
- 80 道英文题：67 道可回答、13 道无答案／适用性不足题。60 道开发题本轮运行，20 道题级保留题未运行。开发题覆盖全部 29 份资料。保留题与开发题共享来源，不能宣称文档独立或盲评；部分开发题与先前功能检查重合。
- `EN-066` 的 “initial payout” 同时可能指金额或支付类型，评审后隔离为歧义题。冻结题集和原始响应未改；主指标使用其余 59 题（46 道可回答、13 道无答案），含该题的原始严格统计另列。正式可评分题共 79 道，后续题集版本应修订该题措辞。
- 题目、答案与证据位于评测目录，没有进入文档、BM25 或向量索引。全部原件哈希与 67 道可回答题的原始证据位置已独立核对。金标准取自原件，不以系统回答或当前切块作为依据。
- 现有业务 Agent／PostgreSQL／Milvus／BM25 与真实 `qwen-plus`；未创建临时验收容器，未在本轮修复业务逻辑、替换原始失败或调整金标准。
- 混合检索 top_k=5；质量并发 2，性能串行 1。每次请求使用独立账号和会话，防止长期记忆串题。初始共用身份的试运行已单独归档并排除。
- 运行配置：英文向量模型，embedding rerank，Agent 问题改写及分层意图理解采用当前配置；温度 0.1。`qwen-plus` 是可变的服务端别名，无法保证远端权重永久一致。
- 题集 SHA256：`{s['benchmark_sha256']}`。安全配置、代码哈希、原始响应、逐题判定及输入审计均保留在同目录。

## 质量结果

| 指标 | 结果 |
| --- | --- |
| 全部题目答案正确（含正确拒答） | {pct(q['answer_correct'],q['reviewed'])} |
| 含隔离题的全部 60 次原始严格统计 | {pct(s['quality']['all_executed_including_quarantine']['answer_correct'],60)} |
| 可回答题答案正确 | {pct(q['answerable_correct'],q['answerable'])} |
| 可回答题答案正确且引用覆盖所需事实 | {pct(q['answerable_passage_grounded'],q['answerable'])} |
| 无答案题正确拒答／不作无依据断言 | {pct(q['correct_refusals'],q['unanswerable'])} |
| 引用的文件标识正确 | {pct(q['correct_document_citations'],q['citations'])} |
| 可回答题的引用支持实际作出的事实断言 | {pct(q['supporting_citations'],q['answerable_citations'])} |
| 引用来源 URL 与冻结原件清单一致 | {pct(q['matching_source_urls'],q['citations'])} |
| 返回独立结构化页码／工作表／单元格等字段 | {q['returned_structured_original_locators']}/{q['reviewed']} 题 |
| chunk ID 中包含工作表级定位 | {q['worksheet_ids_in_chunk_ids']}/{q['reviewed']} 题 |
| 最终回答或回退消息保持英文 | {pct(q['english_responses'],q['reviewed'])} |

引用片段级判定与整题完整性分开：有的引用只支持已回答的一个事实，但整题缺失其他所需事实，整题仍失败。正确引用文件不代表片段支持答案。结构化位置字段缺失不等于无法下载原件；工作表名嵌入 chunk ID 的粗定位另列统计，不能冒充单元格级定位。

| 格式 | 可回答题数 | 答案正确 | 答案与引用均正确 | 无答案题正确处理 |
| --- | --- | --- | --- | --- |
{chr(10).join(rows)}

API 状态计数：`{json.dumps(s['quality']['api_status_counts'],ensure_ascii=False)}`。HTTP 200 或 API `success` 均不自动计为答对；拒答可回答题、错公司、错期间、错单位或漏答关键事实均判失败。

没有将 API 内部 `hit_rate` 冒充证据召回率：当前响应未提供全部带排名的候选证据，故本轮未报告金标准 Recall@K。原件证据保留情况记录在 `gold_input_audit.json`，其中字符串／单元格出现情况仅是损失诊断，不是完整解析准确率。

## 串行性能基线

固定 12 题、每格式 3 题，按预定顺序运行两轮，共 24 次测量；另一次预热已排除。工作负载以事实提取为主，不代表复杂计算、最大上下文或高并发压力。

| 指标 | 结果 |
| --- | --- |
| 测量请求数 | {lat['n']} |
| 端到端 P50 | {seconds(lat['p50_ms'])} |
| 端到端 P95 | {seconds(lat['p95_ms'])} |
| 平均值 | {seconds(lat['mean_ms'])} |
| 最小／最大值 | {seconds(lat['min_ms'])} ／ {seconds(lat['max_ms'])} |
| HTTP／传输错误 | {p['transport_errors']} |

分位数采用 nearest rank；24 个样本的尾延迟只作初始对照，不建立容量或 SLO 结论。耗时包含本机 Agent、数据库／检索和远端模型调用，不包含浏览器、BFF、用户网络或冷启动。快拒答仍计入全部响应延迟，并在下表与语义正确回答分开：

'''
    for title,key in [('语义正确回答','correct_answer_latency'),('错误或拒答可回答题','incorrect_or_refused_answer_latency')]:
        v=p[key]
        text+=f"- {title}："+(f"{v['n']} 次，P50 {seconds(v['p50_ms'])}，P95 {seconds(v['p95_ms'])}。\n" if v else '无样本。\n')
    text+=f'''
API 阶段计时（各阶段可能重叠，不能机械相加）：

| 阶段 | P50 | P95 |
| --- | --- | --- |
{stages}

## 已观察问题与后续对照

1. 优先排查 PDF 财务表格的解析保留与入库完整性：部分原件数值未进入可检索片段，单纯调整生成提示词无法补回这些证据。
2. 排查公司、期间和表格行列的检索绑定：存在错误公司、正确文件错误行、仅取到表头或目录的结果。
3. 加强答案与证据的一致性：出现毛利润与营业利润混用、现金与现金加短期投资混用。诚实拒答可回答题也必须记为检索／问答失败。
4. 补齐英文回退消息及原件定位链路；工作表定位应进一步连接到行列、单元格和上下文标题。

本轮保持当前系统不变，后续修复应创建新运行目录，用同一冻结题集和相同工作负载比较，不覆盖本轮失败。20 道保留题仅在选定验收节点运行，并记录已使用状态。

## 逐题失败记录

| 题号 | 格式 | 原因（逐条评审记录） |
| --- | --- | --- |
{failure_rows}

## 范围限制

本版覆盖原生文本／表格、事实与多事实提取、显式计算、跨页计算及无答案处理；尚不覆盖扫描 OCR、图表推理、公式重算、复杂合并单元格、权限、多轮记忆与浏览器 UX。当前 4 份工作簿均无公式单元格。质量／性能基线建立完成不代表完整多模态能力或 M0 所有项目验收通过。

主要文件：`benchmark_v1.json`、`gold_input_audit.json`、`runs/en_baseline_v1/summary.json`、`adjudications.json`、`performance_adjudications.json`、`quality_raw.jsonl`、`performance_raw.jsonl`、`runtime_snapshot.json`、`effective_agent_settings.json`、`corpus_preflight.json`。
'''
    (BASE/'BASELINE_REPORT_ZH.md').write_text(text,encoding='utf-8')
    paths=[BASE/'benchmark_v1.json',BASE/'benchmark_v1.sha256',BASE/'README.md',BASE/'dataset_issues.json',BASE/'parsing_loss_diagnostic.json',BASE/'gold_input_audit.json',*RUN.glob('*.json'),*RUN.glob('*.jsonl'),BASE/'BASELINE_REPORT_ZH.md']
    receipt={p.relative_to(BASE).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}
    (BASE/'baseline_receipt.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    print('Published reviewed baseline report and hash receipt')


if __name__=='__main__':main()
