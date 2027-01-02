"""OpenAI chat-completions client.

FU-153 §7.4 — paid-provider sibling to OllamaClient. OpenAI's
``/v1/chat/completions`` already returns the lingua franca tool-call
shape ``message.tool_calls = [{id, type: 'function', function: {name,
arguments}}]`` that ``ask_assistant._parse_tool_call`` consumes, so the
"adapter" here is mostly transport plumbing — the response is returned
as-is.

OpenAI also tolerates a self-hosted-relay ``base_url`` (e.g. an
LiteLLM proxy or Azure-OpenAI front), so the client accepts a base URL
override; the default is ``https://api.openai.com/v1``.
"""
from dora_api.infrastructure.llm.llm_client import (LlmClient, LlmUnavailable,
                                                 fetch_json, first_dict, probe)


DEFAULT_BASE_URL = "https://api.openai.com/v1"


class OpenAiClient(LlmClient):
    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: int = 30,
        enabled: bool = True,
        base_url: str | None = None,
    ):
        self._api_key = api_key
        self._model = model
        self._timeout = timeout_seconds
        self._enabled = enabled
        self._base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        # Model is part of the key: a probe of one model must not vouch for
        # (or condemn) a different model on the same endpoint.
        self._availability_key = (type(self).__name__, self._base_url, self._api_key, self._model)

    def is_available(self) -> bool:
        if not self._enabled or not self._api_key:
            return False
        # OpenAI's /models is the cheapest auth-gated read; a 401 still
        # tells us the host is up but the key's wrong (treated as "not
        # available" so the fallback fires).
        return probe(
            "OpenAI", f"{self._base_url}/models", self._availability_key, headers=self._headers(),
        )

    def list_models(self) -> list[str]:
        data = fetch_json(
            "OpenAI", f"{self._base_url}/models", timeout=self._timeout, headers=self._headers(),
        )
        items = data.get("data") or []
        if not isinstance(items, list):
            raise LlmUnavailable("OpenAI returned no model list.")
        # Tool-capable chat models only. The exhaustive list is undocumented;
        # filtering by family prefix matches the SDK's recommended set.
        prefixes = ("gpt-4", "gpt-3.5", "o1", "o3")
        names = sorted({
            m["id"] for m in items
            if isinstance(m, dict) and isinstance(m.get("id"), str)
            and m["id"].startswith(prefixes)
        })
        return names

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        if not self._enabled or not self._api_key:
            raise LlmUnavailable("OpenAI is disabled or missing API key.")

        payload: dict = {
            "model": self._model,
            "messages": _convert_messages(messages),
            "temperature": 0.2,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools

        data = fetch_json(
            "OpenAI", f"{self._base_url}/chat/completions", timeout=self._timeout,
            availability_key=self._availability_key, headers=self._headers(), payload=payload,
        )
        message = first_dict(data.get("choices")).get("message")
        if not isinstance(message, dict):
            raise LlmUnavailable("OpenAI returned no message.")
        # The OpenAI shape is the lingua franca tools.py / ask_assistant
        # already consume — return verbatim.
        return message

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}


def _convert_messages(messages: list[dict]) -> list[dict]:
    """Shape tool-result messages for chat-completions: OpenAI requires
    `tool_call_id` (matching the assistant's `tool_calls[].id`) and does not
    take the `name` the provider-neutral message also carries for Gemini."""
    out: list[dict] = []
    for m in messages:
        if m.get("role") == "tool":
            out.append({
                "role": "tool",
                "tool_call_id": m.get("tool_call_id") or "",
                "content": str(m.get("content") or ""),
            })
        else:
            out.append(m)
    return out
