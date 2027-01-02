import math
from functools import wraps

from pydantic import BaseModel

from dora_api.infrastructure.api_response import ErrorEntry, bad_request
from dora_api.infrastructure.error_translation import translate_pydantic_error
from dora_api.infrastructure.utils import get_request_body


REQUEST_BODYS_BY_ENDPOINT: dict[str, type[BaseModel]] = {}

_NON_FINITE = ("finite_number", "Input should be a finite number")
_TOO_LARGE = ("less_than_equal", "Input is too large to store")
# Every whole-number column a request writes is a 32-bit INTEGER on Postgres.
_MAX_INTEGER = 2**31 - 1


def _unstorable_numbers(value, path: str = "") -> list[tuple[str, tuple[str, str]]]:
    """Dotted path and reason for each number in a parsed body that can't be
    stored: infinite, NaN, or too large for its column."""
    if isinstance(value, float):
        return [] if math.isfinite(value) else [(path, _NON_FINITE)]
    if isinstance(value, int):
        return [] if abs(value) <= _MAX_INTEGER else [(path, _TOO_LARGE)]
    if isinstance(value, BaseModel):
        entries = list(value)
    elif isinstance(value, dict):
        entries = list(value.items())
    elif isinstance(value, (list, tuple)):
        entries = list(enumerate(value))
    else:
        return []
    return [
        found
        for key, entry in entries
        for found in _unstorable_numbers(entry, f"{path}.{key}" if path else str(key))
    ]


def has_request_body(request_body_class: type[BaseModel]):
    """Registers an endpoint's expected request body schema with the
    deserialisation middleware. Endpoints without this decorator are treated
    as accepting no body.

    A number that can't be stored is refused here, once for every endpoint:
    JSON `1e999` parses to infinity, which passes `gt=0` and then can't be
    written back out as JSON, and a huge whole number fails in the database.
    """
    def decorator(func):
        REQUEST_BODYS_BY_ENDPOINT[func.__name__] = request_body_class

        @wraps(func)
        def with_storable_numbers(*args, **kwargs):
            unstorable = _unstorable_numbers(get_request_body())
            if unstorable:
                return bad_request("Malformed request.", errors={
                    field: [ErrorEntry(msg=translate_pydantic_error(code), code=code, raw=raw)]
                    for field, (code, raw) in unstorable
                })
            return func(*args, **kwargs)
        return with_storable_numbers
    return decorator
