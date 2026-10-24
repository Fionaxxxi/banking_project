"""One setup check through the BFF and Agent after FinanceBench publication."""
import http.cookiejar
import json
import os
from pathlib import Path
import re
import time
import urllib.request


def main():
    import jwt
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    with opener.open("http://web:3000/api/session", timeout=15) as response:
        response.read()
    with opener.open("http://web:3000/api/documents?page_size=100", timeout=30) as response:
        listing = json.load(response)
    items = listing.get("items", [])
    financebench = [item for item in items if item["doc_id"].startswith("fb-v1-")]
    chinese = [item for item in items if item["doc_id"].startswith("zh-v1-")]
    if len(financebench) != 20 or len(chinese) != 9:
        raise ValueError(f"unexpected BFF listing counts: {len(financebench)}, {len(chinese)}")
    with opener.open(f"http://web:3000/api/documents/{financebench[0]['doc_id']}/source", timeout=30) as response:
        source_ok = response.read(5) == b"%PDF-"
    now = int(time.time())
    claims = dict(sub="financebench-setup-check", tenant_id="default", roles=["analyst"], permissions=["read","search","research"], iat=now, exp=now+300)
    for field, setting in (("iss","JWT_ISSUER"),("aud","JWT_AUDIENCE")):
        if os.getenv(setting):
            claims[field] = os.environ[setting]
    token = jwt.encode(claims, os.environ["JWT_SECRET"], algorithm="HS256")
    question = "根据AMCOR的2023年度10-K财务报告，这家公司主要从事哪个行业？请用中文回答并引用资料。"
    request = urllib.request.Request("http://127.0.0.1:8000/api/chat", data=json.dumps(dict(query=question, top_k=5, retrieval_mode="hybrid", session_id=f"financebench-setup-{now}")).encode(), headers={"Authorization":f"Bearer {token}","Content-Type":"application/json"})
    with opener.open(request, timeout=180) as response:
        answer = json.load(response)
    report = dict(purpose="增量入库功能检查，非质量/性能基线或M0验收", bff_documents=len(items),
        financebench_documents=len(financebench), original_chinese_documents=len(chinese), source_pdf_accessible=source_ok,
        query=question, response=answer, chinese_answer=bool(re.search(r"[\u4e00-\u9fff]", answer.get("answer", ""))),
        financebench_citation=any(c.get("doc_id", "").startswith("fb-v1-") for c in answer.get("citations", [])),
        expected_amcor_citation=any(c.get("doc_id") == "fb-v1-amcor-2023-10k" for c in answer.get("citations", [])))
    Path("/app/datasets/financebench_v1/setup_check.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k!="response"},ensure_ascii=False))
    print(answer.get("answer", ""))


if __name__ == "__main__":
    main()
