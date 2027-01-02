import json
import logging
from abc import ABC, abstractmethod
from http.client import HTTPException
from time import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

_LOGGER = logging.getLogger(__name__)

# A client is built per request, so an availability probe cached on the
# instance never got reused and every `/ask` paid a network round trip (up to
# 3 s) before the chat (finalisation 11-R43). Shared per endpoint instead.
_AVAILABILITY_TTL_SECONDS = 60
_availability: dict[tuple, tuple[float, bool]] = {}


def remembered_availability(key: tuple) -> bool | None:
    """The last probe result for this endpoint, or None when stale or unknown."""
    entry = _availability.get(key)
    if entry is None or time() - entry[0] >= _AVAILABILITY_TTL_SECONDS:
        return None
    return entry[1]


def remember_availability(key: tuple, available: bool) -> None:
    _availability[key] = (time(), available)


def is_provider_down(exc: BaseException) -> bool:
    """Whether a failed chat call means the provider itself is unreachable.

    `HTTPError` subclasses `URLError`, so a 4xx (bad request shape, bad key,
    unknown model) used to be cached as "unavailable" and the assistant read
    offline for the whole TTL. Only transport errors and 5xx mark it down; a
    4xx is a problem with *this* request, not the endpoint."""
    if isinstance(exc, HTTPError):
        return exc.code >= 500
    return True


class LlmUnavailable(Exception):
    """Raised when the model can't be reached or returns nothing usable. Callers
    catch this to fall back to the rule-based assistant rather than erroring."""


# How long a reachability probe waits.
_PROBE_TIMEOUT_SECONDS = 3


def fetch_json(
    provider: str,
    url: str,
    *,
    timeout: int,
    availability_key: tuple | None = None,
    headers: dict[str, str] | None = None,
    payload: dict | None = None,
) -> dict:
    """One request to a model provider: POST when there's a `payload`, else GET.

    Every way it can go wrong (a bad address, a refused connection, a timeout,
    an answer that isn't a JSON object) is an `LlmUnavailable`. An outage is
    remembered under `availability_key` when one is given."""
    try:
        request = Request(
            url,
            data=json.dumps(payload).encode("utf-8") if payload is not None else None,
            headers={**(headers or {}), **({"Content-Type": "application/json"} if payload is not None else {})},
            method="POST" if payload is not None else "GET",
        )
        with urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    # http.client's own errors (a port that isn't a number, a broken reply) are
    # not OSErrors, and a port over 65535 is an OverflowError.
    except (OSError, HTTPException, ValueError, OverflowError) as exc:
        if availability_key is not None and is_provider_down(exc):
            remember_availability(availability_key, False)
        # Other errors quote the address or header they refused, which can hold
        # the API key, and this text is logged.
        reason = exc if isinstance(exc, (OSError, json.JSONDecodeError)) else type(exc).__name__
        raise LlmUnavailable(f"{provider} request failed: {reason}") from exc
    if not isinstance(data, dict):
        raise LlmUnavailable(f"{provider} sent an answer that isn't a JSON object.")
    return data


def probe(
    provider: str, url: str, availability_key: tuple, *,
    headers: dict[str, str] | None = None, payload: dict | None = None,
) -> bool:
    """Whether the endpoint answers, remembered for a minute. Never raises."""
    remembered = remembered_availability(availability_key)
    if remembered is not None:
        return remembered
    try:
        fetch_json(provider, url, timeout=_PROBE_TIMEOUT_SECONDS, headers=headers, payload=payload)
        available = True
    except LlmUnavailable as exc:
        _LOGGER.debug("%s", exc)
        available = False
    remember_availability(availability_key, available)
    return available


def first_dict(value: object) -> dict:
    """The first entry of a provider's list, or {} when it isn't there."""
    return value[0] if isinstance(value, list) and value and isinstance(value[0], dict) else {}


class LlmClient(ABC):
    """Narrow interface every model backend must satisfy: a reachability probe
    and a tool-aware chat turn. `chat` raises `LlmUnavailable` on transport
    failure so the assistant can degrade to its rule-based fallback cleanly.
    """

    @abstractmethod
    def is_available(self) -> bool:
        """Cheap reachability probe. Must not raise."""

    @abstractmethod
    def list_models(self) -> list[str]:
        """Names of models the endpoint has available. Raises `LlmUnavailable`
        if the endpoint can't be reached. Used by the admin Settings page to
        confirm a connection and offer a model picker."""

    @abstractmethod
    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        """Run one chat turn and return the assistant message dict.

        `messages` is the running conversation (role/content, plus tool results).
        When `tools` is provided the model may respond with `tool_calls` instead
        of `content` — the caller runs those tools and feeds results back. The
        returned dict mirrors the provider's message: at least `content`, and
        `tool_calls` when the model chose to call a function.
        """
        ...
