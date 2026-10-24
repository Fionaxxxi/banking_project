import json
import time
import hashlib
import threading
from concurrent.futures import Future, TimeoutError as FutureTimeoutError
from copy import deepcopy
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from agent.config.settings import settings
from agent.errors.exceptions import LLMError
from agent.llm.base import BaseLLM


_LLM_SEMAPHORE = threading.BoundedSemaphore(settings.LLM_MAX_CONCURRENCY)
_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT: dict[str, Future] = {}


class _CircuitBreaker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._states: dict[str, dict[str, float | int | bool]] = {}

    def before_request(self, key: str) -> None:
        if not settings.LLM_CIRCUIT_BREAKER_ENABLED:
            return
        now = time.monotonic()
        with self._lock:
            state = self._states.setdefault(key, {"failures": 0, "open_until": 0.0, "half_open": False})
            open_until = float(state["open_until"])
            if open_until > now:
                raise LLMError("LLM provider circuit is open; retry later.")
            if open_until and open_until <= now:
                if bool(state["half_open"]):
                    raise LLMError("LLM provider circuit is half-open; probe in progress.")
                state["half_open"] = True

    def record_success(self, key: str) -> None:
        with self._lock:
            self._states.pop(key, None)

    def record_failure(self, key: str) -> None:
        if not settings.LLM_CIRCUIT_BREAKER_ENABLED:
            return
        with self._lock:
            state = self._states.setdefault(key, {"failures": 0, "open_until": 0.0, "half_open": False})
            failures = int(state["failures"]) + 1
            state["failures"] = failures
            state["half_open"] = False
            if failures >= settings.LLM_CIRCUIT_FAILURE_THRESHOLD:
                state["open_until"] = time.monotonic() + settings.LLM_CIRCUIT_RECOVERY_SECONDS

    def reset(self) -> None:
        with self._lock:
            self._states.clear()


_LLM_CIRCUIT = _CircuitBreaker()


class LLMClient(BaseLLM):
    def __init__(
        self,
        *,
        model: str | None = None,
        enable_thinking: bool | None = None,
    ) -> None:
        self.model = model.strip() if isinstance(model, str) and model.strip() else settings.LLM_MODEL
        self.enable_thinking = settings.LLM_ENABLE_THINKING if enable_thinking is None else enable_thinking

    def generate(self, prompt: str) -> str:
        """Helper to generate a response for a single text prompt."""
        messages = [{"role": "user", "content": prompt}]
        msg = self.chat(messages)
        return (msg.get("content") or "").strip()

    def chat(self, messages: list[dict], tools: list[dict] = None, **kwargs) -> dict:
        """Calls the OpenAI-compatible chat/completions endpoint with messages and tools."""
        from agent.knowledge.runtime import check,current_manifest
        check()
        endpoint = f"{settings.LLM_API_BASE.rstrip('/')}/chat/completions"
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": settings.LLM_TEMPERATURE,
            "max_tokens": settings.LLM_MAX_TOKENS,
        }
        if tools:
            payload["tools"] = tools
        if "max_tokens" in kwargs:
            payload["max_tokens"] = int(kwargs["max_tokens"])
        if "temperature" in kwargs:
            payload["temperature"] = float(kwargs["temperature"])
        if self.enable_thinking is not None:
            payload["enable_thinking"] = self.enable_thinking

        headers = {
            "Content-Type": "application/json",
        }
        if settings.LLM_API_KEY:
            headers["Authorization"] = f"Bearer {settings.LLM_API_KEY}"

        encoded_payload = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        request_key = hashlib.sha256(endpoint.encode("utf-8") + b"\0" + encoded_payload).hexdigest()
        manifest=current_manifest.get()
        if manifest is not None:
            from agent.authz.context import current_access_context
            context=current_access_context.get()
            boundary=[context.tenant_id,context.user_id,[(source['document_version_id'],source['projection_hash']) for source in manifest['sources']]]
            request_key=hashlib.sha256((request_key+json.dumps(boundary,sort_keys=True)).encode()).hexdigest()
        from agent.research.resources import reserve
        # Conservative input ceiling includes serialized tools, history and
        # per-message framing. Reservations are not provider billing usage.
        reserve(input_tokens=(len(encoded_payload)+128*(len(messages)+len(tools or [])+1))*(settings.LLM_MAX_RETRIES+1),
                output_tokens=int(payload['max_tokens']) * (settings.LLM_MAX_RETRIES + 1))
        result = self._coalesced_request(endpoint, encoded_payload, headers, request_key)
        check()
        return result

    def _coalesced_request(
        self,
        endpoint: str,
        encoded_payload: bytes,
        headers: dict[str, str],
        request_key: str,
    ) -> dict:
        if not settings.LLM_SINGLEFLIGHT_ENABLED:
            return self._remote_request(endpoint, encoded_payload, headers)
        with _INFLIGHT_LOCK:
            future = _INFLIGHT.get(request_key)
            leader = future is None
            if leader:
                future = Future()
                _INFLIGHT[request_key] = future
        if not leader:
            try:
                return deepcopy(future.result(timeout=settings.LLM_QUEUE_TIMEOUT))
            except FutureTimeoutError as exc:
                raise LLMError("LLM identical-request wait timed out.") from exc
        try:
            result = self._remote_request(endpoint, encoded_payload, headers)
            future.set_result(deepcopy(result))
            return result
        except Exception as exc:
            future.set_exception(exc)
            # Mark the leader exception observed when no followers exist.
            # Followers can still retrieve and raise the same exception.
            future.exception()
            raise
        finally:
            with _INFLIGHT_LOCK:
                _INFLIGHT.pop(request_key, None)

    @staticmethod
    def _remote_request(endpoint: str, encoded_payload: bytes, headers: dict[str, str]) -> dict:
        _LLM_CIRCUIT.before_request(endpoint)
        acquired = _LLM_SEMAPHORE.acquire(timeout=settings.LLM_QUEUE_TIMEOUT)
        if not acquired:
            raise LLMError("LLM concurrency queue is full.")
        try:
            data = None
            for attempt in range(settings.LLM_MAX_RETRIES + 1):
                request = Request(endpoint, data=encoded_payload, headers=headers, method="POST")
                try:
                    with urlopen(request, timeout=settings.LLM_TIMEOUT) as response:
                        data = json.loads(response.read().decode("utf-8"))
                    break
                except HTTPError as exc:
                    retryable = exc.code == 429 or exc.code >= 500 or exc.code in {408, 425}
                    if not retryable:
                        try:
                            detail = exc.read(500).decode("utf-8", errors="replace").replace("\n", " ").strip()
                        except Exception:
                            detail = ""
                        suffix = f"; provider={detail}" if detail else ""
                        raise LLMError(f"LLM request failed: HTTP {exc.code}{suffix}") from exc
                    if attempt >= settings.LLM_MAX_RETRIES:
                        _LLM_CIRCUIT.record_failure(endpoint)
                        raise LLMError(f"LLM request failed: HTTP {exc.code}") from exc
                except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
                    if attempt >= settings.LLM_MAX_RETRIES:
                        _LLM_CIRCUIT.record_failure(endpoint)
                        raise LLMError(f"LLM request failed: {exc}") from exc
                time.sleep(0.5 * (2 ** attempt))
            from agent.llm.observability import record_provider_usage
            record_provider_usage(data.get('usage') if isinstance(data,dict) else None)
            try:
                message = data["choices"][0]["message"]
            except (KeyError, IndexError, TypeError) as exc:
                _LLM_CIRCUIT.record_failure(endpoint)
                raise LLMError("LLM response format is invalid.") from exc
            _LLM_CIRCUIT.record_success(endpoint)
            return message
        finally:
            _LLM_SEMAPHORE.release()
