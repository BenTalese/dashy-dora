"""A provider address that doesn't work gives one answer, whatever is wrong
with it and whichever provider it is (FU-1032). Nothing leaves this machine:
the bad addresses fail before a connection, and the rest are patched."""
from unittest.mock import MagicMock, patch

import pytest

from dora_api.features.assistant.probe_assistant import ProbeAssistantHandler
from dora_api.infrastructure.llm import LlmUnavailable, build_assistant_client_from_provider, llm_client

PROVIDERS = ("ollama", "openai", "anthropic", "gemini")


def _answering(body: bytes) -> MagicMock:
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = body
    return MagicMock(return_value=response)


CASES = {
    "port isn't a number": ("http://127.0.0.1:notaport", None),
    "port too big": ("http://127.0.0.1:99999", None),
    "space in the address": ("http://127.0.0.1:1/a b", None),
    "refused": ("http://ai.test", MagicMock(side_effect=ConnectionRefusedError())),
    "timeout": ("http://ai.test", MagicMock(side_effect=TimeoutError())),
    "web page": ("http://ai.test", _answering(b"<html>hello</html>")),
    "JSON list": ("http://ai.test", _answering(b"[]")),
}


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("case", CASES)
def test__bad_address__same_friendly_answer(provider, case):
    base_url, urlopen = CASES[case]
    llm_client._availability.clear()
    client = build_assistant_client_from_provider(
        provider=provider, model="m", base_url=base_url, api_key="sk-secret",
    )
    with patch.object(llm_client, "urlopen", urlopen or llm_client.urlopen):
        with pytest.raises(LlmUnavailable) as raised:
            client.chat([{"role": "user", "content": "hi"}])
        llm_client._availability.clear()
        assert client.is_available() is False
        llm_client._availability.clear()
        result = ProbeAssistantHandler(MagicMock())._probe(provider, "m", base_url, "sk-secret")
    llm_client._availability.clear()

    assert "sk-secret" not in str(raised.value)
    assert (result.available, result.reason) == (False, "Couldn't reach the provider with these settings.")
