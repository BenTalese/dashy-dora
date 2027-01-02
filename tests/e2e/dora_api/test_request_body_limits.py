"""A body is refused by its size and its sender before it is read."""
import json

import pytest

from dora_api.app import app
from dora_api.infrastructure import middleware


class _UnreadableBody:
    """Fails the test if the server reads it."""
    def read(self, *_args):
        raise AssertionError("the body was read")

    readline = readinto = read


def _post(client, path: str, length: int, **headers):
    return client.post(
        path, headers=headers, content_type="application/json",
        environ_overrides={"wsgi.input": _UnreadableBody(), "CONTENT_LENGTH": str(length)},
    )


def _signed_in():
    client = app.test_client()
    client.post("/api/auth/login", json={"username": "dora", "password": "dora"})
    return client, {"X-CSRF-Token": client.get_cookie("dora_csrf").value}


def test__protected_route__AnonymousCaller__Is401WithoutReadingTheBody(api):
    assert _post(app.test_client(), "/api/stock-items", 30_000_000).status_code == 401
    assert _post(app.test_client(), "/api/ingest", 30_000_000).status_code == 401


def test__oversized_body__Is413WithoutReadingIt(api):
    public = _post(app.test_client(), "/api/auth/login", middleware.PUBLIC_BODY_LIMIT + 1)
    assert public.status_code == 413
    assert "1 MB" in public.get_json()["detail"]
    client, csrf = _signed_in()
    assert _post(
        client, "/api/stock-items", middleware.SIGNED_IN_BODY_LIMIT + 1, **csrf,
    ).status_code == 413


def test__body_without_a_length__IsRefused(api):
    response = app.test_client().post(
        "/api/auth/login", content_type="application/json",
        headers={"Transfer-Encoding": "chunked"},
        environ_overrides={"wsgi.input": _UnreadableBody(), "wsgi.input_terminated": True},
    )
    assert response.status_code == 400


@pytest.mark.parametrize("depth", [100, 200_000])
def test__deeply_nested_json__Is400(api, depth):
    client, csrf = _signed_in()
    body = json.dumps({"name": "x"})[:-1] + ', "deep": ' + "[" * depth + "]" * depth + "}"
    response = client.post("/api/stock-items", data=body, content_type="application/json", headers=csrf)
    assert response.status_code == 400
    assert response.get_json()["detail"] == "The request is nested too deeply."
