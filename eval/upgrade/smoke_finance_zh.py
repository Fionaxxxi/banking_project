"""One Chinese end-to-end setup check, not an M0 acceptance run."""
import json
import os
from pathlib import Path
import re
import time
import urllib.request


def main():
    import jwt
    now = int(time.time())
    claims = dict(sub="corpus-setup-check", tenant_id="default", roles=["analyst"],
                  permissions=["read", "search", "research"], iat=now, exp=now+300)
    for claim, key in (("iss", "JWT_ISSUER"), ("aud", "JWT_AUDIENCE")):
        if os.getenv(key):
            claims[claim] = os.environ[key]
    token = jwt.encode(claims, os.environ["JWT_SECRET"], algorithm="HS256")
    query = "请用中文回答：招商银行2024年度报告中，2024年本集团营业收入是多少？请注明原始单位并引用资料。"
    payload = dict(query=query, top_k=5, retrieval_mode="hybrid", session_id=f"finance-zh-setup-{now}")
    request = urllib.request.Request("http://127.0.0.1:8000/api/chat", data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    started = time.monotonic()
    with opener.open(request, timeout=180) as response:
        result = json.load(response)
    answer = result.get("answer", "")
    citations = result.get("citations") or []
    report = dict(purpose="入库后的单次中文问答功能确认；非M0验收", query=query,
        seconds=round(time.monotonic()-started, 2), response=result,
        chinese_answer=bool(re.search(r"[\u4e00-\u9fff]", answer)),
        expected_raw_value_present="337488" in answer.replace(",", ""),
        citations_present=bool(citations))
    path = Path("/app/datasets/finance_zh_v1/qa_setup_check.json")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k != "response"}, ensure_ascii=False))
    print(answer)


if __name__ == "__main__":
    main()
