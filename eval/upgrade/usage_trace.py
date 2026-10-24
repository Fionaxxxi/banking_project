"""Transparent HTTP observation for isolated acceptance only; no payload mutation."""
import hashlib
import json
import threading
import time


def install(path):
    from agent.llm import llm_client
    from agent.trace.trace_id import get_trace_id
    original = llm_client.urlopen
    lock = threading.Lock()

    def save(row):
        with lock, path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    def observe(request, *args, **kwargs):
        started = time.perf_counter()
        payload = json.loads(request.data)
        row = {"requested_model": payload.get("model"),
               "trace_id": get_trace_id(),
               "payload_sha256": hashlib.sha256(request.data).hexdigest(),
               "max_output_tokens": payload.get("max_tokens"), "started_at_seconds": time.time()}
        try:
            response = original(request, *args, **kwargs)
        except Exception as exc:
            save(dict(row, status="error", error_type=type(exc).__name__, elapsed_ms=round((time.perf_counter() - started) * 1000, 2)))
            raise

        class ObservedResponse:
            def __enter__(self):
                response.__enter__()
                return self

            def __exit__(self, *exc):
                return response.__exit__(*exc)

            def __getattr__(self, name):
                return getattr(response, name)

            def read(self, *read_args, **read_kwargs):
                body = response.read(*read_args, **read_kwargs)
                try:
                    data = json.loads(body)
                    usage = data.get("usage", {})
                    save(dict(row, status="ok", actual_model=data.get("model"),
                        usage={k: usage.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens")},
                        elapsed_ms=round((time.perf_counter() - started) * 1000, 2)))
                except (ValueError, TypeError, OSError):
                    pass
                return body
        return ObservedResponse()

    llm_client.urlopen = observe
