"""`/api/ocr`: read the text off a photo of a recipe, or a screenshot of one.

  GET  /api/ocr        {status}: `ready`, or `unavailable` when this server
                        has no OCR engine installed.
  POST /api/ocr/read   multipart `image` → {text}. Nothing is stored; the text
                        goes back to the import dialog for the user to check.
"""
import logging

from flask import jsonify, request

from dora_api.features.ocr import ocr_engine
from dora_api.features.routers import OCR_ROUTER
from dora_api.infrastructure.api_response import (ProblemDetails, bad_request,
                                                  internal_server_error)

_LOGGER = logging.getLogger(__name__)

_MAX_IMAGE_BYTES = 12 * 1024 * 1024


@OCR_ROUTER.route("", methods=["GET"])
def ocr_status():
    return jsonify({"status": ocr_engine.status()})


def _not_installed():
    message = "This server can't read photos."
    response = jsonify(ProblemDetails(
        detail=message, errors={}, status=503, title=message,
        type="https://datatracker.ietf.org/doc/html/rfc7231#section-6.6.4"))
    response.content_type = "application/problem+json"
    response.status_code = 503
    return response


@OCR_ROUTER.route("/read", methods=["POST"])
def ocr_read():
    upload = request.files.get("image")
    if upload is None:
        return bad_request("image is required")
    image = upload.read(_MAX_IMAGE_BYTES + 1)
    if not image:
        return bad_request("image is empty")
    if len(image) > _MAX_IMAGE_BYTES:
        return bad_request("That picture is too large.")
    if ocr_engine.status() != "ready":
        return _not_installed()
    try:
        text = ocr_engine.read_text(image)
    except ocr_engine.UnreadableImageError:
        return bad_request("That file isn't a picture Dora can open.")
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Reading a photo failed")
        return internal_server_error("Couldn't read that photo")
    return jsonify({"text": text})
