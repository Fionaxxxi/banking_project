"""Download a provenance-pinned Chinese financial corpus; no credentials required."""
import concurrent.futures
import hashlib
import json
from pathlib import Path
import urllib.request
import zipfile
import io
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "datasets/finance_zh_v1"
SOURCES = [
    ("bali-fintech-2018", "巴厘金融科技议程前言文件", "2018-09-19", "docx", "https://documents1.worldbank.org/curated/en/533261539097716238/130563-BR-PUBLIC-on-10-11-18-2-30-AM-Chinese-BFA-2018-Sep-Bali-Fintech-Agenda-Board-Paper.docx"),
    ("china-soe-2019", "中国的国有企业对GDP和就业的贡献有多大", "2019-07-15", "docx", "https://documents1.worldbank.org/curated/en/390691565249400884/How-Much-Do-State-Owned-Enterprises-Contribute-to-China-s-GDP-and-Employment.docx"),
    ("cmb-2024", "招商银行2024年度报告", "2024", "pdf", "https://vpr.hkma.gov.hk/statics/assets/doc/100255/ar_24/ar_24_chi.pdf"),
    ("cmb-2023", "招商银行2023年度报告", "2023", "pdf", "https://vpr.hkma.gov.hk/statics/assets/doc/100255/ar_23/ar_23_chi.pdf"),
    ("boc-2024", "中国银行2024年度报告", "2024", "pdf", "https://vpr.hkma.gov.hk/statics/assets/doc/100011/ar_24/ar_24_chi.pdf"),
    ("boc-2023", "中国银行2023年度报告", "2023", "pdf", "https://vpr.hkma.gov.hk/statics/assets/doc/100011/ar_23/ar_23_chi.pdf"),
    ("cmbc-2024", "中国民生银行2024年度报告", "2024", "pdf", "https://vpr.hkma.gov.hk/statics/assets/doc/100311/ar_24/ar_24_chi.pdf"),
    ("pingan-esg-2024", "中国平安2024可持续发展报告", "2024", "pdf", "https://www1.hkexnews.hk/listedco/listconews/sehk/2025/0319/2025031901151_c.pdf"),
    ("hk-finance-2026", "香港金融服务业统计表2026年版", "2026", "xlsx", "https://www.censtatd.gov.hk/en/data/stat_report/product/FA100091/att/B72604FA2026XXXXB01.xlsx"),
    ("pbc-afre-q1-2025", "2025年一季度地区社会融资规模增量统计表", "2025Q1", "xlsx", "https://www.pbc.gov.cn/diaochatongjisi/fileDir/resource/cms/2025/05/2025051514404575389.xlsx"),
    ("capital-qualifying-2023", "商业银行资本管理办法附件1资本工具合格标准", "2023-11", "docx", "https://www.gov.cn/zhengce/202311/P020231103390040496687.docx"),
    ("capital-risk-class-2023", "商业银行资本管理办法附件2信用风险权重法风险暴露分类标准", "2023-11", "docx", "https://www.gov.cn/zhengce/202311/P020231103390040565864.docx"),
    ("capital-tier3-2023", "商业银行资本管理办法附件23第三档商业银行资本监管规定", "2023-11", "docx", "https://www.gov.cn/zhengce/202311/P020231103390041833850.docx"),
]


def collect(source):
    sid, title, period, ext, url = source
    path = TARGET / "originals" / f"{sid}.{ext}"
    record = dict(id=sid, title=title, period=period, language="zh", format=ext,
                  source_url=url, path=path.relative_to(ROOT).as_posix(),
                  origin="official_public_download", use_scope="本地检索与评测；保留来源；不推定开放再分发许可")
    try:
        if not path.exists():
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with opener.open(request, timeout=60) as response:
                content = response.read(50 * 1024 * 1024 + 1)
                record["resolved_url"] = response.url
            if len(content) > 50 * 1024 * 1024:
                raise ValueError("file exceeds 50 MiB")
            if ext == "pdf" and not content.startswith(b"%PDF-"):
                raise ValueError("not a PDF")
            if ext in {"docx", "xlsx"}:
                with zipfile.ZipFile(io.BytesIO(content)) as archive:
                    required = "word/document.xml" if ext == "docx" else "xl/workbook.xml"
                    if required not in archive.namelist():
                        raise ValueError("wrong OOXML type")
            path.write_bytes(content)
        content = path.read_bytes()
        record.update(status="downloaded", bytes=len(content), sha256=hashlib.sha256(content).hexdigest(),
                      downloaded_at=datetime.now(timezone.utc).isoformat())
    except Exception as exc:
        record.update(status="download_failed", error=f"{type(exc).__name__}: {str(exc)[:200]}")
    print(sid, record["status"], flush=True)
    return record


def main():
    (TARGET / "originals").mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(collect, SOURCES))
    previous = TARGET / "manifest.json"
    if previous.exists():
        rows.extend(row for row in json.loads(previous.read_text(encoding="utf-8"))["records"]
                    if row.get("origin") == "project_authored_guidance")
    (TARGET / "manifest.json").write_text(json.dumps(dict(version="finance_zh_v1", records=rows), ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"downloaded": sum(r["status"] == "downloaded" for r in rows), "failed":sum(r["status"] != "downloaded" for r in rows)}))


if __name__ == "__main__":
    main()
