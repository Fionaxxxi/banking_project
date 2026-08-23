import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from agent.config.settings import settings
from agent.errors.exceptions import LLMError
from agent.llm.base import BaseLLM


class LLMClient(BaseLLM):
    def __init__(
        self,
        *,
        model: str | None = None,
        enable_thinking: bool | None = None,
    ) -> None:
        self.model = model.strip() if isinstance(model, str) and model.strip() else settings.LLM_MODEL
        self.enable_thinking = enable_thinking

    def generate(self, prompt: str) -> str:
        """Helper to generate a response for a single text prompt."""
        messages = [{"role": "user", "content": prompt}]
        msg = self.chat(messages)
        return (msg.get("content") or "").strip()

    def chat(self, messages: list[dict], tools: list[dict] = None, **kwargs) -> dict:
        """Calls the OpenAI-compatible chat/completions endpoint with messages and tools."""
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

        encoded_payload = json.dumps(payload).encode("utf-8")
        data = None
        for attempt in range(settings.LLM_MAX_RETRIES + 1):
            request = Request(endpoint, data=encoded_payload, headers=headers, method="POST")
            try:
                with urlopen(request, timeout=settings.LLM_TIMEOUT) as response:
                    data = json.loads(response.read().decode("utf-8"))
                break
            except HTTPError as exc:
                retryable = exc.code == 429 or exc.code >= 500 or exc.code in {408, 425}
                if not retryable or attempt >= settings.LLM_MAX_RETRIES:
                    raise LLMError(f"LLM request failed: HTTP {exc.code}") from exc
            except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
                if attempt >= settings.LLM_MAX_RETRIES:
                    raise LLMError(f"LLM request failed: {exc}") from exc
            time.sleep(0.5 * (2 ** attempt))

        try:
            message = data["choices"][0]["message"]
            return message
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("LLM response format is invalid.") from exc
