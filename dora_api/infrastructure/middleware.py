import logging
import os
import re
import time
from itertools import chain
from uuid import uuid4

from flask import Blueprint, current_app, g, request, session
from pydantic import ValidationError

from dora_api.infrastructure.api_response import (ErrorEntry, bad_request,
                                                  endpoint_not_found,
                                                  forbidden,
                                                  request_too_large,
                                                  unauthorized)
from dora_api.infrastructure.profile import env_flag, is_production
from dora_api.infrastructure.session_user import (SESSION_DEACTIVATED,
                                                  SESSION_USER_ID_KEY,
                                                  resolve_session_user)
from dora_api.infrastructure.audit import auto_audit_after_request
from dora_api.infrastructure.csrf import (csrf_check_passed, ensure_cookie,
                                          request_is_mutating,
                                          request_under_api)
from dora_api.infrastructure.decorators import REQUEST_BODYS_BY_ENDPOINT
from dora_api.infrastructure.error_translation import translate_pydantic_error
from dora_api.infrastructure.log_context import (reset_context, set_request_id,
                                                 set_user_id)


_LOGGER = logging.getLogger(__name__)
MIDDLEWARE = Blueprint('MIDDLEWARE', __name__)


# Endpoints that don't require an authenticated session. Anything under /api/
# that isn't listed here is gated by the require_auth hook below.
PUBLIC_ENDPOINTS = frozenset({
    "login",
    "register_user",
    # first-admin bootstrap. `bootstrap_required` is the cheap
    # GET the SPA hits on cold-start to decide login-vs-setup; the POST
    # creates the first admin and 410s once any user exists.
    "bootstrap_required",
    "bootstrap_admin",
    # first-setup demo (setup_demo.py): starts only while no user exists and
    # gates itself. Its reset is NOT public: it needs the demo user's session.
    "start_setup_demo",
    # pre-auth capability probe (login page reads it to decide whether to
    # render "Forgot password?" — gated on outbound email being real).
    "get_auth_capabilities",
    "health_check",            # health probes must not require auth (used by container orchestrators)
    "submit_client_log",       # the SPA may need to ship errors before login completes
    # ── A1 out-of-band auth flows; reached from email links + login screen ──
    "verify_email",
    "resend_verification",
    "forgot_password",
    "reset_password",
    # the ingestion endpoint authenticates via `Authorization:
    # Bearer <key>` against IngestionSource, not the dora_session
    # cookie. Skipping the session gate here lets the bearer-check inside
    # the handler own auth. The admin CRUD over keys is NOT listed —
    # that page stays session+admin-gated.
    "submit_ingestion_batch",
    # C-10.5 / FU-422: read-side link-status lookup. Same bearer auth
    # as the batch endpoint; session cookie is not involved.
    "ingest_link_status",
    # The companion's "unsave" (products program PF-4). Bearer-authed front
    # door onto the same DeleteProductHandler the SPA's session-authed
    # DELETE /api/products/<id> uses — one behaviour, two auth schemes.
    "ingest_delete_product",
    # PF-7: the saved-product list a source pulls before refreshing offers.
    # Bearer-authed like its siblings.
    "ingest_list_products",
    # Dora's stores and their logos, for a source that maps its own scrapers
    # onto them (2026-10-15). Bearer-authed like its siblings.
    "ingest_list_stores",
    "ingest_store_image",
    # Stock item names, for linking a product as it is saved (2026-11-10).
    "ingest_list_stock_items",
})


_KEY_BEFORE_BODY_ENDPOINTS = frozenset({"submit_ingestion_batch", "ingest_link_status"})


# A caller's X-Request-Id is kept only if it fits `AuditEvent.request_id`
# (String(64)) and is plain token characters. Anything else gets a fresh id:
# an over-long value fails the audit insert on Postgres, and the id is echoed
# into logs and the response header, so it must not carry arbitrary text.
_REQUEST_ID = re.compile(r"[A-Za-z0-9._:-]{1,64}")


def _request_id(incoming: str | None) -> str:
    candidate = incoming.strip() if incoming else ""
    return candidate if _REQUEST_ID.fullmatch(candidate) else uuid4().hex


# Request bodies are measured by Content-Length before a byte is read. Public
# routes take short fields and client logs. Signed in, the largest JSON body is a
# recipe carrying its photos. The app sends backups in 8 MB pieces; only a
# backup file posted whole is bigger, and that streams to disk.
_MEGABYTE = 1024 * 1024
PUBLIC_BODY_LIMIT = _MEGABYTE
SIGNED_IN_BODY_LIMIT = 64 * _MEGABYTE
BACKUP_FILE_LIMIT = 512 * _MEGABYTE

# Deeper than anything Dora sends, and far short of Python's recursion limit.
_MAX_JSON_DEPTH = 64
_END = object()


def _body_limit(endpoint_name: str) -> int:
    if endpoint_name in PUBLIC_ENDPOINTS and endpoint_name not in _KEY_BEFORE_BODY_ENDPOINTS:
        return PUBLIC_BODY_LIMIT
    if endpoint_name == "inspect_backup" and not request.is_json:
        return BACKUP_FILE_LIMIT
    return SIGNED_IN_BODY_LIMIT


def reject_oversized_body(endpoint_name: str):
    limit = _body_limit(endpoint_name)
    length = request.content_length
    if length is None:
        if "chunked" in request.headers.get("Transfer-Encoding", "").lower():
            return bad_request("Malformed request.", "The request needs a Content-Length.")
        return None
    return request_too_large(limit) if length > limit else None


def _json_body_fault(body) -> str | None:
    """Why a parsed body can't be accepted: a NUL character (`reject_nul_in_url`
    says why) or nesting past `_MAX_JSON_DEPTH`. Walks without recursing, so the
    nesting it is looking for can't break it."""
    levels = [iter((body,))]
    while levels:
        value = next(levels[-1], _END)
        if value is _END:
            levels.pop()
        elif isinstance(value, str):
            if "\x00" in value:
                return "The request contains a NUL character."
        elif isinstance(value, dict):
            levels.append(chain(value.keys(), value.values()))
        elif isinstance(value, list):
            levels.append(iter(value))
        if len(levels) > _MAX_JSON_DEPTH:
            return "The request is nested too deeply."
    return None


def reject_nul_in_url():
    """FU-888: Postgres refuses a NUL byte in a text value that SQLite stores
    happily, so the same garbage input was a 400 on one backend and a 500 on
    the other. Refused here for the path and query, and in
    `reject_bad_json_body` for a JSON body."""
    if "\x00" in request.path or any(
        "\x00" in k or "\x00" in v for k, v in request.args.items(multi=True)
    ):
        return bad_request("Malformed request.", "The request contains a NUL character.")
    return None


def reject_bad_json_body():
    if not (request_is_mutating() and request.is_json):
        return None
    try:
        fault = _json_body_fault(request.get_json(silent=True))
    except RecursionError:
        fault = "The request is nested too deeply."
    return bad_request("Malformed request.", fault) if fault else None


@MIDDLEWARE.before_app_request
def handle_incoming_request():
    # ── Logging context ──────────────────────────────────────────────
    # X-Request-Id from the caller is honoured (round-trips across our
    # axios client, which generates one per call) so client + server
    # log lines correlate. Falls back to a fresh uuid4 for ad-hoc curls.
    request_id = _request_id(request.headers.get("X-Request-Id"))
    set_request_id(request_id)
    set_user_id(session.get(SESSION_USER_ID_KEY))
    g.request_started_at = time.perf_counter()
    g.request_id = request_id

    if _LOGGER.isEnabledFor(logging.INFO):
        _LOGGER.info(
            "→ %s %s",
            request.method,
            request.path,
        )
    if _LOGGER.isEnabledFor(logging.DEBUG):
        audit_incoming_request()

    # CORS preflights are anonymous by design — flask-cors handles them and
    # adds the appropriate Access-Control-* headers on the response. Let the
    # request through without auth-gating or body parsing.
    if request.method.upper() == "OPTIONS":
        return

    if not request.endpoint:
        return endpoint_not_found()

    _EndpointName = request.endpoint.split(".")[-1]

    _NulFailure = reject_nul_in_url()
    if _NulFailure is not None:
        return _NulFailure

    # Nothing above or in the two gates below reads the body: a caller who
    # isn't signed in is refused before it costs any memory.
    _AuthFailure = require_auth_if_protected(_EndpointName)
    if _AuthFailure is not None:
        return _AuthFailure

    # CSRF double-submit check. Runs after the auth gate so we
    # only enforce on session-authenticated, mutating, non-public
    # endpoints. The cookie itself is minted in `attach_csrf_cookie` on
    # the response, so cold-load GETs seed the pair before the SPA
    # tries its first POST.
    _CsrfFailure = require_csrf_if_protected(_EndpointName)
    if _CsrfFailure is not None:
        return _CsrfFailure

    _SizeFailure = reject_oversized_body(_EndpointName)
    if _SizeFailure is not None:
        return _SizeFailure
    _JsonFailure = reject_bad_json_body()
    if _JsonFailure is not None:
        return _JsonFailure
    log_json_body()

    if request_is_mutating():
        return deserialise_web_request(_EndpointName)

    return


@MIDDLEWARE.after_app_request
def emit_audit_event(response):
    """Best-effort audit emit for mutating routes. Runs before
    `stamp_request_id` so the audit row already has `request_id` from
    contextvars. Never raises."""
    return auto_audit_after_request(response)


@MIDDLEWARE.after_app_request
def log_rejected_mutation(response):
    """FU-640 / 19-D4: a refused write (4xx on a mutating /api route) is
    logged at WARNING with the reason the user was shown, so a failure the
    UI reported leaves a trace on disk. Only the problem body's title,
    detail and field messages are logged, never the request body."""
    if not (400 <= response.status_code < 500):
        return response
    if not request_under_api() or not request_is_mutating():
        return response
    reason = ""
    try:
        body = response.get_json(silent=True) if response.is_json else None
        if isinstance(body, dict):
            parts = [str(body.get(k)) for k in ("title", "detail") if body.get(k)]
            for field, entries in (body.get("errors") or {}).items():
                msgs = [e.get("msg") if isinstance(e, dict) else str(e) for e in entries or []]
                parts.append(f"{field}: {'; '.join(m for m in msgs if m)}")
            reason = " | ".join(parts)
    except Exception:  # noqa: BLE001
        reason = ""
    _LOGGER.warning("%s %s -> %s %s", request.method, request.path,
                    response.status_code, reason)
    return response


@MIDDLEWARE.after_app_request
def attach_csrf_cookie(response):
    """FU-197 — seed the `dora_csrf` cookie on any response when the
    incoming request didn't carry one. This makes the cookie present
    after the SPA's first GET so the follow-up POST has both halves of
    the double-submit pair. Secure flag mirrors the session cookie
    (`SESSION_COOKIE_SECURE`) so dev (HTTP) and prod (HTTPS) behave
    consistently."""
    if not request_under_api():
        return response
    secure = bool(current_app.config.get("SESSION_COOKIE_SECURE", False))
    ensure_cookie(response, secure=secure)
    return response


#  Content-Security-Policy: permissive-but-honest starter policy.
#
#  - `default-src 'self'` fences everything to same-origin by default.
#  - `script-src` needs `'unsafe-inline'` and `'unsafe-eval'` for now: Quasar's
#    runtime uses eval-style paths and Vue injects small inline scripts on the
#    HTML shell. Tightening these requires either a nonce-per-response scheme
#    or a build-time change; either is a bigger job than the header itself.
#  - `style-src 'unsafe-inline'` covers Vue's scoped-style injection and
#    Quasar's dynamic theming.
#  - `img-src` allows `data:` (our base64 image blobs) and `blob:` (fresh
#    uploads) alongside `https:` for legitimate external product/store images.
#  - `connect-src` allows `https:` so a self-hosted install can point the
#    assistant at an external LLM without a header edit.
#  - `frame-ancestors 'none'` is the CSP-native companion to
#    `X-Frame-Options: DENY` — modern browsers prefer this one but the legacy
#    header is still sent for older UA coverage.
_DEFAULT_CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline' 'unsafe-eval'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob: https:",
    # No `media-src` meant `default-src 'self'` governed audio, which blocked
    # `audioUnlock.ts`'s silent `data:` WAV — the iOS Safari autoplay primer
    # speech output relies on — on every load (FU-853 / finalisation 04-R2).
    # `blob:` is Piper's synthesised clip; the timer chime is WebAudio.
    "media-src 'self' blob: data:",
    "font-src 'self' data:",
    "connect-src 'self' https:",
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
])
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer-when-downgrade",
    "Content-Security-Policy": _DEFAULT_CSP,
}


@MIDDLEWARE.after_app_request
def attach_security_headers(response):
    """FU-459 — app-wide security headers.

    Runs on every response (API + any static served through Flask) but
    yields to headers already set upstream: if a reverse proxy owns the
    CSP, we don't stomp on it. `DORA_DISABLE_SECURITY_HEADERS=1` opts
    out entirely (escape hatch when a specific proxy/CDN configuration
    conflicts — not for production use)."""
    if os.environ.get("DORA_DISABLE_SECURITY_HEADERS", "").lower() in ("1", "true", "yes"):
        return response
    for name, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


@MIDDLEWARE.after_app_request
def stamp_request_id(response):
    """Echo X-Request-Id on every response so the SPA can correlate its
    own log lines with the server's, and log the request-end summary."""
    started = getattr(g, "request_started_at", None)
    request_id = getattr(g, "request_id", None)
    if request_id:
        response.headers["X-Request-Id"] = request_id
    if started is not None and _LOGGER.isEnabledFor(logging.INFO):
        duration_ms = (time.perf_counter() - started) * 1000.0
        _LOGGER.info(
            "← %d %s %s (%.1fms)",
            response.status_code,
            request.method,
            request.path,
            duration_ms,
        )
    return response


@MIDDLEWARE.teardown_app_request
def clear_context(_exc):
    # Reset contextvars so APScheduler / cleanup logs after the request
    # don't get tagged with the previous user's id.
    reset_context()


def require_auth_if_protected(endpoint_name: str):
    """Return an unauthorized response if the endpoint requires a session and
    the caller doesn't have one. Returns None when the request may proceed.
    """
    if not request.path.startswith("/api/"):
        return None
    # Bearer-keyed ingest routes that take a body check the key first, so a
    # caller without one gets the 401 rather than per-field 400s describing the
    # payload (found by the companion audit, 2026-11-06).
    if endpoint_name in _KEY_BEFORE_BODY_ENDPOINTS:
        from dora_api.infrastructure.ingestion_auth import authenticate_ingestion_request
        _Source, _AuthError = authenticate_ingestion_request()
        return _AuthError
    if endpoint_name in PUBLIC_ENDPOINTS:
        return None
    if SESSION_USER_ID_KEY not in session:
        return unauthorized()
    # SEC-4: a cookie is only as good as the account behind it. Checked on
    # every protected route (one primary-key read), so a password change,
    # reset, deactivation or deletion signs other devices out at once rather
    # than only when they next call /auth/me.
    from dora_api.persistence.sqlalchemy_repository import SqlAlchemyRepository
    user, reason = resolve_session_user(SqlAlchemyRepository())
    if user is not None:
        return None
    if reason == SESSION_DEACTIVATED:
        return unauthorized(
            "This account has been deactivated. Ask an admin to switch it back on."
        )
    return unauthorized()


# endpoints exempt from the CSRF double-submit check. Mirrors
# Anything pre-session is exempt, since the cookie may not exist yet. The
# bearer-authenticated ingestion endpoints are *in* PUBLIC_ENDPOINTS (public
# by session, bearer-checked in-handler) — a Bearer token can't be replayed
# CSRF-style because the browser never holds it ambient — so this is the
# same set, not a superset (finalisation 15-R13).
CSRF_EXEMPT_ENDPOINTS = PUBLIC_ENDPOINTS


def require_csrf_if_protected(endpoint_name: str):
    """Return a 403 if the request is a mutating call on a protected
    endpoint and the CSRF cookie / header pair is missing or mismatched.
    Returns None when the request may proceed."""
    if not request_under_api():
        return None
    if not request_is_mutating():
        return None
    if endpoint_name in CSRF_EXEMPT_ENDPOINTS:
        return None
    # dev-only escape hatch for ad-hoc curl / shell drivers
    # that can't easily echo the cookie as a header. Refused outside
    # the development profile so it cannot weaken a production deploy.
    if env_flag("DORA_CSRF_DISABLED") and not is_production():
        return None
    if csrf_check_passed():
        return None
    return forbidden(
        "Missing or invalid CSRF token. Reload the page and try again."
    )


# Body keys whose values never reach a log line. Matched case-insensitively
# as substrings so `password`, `new_password`, `current_password`,
# `smtp_password`, `api_key`, `vapid_private_key`, `token`, `secret` and the
# raw ingestion `key` are all covered without listing every field. The DEBUG
# body dump below is the dev default (`logging_setup`: DEBUG when `debug=True`)
# and used to print `/auth/login` bodies — username *and* password — into the
# rotating log file (finalisation 15-R2).
_SENSITIVE_KEY_FRAGMENTS = ("password", "secret", "token", "key", "authorization")
REDACTED = "***"


def redact_sensitive(value):
    """A copy of `value` with every secret-looking key's value replaced by
    `***`, recursing into nested dicts and lists. Non-container values pass
    through unchanged."""
    if isinstance(value, dict):
        return {
            k: (REDACTED if isinstance(k, str) and any(f in k.lower() for f in _SENSITIVE_KEY_FRAGMENTS)
                else redact_sensitive(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_sensitive(v) for v in value]
    return value


def audit_incoming_request():
    _LOGGER.debug(
        "Incoming request | method=%s path=%s endpoint=%s ip=%s",
        request.method,
        request.path,
        request.endpoint,
        request.remote_addr,
    )


def log_json_body():
    if request.is_json and _LOGGER.isEnabledFor(logging.DEBUG):
        _LOGGER.debug("body: %s", redact_sensitive(request.get_json(silent=True)))


def deserialise_web_request(request_endpoint: str):
    # Endpoints without a registered schema accept no body (e.g. action POSTs).
    if request_endpoint not in REQUEST_BODYS_BY_ENDPOINT:
        return

    _RequestBodySchema = REQUEST_BODYS_BY_ENDPOINT[request_endpoint]
    try:
        _Parsed = _RequestBodySchema.model_validate(request.get_json(silent=True) or {})
    except ValidationError as e:
        # each Pydantic error is lifted into an ErrorEntry carrying
        # the friendly translation (msg), the structured code (Pydantic's
        # err["type"]), and the raw developer-facing string (raw). The client
        # renders msg; devs see code + raw in console.warn.
        _Errors: dict[str, list[ErrorEntry]] = {}
        for err in e.errors():
            field = ".".join(str(loc) for loc in err["loc"])
            code = err["type"]
            _Errors.setdefault(field, []).append(ErrorEntry(
                msg=translate_pydantic_error(code),
                code=code,
                raw=err["msg"],
            ))
        return bad_request("Malformed request.", errors=_Errors)

    setattr(request, "request_body", _Parsed)
