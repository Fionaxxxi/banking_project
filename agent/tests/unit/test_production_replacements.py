import base64, hashlib, hmac, json, time
import pytest
from agent.authz.jwt import decode_hs256, JWTValidationError
from agent.authz import AccessContext


def _token(payload, secret="secret"):
    enc = lambda value: base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).decode().rstrip("=")
    head, body = enc({"alg":"HS256","typ":"JWT"}), enc(payload)
    sig = base64.urlsafe_b64encode(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()).decode().rstrip("=")
    return f"{head}.{body}.{sig}"


def test_hs256_token_validation_and_claims():
    token = _token({"sub":"u1", "tenant_id":"t1", "exp":int(time.time()) + 60}, "secret")
    claims = decode_hs256(token, secret="secret")
    assert claims["sub"] == "u1"
    with pytest.raises(JWTValidationError): decode_hs256(token, secret="wrong")


def test_expired_token_rejected():
    token = _token({"sub":"u1", "exp":int(time.time()) - 1})
    with pytest.raises(JWTValidationError, match="expired"):
        decode_hs256(token, secret="secret")


def test_production_adapters_fail_with_actionable_dependency_error(monkeypatch):
    import builtins
    original_import = builtins.__import__
    def unavailable(name, *args, **kwargs):
        if name in {"psycopg", "redis"} or name.startswith("redis."):
            raise ImportError(name)
        return original_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", unavailable)
    from agent.research.production import PostgresResearchStore, RedisResearchQueue
    with pytest.raises(RuntimeError, match="psycopg"):
        PostgresResearchStore("postgresql://invalid")
    with pytest.raises(RuntimeError, match="redis"):
        RedisResearchQueue("redis://invalid")
