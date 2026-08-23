from __future__ import annotations

import base64
import argparse
import hashlib
import hmac
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "agent"))
from agent.config.settings import settings


def enc(value: dict) -> str:
    raw = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


args = argparse.ArgumentParser()
args.add_argument("--admin", action="store_true")
options = args.parse_args()
header = enc({"alg": "HS256", "typ": "JWT"})
payload = enc({"sub": "online-admin", "tenant_id": "default", "roles": ["admin"] if options.admin else ["analyst"], "permissions": ["*"] if options.admin else ["read", "search", "research"], "policy_version": "v1", "iss": settings.JWT_ISSUER, "aud": settings.JWT_AUDIENCE, "exp": int(time.time()) + 3600})
unsigned = f"{header}.{payload}"
signature = base64.urlsafe_b64encode(hmac.new(settings.JWT_SECRET.encode(), unsigned.encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
print(f"{unsigned}.{signature}")
