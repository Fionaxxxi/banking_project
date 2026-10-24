"""Collect public, original English financial DOCX/XLSX/Markdown sources."""
from datetime import datetime, timezone
import concurrent.futures
import hashlib
import io
import json
from pathlib import Path
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "datasets/finance_en_v1"


def fetch(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"}), timeout=60) as response:
        data = response.read(30 * 1024 * 1024 + 1)
        if len(data) > 30 * 1024 * 1024:
            raise ValueError("source exceeds 30 MiB")
        return data, response.url


def sources():
    rows = [
        dict(id="hsbc-2024-data-pack", title="HSBC 4Q 2024 Data Pack", format="xlsx", period="2024Q4", source_url="https://www.hsbc.com/-/files/hsbc/investors/hsbc-results/2024/annual/pdfs/hsbc-holdings-plc/250219-4q-2024-data-pack-excel.xlsx"),
        dict(id="hsbc-2024-tlac", title="HSBC Capital and TLAC Instruments Main Features 31 December 2024", format="xlsx", period="2024-12-31", source_url="https://www.hsbc.com/-/files/hsbc/investors/hsbc-results/2024/annual/pdfs/hsbc-holdings-plc/250219-capital-and-other-tlac-eligible-instruments-main-features-31-december-2024-excel.xlsx?sc_lang=en-gb"),
        dict(id="hsbc-2024-esg", title="HSBC ESG Datapack 2024", format="xlsx", period="2024", source_url="https://www.hsbc.com/-/files/hsbc/investors/hsbc-results/2024/annual/pdfs/hsbc-holdings-plc/250219-esg-datapack-2024-excel.xlsx?sc_lang=en-gb"),
        dict(id="boe-statistics-validation-2022", title="Bank of England Statistics Validations v1.3.0 October 2022", format="xlsx", period="2022-10", source_url="https://www.bankofengland.co.uk/-/media/boe/files/statistics/data-collection/statistical-forms-taxonomy/october-2022/boe-statistics-validations-v130-october-2022.xlsx", scope="Historical reporting validation rules; not a claim of current applicability"),
    ]
    for guid, sid in [("390701539097118625","wb-bali-fintech-2018-en"),("411981468207244137","wb-financial-consumer-action-plan-en"),("942731468217776948","wb-financial-consumer-practices-en")]:
        try:
            metadata = json.loads(fetch(f"https://search.worldbank.org/api/v3/wds?format=json&fl=*&guid={guid}")[0])
            record = next(v for v in metadata["documents"].values() if isinstance(v,dict) and v.get("guid")==guid)
            url = record["wrdurl"]
            if record["lang"] != "English" or not url.lower().endswith(".docx"):
                raise ValueError("source is not a native English DOCX")
            url = url.replace("http://documents.worldbank.org", "https://documents1.worldbank.org").replace("https://documents.worldbank.org", "https://documents1.worldbank.org")
            title = next(v["docna"] for v in record["docna"].values())
            rows.append(dict(id=sid,title=title,format="docx",period=record.get("docdt"),source_url=url,
                landing_url=f"https://documents.worldbank.org/en/publication/documents-reports/documentdetail/{guid}"))
        except Exception as exc:
            rows.append(dict(id=sid, format="docx", discovery_error=f"{type(exc).__name__}: {exc}"))
    for repo, files in [("finos/common-domain-model",["README.md","SCOPE.md"]),("finos/financial-objects",["README.md"])]:
        try:
            info = json.loads(fetch(f"https://api.github.com/repos/{repo}")[0])
            commit = json.loads(fetch(f"https://api.github.com/repos/{repo}/commits/{info['default_branch']}")[0])["sha"]
            for filename in files:
                sid = repo.split("/")[1] + "-" + filename.replace(".md", "").lower()
                rows.append(dict(id=sid,title=f"FINOS {repo.split('/')[1]} {filename}",format="md",period="snapshot-2026-10-20",source_url=f"https://raw.githubusercontent.com/{repo}/{commit}/{filename}",landing_url=f"https://github.com/{repo}/blob/{commit}/{filename}",commit=commit,repository_archived=info.get("archived",False),scope="Original financial industry project documentation; not corporate financial results"))
        except Exception as exc:
            rows.append(dict(id=repo.split("/")[1],format="md",discovery_error=f"{type(exc).__name__}: {exc}"))
    return rows


def collect(row):
    row.update(language="en", origin="official_public_original", use_scope="Local retrieval and evaluation; retain source attribution; no inferred redistribution rights")
    try:
        if row.get("discovery_error"):
            raise ValueError(row["discovery_error"])
        target = BASE / "originals" / f"{row['id']}.{row['format']}"
        data, url = fetch(row["source_url"])
        if row["format"] in {"docx", "xlsx"}:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                required = "word/document.xml" if row["format"]=="docx" else "xl/workbook.xml"
                if required not in archive.namelist():
                    raise ValueError("OOXML package does not match expected format")
        else:
            text = data.decode("utf-8")
            if len(text.strip()) < 100 or text.lstrip().lower().startswith("<!doctype html"):
                raise ValueError("not substantive original Markdown")
        target.write_bytes(data)
        row.update(status="downloaded",path=target.relative_to(ROOT).as_posix(),resolved_url=url,
            sha256=hashlib.sha256(data).hexdigest(),bytes=len(data),downloaded_at=datetime.now(timezone.utc).isoformat())
    except Exception as exc:
        row.update(status="download_failed",error=f"{type(exc).__name__}: {str(exc)[:300]}")
    print(row["id"],row["status"],flush=True)
    return row


def main():
    (BASE / "originals").mkdir(parents=True,exist_ok=True)
    rows = sources()
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        records = list(pool.map(collect, rows))
    (BASE / "supplement_manifest.json").write_text(json.dumps(dict(version="finance_en_v1",records=records),ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(dict(downloaded=sum(r["status"]=="downloaded" for r in records),failed=sum(r["status"]!="downloaded" for r in records))))


if __name__ == "__main__":
    main()
