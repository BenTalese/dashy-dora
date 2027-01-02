"""Google Gemini ``generateContent`` client.

FU-153 §7.4 — Gemini's schema differs further from OpenAI's:

  * The endpoint is ``/v1beta/models/<model>:generateContent`` (model in
    the URL, not the body) and auth is via ``?key=<api-key>``.
  * Messages use ``contents[]`` with ``role`` of ``'user'`` or ``'model'``
    (no system role — system prompt goes into a top-level
    ``systemInstruction`` field).
  * Tools are declared as ``tools: [{ functionDeclarations: [...] }]``.
    Each declaration uses ``parameters`` like OpenAI's JSON Schema.
  * Tool calls come back as ``candidates[0].content.parts[].functionCall
    = { name, args }`` interleaved with text parts.
  * Tool results round-trip as parts with ``functionResponse =
    { name, response: {...} }``.

The adapter flattens text + ``functionCall`` parts into the OpenAI-shape
``{role, content, tool_calls?}`` ``ask_assistant`` already consumes.
"""
import json
from urllib.parse import quote

from dora_api.infrastructure.llm.llm_client import (LlmClient, LlmUnavailable,
                                                 fetch_json, first_dict, probe)


DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com"
# Curated tool-capable Gemini models. Picker hint; users can also
# type a model id manually in Settings.
_DEFAULT_MODELS = [
    "gemini-2.0-flash",
    "gemini-2.0-pro",
    "gemini-1.5-flash",
    "gemini-1.5-pro",
]


class GeminiClient(LlmClient):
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
        # /v1beta/models is the cheapest auth-gated probe.
        return probe("Gemini", self._models_url(), self._availability_key)

    def _models_url(self) -> str:
        return f"{self._base_url}/v1beta/models?key={quote(self._api_key)}"

    def list_models(self) -> list[str]:
        try:
            models = fetch_json("Gemini", self._models_url(), timeout=self._timeout).get("models")
        except LlmUnavailable:
            # Gemini lists 30+ models including embedding-only entries;
            # if the live call fails, fall back to the curated snapshot.
            return list(_DEFAULT_MODELS)
        if not isinstance(models, list):
            return list(_DEFAULT_MODELS)
        names = sorted({
            m["name"].replace("models/", "")
            for m in models
            if isinstance(m, dict) and isinstance(m.get("name"), str)
            and "gemini" in m["name"]
            # Filter to chat-capable models (most expose generateContent).
            and "generateContent" in (m.get("supportedGenerationMethods") or [])
        })
        return names or list(_DEFAULT_MODELS)

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        if not self._enabled or not self._api_key:
            raise LlmUnavailable("Gemini is disabled or missing API key.")

        system_prompt, contents = _split_system_and_convert(messages)
        gemini_tools = _convert_tools(tools) if tools else None

        payload: dict = {
            "contents": contents,
            "generationConfig": {"temperature": 0.2},
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        if gemini_tools:
            payload["tools"] = gemini_tools

        url = (
            f"{self._base_url}/v1beta/models/"
            f"{quote(self._model)}:generateContent?key={quote(self._api_key)}"
        )
        return _to_openai_shape(fetch_json(
            "Gemini", url, timeout=self._timeout,
            availability_key=self._availability_key, payload=payload,
        ))


def _split_system_and_convert(messages: list[dict]) -> tuple[str, list[dict]]:
    """OpenAI-shape messages → Gemini-shape contents. System messages
    are pulled out as a single concatenated systemInstruction; tool
    results round-trip as functionResponse parts; assistant tool_calls
    round-trip as functionCall parts."""
    system_parts: list[str] = []
    out: list[dict] = []
    for m in messages:
        role = m.get("role")
        if role == "system":
            c = m.get("content")
            if isinstance(c, str):
                system_parts.append(c)
            continue
        if role == "tool":
            content = m.get("content")
            if isinstance(content, str):
                try:
                    parsed = json.loads(content)
                    response_obj = parsed if isinstance(parsed, dict) else {"result": parsed}
                except json.JSONDecodeError:
                    response_obj = {"result": content}
            else:
                response_obj = content if isinstance(content, dict) else {"result": content}
            out.append({
                "role": "user",
                "parts": [{
                    "functionResponse": {
                        "name": str(m.get("name") or ""),
                        "response": response_obj,
                    },
                }],
            })
            continue
        if role == "assistant" and m.get("tool_calls"):
            parts: list[dict] = []
            if isinstance(m.get("content"), str) and m["content"]:
                parts.append({"text": m["content"]})
            for call in m["tool_calls"]:
                fn = (call or {}).get("function") or {}
                raw_args = fn.get("arguments")
                if isinstance(raw_args, str):
                    try:
                        args = json.loads(raw_args) if raw_args else {}
                    except json.JSONDecodeError:
                        args = {}
                else:
                    args = raw_args if isinstance(raw_args, dict) else {}
                parts.append({
                    "functionCall": {
                        "name": fn.get("name") or "",
                        "args": args,
                    },
                })
            out.append({"role": "model", "parts": parts})
            continue
        gemini_role = "model" if role == "assistant" else "user"
        content = m.get("content")
        text = content if isinstance(content, str) else json.dumps(content)
        out.append({"role": gemini_role, "parts": [{"text": text}]})
    return "\n\n".join(system_parts), out


def _convert_tools(tools: list[dict]) -> list[dict]:
    """OpenAI-shape tool schemas → Gemini-shape. All declarations go
    into a single ``functionDeclarations`` array under one tool entry."""
    declarations: list[dict] = []
    for t in tools:
        fn = (t or {}).get("function") or {}
        declarations.append({
            "name": fn.get("name") or "",
            "description": fn.get("description") or "",
            "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
        })
    return [{"functionDeclarations": declarations}]


def _to_openai_shape(response: dict) -> dict:
    """Flatten Gemini's first candidate's parts[] into an OpenAI-style
    `{role, content, tool_calls?}` message."""
    candidate = first_dict(response.get("candidates"))
    if not candidate:
        raise LlmUnavailable("Gemini returned no candidates.")
    content = candidate.get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        parts = []
    text_parts: list[str] = []
    tool_calls: list[dict] = []
    for idx, part in enumerate(parts):
        if not isinstance(part, dict):
            continue
        if isinstance(part.get("text"), str):
            text_parts.append(part["text"])
        elif isinstance(part.get("functionCall"), dict):
            fc = part["functionCall"]
            tool_calls.append({
                # Gemini doesn't issue tool-call ids; synthesise a stable
                # one so round-tripped functionResponses (above) can be
                # matched if a caller ever needs it.
                "id": f"gemini-call-{idx}",
                "type": "function",
                "function": {
                    "name": str(fc.get("name") or ""),
                    # ask_assistant._parse_tool_call accepts a dict.
                    "arguments": fc.get("args") or {},
                },
            })
    message: dict = {
        "role": "assistant",
        "content": "\n".join(text_parts),
    }
    if tool_calls:
        message["tool_calls"] = tool_calls
    return message
