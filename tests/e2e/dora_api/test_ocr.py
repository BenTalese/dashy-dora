"""`/api/ocr`: reading a recipe photo. The engine is optional, so it is stubbed
here; `tests/test_ocr_layout.py` covers what happens to its output."""
import io

import requests

from dora_api.features.ocr import ocr_engine

OCR = "http://localhost:5170/api/ocr"


def _photo(data: bytes = b"jpeg-bytes"):
    return {"image": ("page.jpg", io.BytesIO(data))}


def test__ocr_status__NoEngine__SaysUnavailable(api, monkeypatch):
    monkeypatch.setattr(ocr_engine.importlib.util, "find_spec", lambda _name: None)
    assert requests.get(OCR).json() == {"status": "unavailable"}


def test__ocr_read__NoEngine__Refuses(api, monkeypatch):
    monkeypatch.setattr(ocr_engine, "status", lambda: "unavailable")
    assert requests.post(f"{OCR}/read", files=_photo()).status_code == 503


def test__ocr_read__Ready__ReturnsTheText(api, monkeypatch):
    monkeypatch.setattr(ocr_engine, "status", lambda: "ready")
    monkeypatch.setattr(ocr_engine, "read_text", lambda image: f"read {len(image)} bytes")
    resp = requests.post(f"{OCR}/read", files=_photo())
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"text": "read 10 bytes"}


def test__ocr_read__NoImage__IsABadRequest(api, monkeypatch):
    monkeypatch.setattr(ocr_engine, "status", lambda: "ready")
    assert requests.post(f"{OCR}/read", files={}).status_code == 400


def test__ocr_read__NotAPicture__IsABadRequest(api, monkeypatch):
    def _refuse(_image):
        raise ocr_engine.UnreadableImageError("nope")
    monkeypatch.setattr(ocr_engine, "status", lambda: "ready")
    monkeypatch.setattr(ocr_engine, "read_text", _refuse)
    assert requests.post(f"{OCR}/read", files=_photo()).status_code == 400
