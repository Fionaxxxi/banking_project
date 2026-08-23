from __future__ import annotations
import base64, hashlib, hmac, json, time
from agent.config.settings import settings
from .models import AccessContext


class JWTValidationError(ValueError): pass


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def decode_hs256(token: str, *, secret: str, issuer: str = "", audience: str = "") -> dict:
    try:
        header_raw, payload_raw, signature = token.split(".")
        # HS256 is deliberately implemented without a runtime dependency for local deployment images.
    except ValueError as exc: raise JWTValidationError("malformed bearer token") from exc
    header = json.loads(_b64decode(header_raw)); payload = json.loads(_b64decode(payload_raw))
    if header.get("alg") != "HS256": raise JWTValidationError("unsupported JWT algorithm")
    expected = hmac.new(secret.encode(), f"{header_raw}.{payload_raw}".encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(expected, _b64decode(signature)): raise JWTValidationError("invalid JWT signature")
    if payload.get("exp") is not None and int(payload["exp"]) <= int(time.time()): raise JWTValidationError("expired JWT")
    if issuer and payload.get("iss") != issuer: raise JWTValidationError("invalid JWT issuer")
    if audience and audience not in ([payload.get("aud")] if isinstance(payload.get("aud"), str) else payload.get("aud", [])): raise JWTValidationError("invalid JWT audience")
    return payload


def access_context_from_token(token: str) -> AccessContext:
    if not settings.JWT_SECRET: raise JWTValidationError("JWT_SECRET is not configured")
    claims = decode_hs256(token, secret=settings.JWT_SECRET, issuer=settings.JWT_ISSUER, audience=settings.JWT_AUDIENCE)
    permissions = set(claims.get("permissions", claims.get("scope", "").split()))
    roles = set(claims.get("roles", []))
    return AccessContext(user_id=str(claims.get("sub", "")), tenant_id=str(claims.get("tenant_id", claims.get("tid", "default"))), permissions=permissions, roles=roles, policy_version=str(claims.get("policy_version", "v1")))
