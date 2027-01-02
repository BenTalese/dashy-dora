from dora_api.infrastructure.llm.llm_client import (LlmClient, LlmUnavailable,
                                                 fetch_json, probe)


class OllamaClient(LlmClient):
    """Talks to a local Ollama server over its HTTP API.

    Uses /api/chat with streaming disabled. When `tools` are passed, Ollama
    returns `message.tool_calls` for tool-capable models (qwen2.5, llama3.1,
    etc.) — so the model itself decides whether to call a function or reply
    directly. Low temperature keeps that decision stable.
    """

    def __init__(self, base_url: str, model: str, timeout_seconds: int, enabled: bool):
        self._base_url = base_url
        self._model = model
        self._timeout = timeout_seconds
        self._enabled = enabled
        # Reachability is remembered per endpoint (`llm_client`), so a chat
        # turn doesn't probe every request and a downed server doesn't stall
        # each one with a fresh timeout.
        self._availability_key = (type(self).__name__, self._base_url, self._model)

    def is_available(self) -> bool:
        if not self._enabled:
            return False
        return probe("Ollama", f"{self._base_url}/api/tags", self._availability_key)

    def list_models(self) -> list[str]:
        # Not gated on `_enabled`: this is a connectivity/discovery probe the
        # admin Settings page uses before saving (and before enabling).
        data = self._send("/api/tags")
        models = data.get("models") or []
        if not isinstance(models, list):
            raise LlmUnavailable("Ollama returned no model list.")
        names = [m["name"] for m in models if isinstance(m, dict) and isinstance(m.get("name"), str)]
        return sorted(names)

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        if not self._enabled:
            raise LlmUnavailable("LLM is disabled in configuration.")

        payload: dict = {
            "model": self._model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": 0.2},
        }
        if tools:
            payload["tools"] = tools

        data = self._send("/api/chat", payload)
        message = data.get("message")
        if not isinstance(message, dict):
            raise LlmUnavailable("Ollama returned no message.")
        return message

    def _send(self, path: str, payload: dict | None = None) -> dict:
        return fetch_json(
            "Ollama", f"{self._base_url}{path}", timeout=self._timeout,
            availability_key=self._availability_key, payload=payload,
        )
