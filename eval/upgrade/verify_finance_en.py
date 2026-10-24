"""English-only catalogue/source checks and one question per source format."""
import http.cookiejar
import json
import os
from pathlib import Path
import re
import time
import urllib.request


def main():
    import jwt
    base = Path("/app/datasets/finance_en_v1")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    with opener.open("http://web:3000/api/session",timeout=15) as response:
        response.read()
    with opener.open("http://web:3000/api/documents?page_size=100",timeout=60) as response:
        listing=json.load(response)
    items=listing.get("items",[])
    if len(items)!=29 or any(item["doc_id"].startswith("zh-v1-") for item in items):
        raise ValueError("English-only catalogue count mismatch")
    source_checks=[]
    for doc_id,signature in [("fb-v1-amcor-2023-10k",b"%PDF-"),("en-v1-wb-bali-fintech-2018-en",b"PK"),("en-v1-hsbc-2024-data-pack",b"PK"),("en-v1-common-domain-model-readme",None)]:
        with opener.open(f"http://web:3000/api/documents/{doc_id}/source",timeout=30) as response:
            data=response.read(100)
            good=bool(data) if signature is None else data.startswith(signature)
        source_checks.append(dict(doc_id=doc_id,original_accessible=good))
    now=int(time.time())
    claims=dict(sub="english-corpus-setup-check",tenant_id="default",roles=["analyst"],permissions=["read","search","research"],iat=now,exp=now+1800)
    for claim,key in (("iss","JWT_ISSUER"),("aud","JWT_AUDIENCE")):
        if os.getenv(key):claims[claim]=os.environ[key]
    token=jwt.encode(claims,os.environ["JWT_SECRET"],algorithm="HS256")
    cases=[
        ("pdf","Based on AMCOR's 2023 annual report, which industry does the company primarily operate in? Answer in English and cite the report.","fb-v1-amcor-2023-10k"),
        ("docx","According to the World Bank Bali Fintech Agenda Chapeau Paper, what are two objectives of the agenda? Answer in English and cite the document.","en-v1-wb-bali-fintech-2018-en"),
        ("xlsx","In the HSBC 4Q 2024 Data Pack, what is reported Group profit before tax for the year to date ended 31 December 2024, rather than the quarter alone? Give the amount in the source's $m units and cite the spreadsheet.","en-v1-hsbc-2024-data-pack"),
        ("md","What does the FINOS Common Domain Model standardize about financial products, trades and their lifecycle? Answer in English and cite its documentation.","en-v1-common-domain-model-readme"),
    ]
    report=dict(purpose="English corpus setup checks; not formal M0 quality/performance acceptance",catalogue_documents=len(items),chinese_documents=0,source_checks=source_checks,model="qwen-plus",cases=[])
    for kind,query,expected in cases:
        print("Checking English",kind,"question",flush=True)
        started=time.monotonic()
        try:
            request=urllib.request.Request("http://127.0.0.1:8000/api/chat",data=json.dumps(dict(query=query,top_k=5,retrieval_mode="hybrid",session_id=f"finance-en-setup-{now}-{kind}")).encode(),headers={"Authorization":f"Bearer {token}","Content-Type":"application/json"})
            with opener.open(request,timeout=180) as response:payload=json.load(response)
            answer=payload.get("answer","")
            citation=any(c.get("doc_id")==expected for c in payload.get("citations",[]))
            result=dict(format=kind,query=query,response=payload,english_answer=bool(re.search(r"[A-Za-z]",answer)) and not bool(re.search(r"[\u4e00-\u9fff]",answer)),expected_source_cited=citation,seconds=round(time.monotonic()-started,2))
            if kind=="xlsx":
                result.update(expected_scalar=32309,expected_unit="$m",source_sheet="Group income statement",source_cell="H15",raw_scalar_present="32309" in answer.replace(",", ""))
        except Exception as exc:
            result=dict(format=kind,query=query,error=f"{type(exc).__name__}: {exc}")
        report["cases"].append(result)
        (base/"setup_check.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps({k:v for k,v in result.items() if k not in {"response","query"}},ensure_ascii=False),flush=True)
    print(json.dumps(dict(catalogue_documents=len(items),cases=len(report["cases"]),english_with_expected_citation=sum(r.get("english_answer",False) and r.get("expected_source_cited",False) for r in report["cases"])),ensure_ascii=False),flush=True)


if __name__=="__main__":
    main()
