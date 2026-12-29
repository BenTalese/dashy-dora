"""Read the printed text off a photo, on this server (RapidOCR, CPU).

An optional engine with the same shape as Piper and Whisper (R-018 / ADR-013):
the Docker image and the desktop bundles install `requirements-ocr.txt`, a
plain `requirements.txt` install doesn't, and without it the photo import says
so instead of failing. Its models ship inside the package and read English and
Chinese alike, so nothing is downloaded and no picture leaves the install.
"""
import importlib.util
import io
import logging
import threading

from dora_api.features.ocr.ocr_layout import boxes_from_quads, text_from_boxes

_LOGGER = logging.getLogger(__name__)

# Above any phone's sensor; stops a tiny file that unpacks to gigabytes.
_MAX_PIXELS = 60_000_000

_LOCK = threading.Lock()
_ENGINE = None  # loaded on first use and kept for the life of the worker


class UnreadableImageError(ValueError):
    """The upload isn't a picture this server can open."""


def status() -> str:
    """One of: unavailable | ready."""
    installed = all(importlib.util.find_spec(m) for m in ("rapidocr", "onnxruntime"))
    return "ready" if installed else "unavailable"


def _engine():
    global _ENGINE
    if _ENGINE is None:
        from rapidocr import RapidOCR
        _ENGINE = RapidOCR(params={"Global.log_level": "error"})
    return _ENGINE


def _decode(image: bytes):
    import numpy
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(image)) as opened:
            if opened.width * opened.height > _MAX_PIXELS:
                raise UnreadableImageError("too many pixels")
            rgb = ImageOps.exif_transpose(opened).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise UnreadableImageError(str(exc)) from exc
    return numpy.asarray(rgb)[:, :, ::-1]  # the engine expects BGR


def read_text(image: bytes) -> str:
    """The picture's text in reading order; empty when it has none."""
    pixels = _decode(image)
    # One page at a time: each run already uses every core.
    with _LOCK:
        result = _engine()(pixels)
    if result.boxes is None or result.txts is None:
        return ""
    return text_from_boxes(boxes_from_quads(result.boxes, result.txts))
