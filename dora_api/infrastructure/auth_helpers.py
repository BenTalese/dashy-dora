"""Shared building blocks for the A1 auth surface.

All five new auth endpoints reuse this module:
  - Password rule validation (`validate_password`: min 8 chars, no composition rule).
  - Token generation, hashing, persistence, and constant-time lookup.
  - Anti-enumeration helpers (always pretend success on
    forgot-password / resend-verification).
  - A tiny in-memory token-bucket rate limiter (per IP+route), and the
    growing wait that slows password guessing against one account.
  - `run_in_background`, so a slow mail server never holds a request.
  - Public URL resolution so verification / reset links work for whatever
    deployment surface is in use — PWA on https://, a self-hosted desktop
    Electron app on file://-loaded code, or a mobile shell pointing at
    https://. Resolved from `AppSetting.public_url` only — never from
    request headers (SEC-2; see `public_base_url`).

Tokens live in a single `AuthToken` table keyed by purpose, hashed at
rest (SHA-256). The raw token only appears in the outbound email. Token
consumption is a `consumed_at` stamp rather than a delete so audit
queries can still see what fired against the user.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import string
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Lock
from uuid import UUID, uuid4

from flask import request
from sqlalchemy import select
from werkzeug.security import generate_password_hash

from dora_api.app import app, db
from dora_api.domain.entities.auth_token import ALLOWED_PURPOSES, AuthToken


# ── Password rules ─────────────────────────────────────────────────────
#
# Policy shape follows NIST SP 800-63B (which ISO/IEC 27002:2022 §5.17 defers
# to as the standard for authentication-secret rules):
#
#   - Minimum length 8 (§5.1.1.2 "SHALL require at least 8 characters").
#   - No composition rules — no forced upper/lower/digit/symbol mix.
#     Composition rules push users toward predictable substitutions
#     (`Password1!`) that harm real entropy; NIST removed them in 2017.
#   - Reject the top ~60 known-compromised / trivially-guessed passwords
#     ("SHALL check against a list of values known to be commonly used").
#     We ship a small bundled list rather than a HIBP round-trip so
#     self-hosted installs stay offline-clean (R-005).
#   - Max 255 chars enforced upstream by the pydantic `Field(max_length=255)`
#     on every auth request body — well above the NIST-recommended 64+
#     ceiling. Werkzeug's `generate_password_hash` uses scrypt/pbkdf2
#     (not bcrypt), so there's no 72-byte silent-truncation trap.
#   - Rate-limiting per identity/IP is enforced separately by
#     `rate_limit("auth.login", max_per_minute=5)` per IP plus a growing wait
#     per account (`claim_password_guess`), both applied in
#     `features/auth/login.py` (NIST §5.2.2 throttling).
#
# **No admin override.** The rules apply install-wide; making them
# operator-toggleable defeats the compliance posture that motivated
# adopting the NIST/ISO shape in the first place.

MIN_PASSWORD_LENGTH = 8

# Top ~60 breach-list offenders (2024 NCSC/HIBP annual review). Membership
# check is case-insensitive; any hit is rejected outright with a clear
# message. Keep this list conservative — its job is to catch the "would be
# guessed in ten tries" tier, not to enforce a full deny-list.
_COMMON_PASSWORDS: frozenset[str] = frozenset({
    "123456", "12345678", "123456789", "1234567890", "12345",
    "password", "password1", "password12", "password123", "password1234",
    "qwerty", "qwerty123", "qwertyuiop", "1q2w3e4r", "1q2w3e4r5t",
    "abc123", "abcd1234", "abcdefgh", "111111", "11111111",
    "iloveyou", "letmein", "welcome", "welcome1", "welcome123",
    "monkey", "dragon", "sunshine", "princess", "football",
    "admin", "admin123", "administrator", "root", "toor",
    "master", "passw0rd", "p@ssw0rd", "p@ssword", "trustno1",
    "starwars", "computer", "internet", "changeme", "test1234",
    "baseball", "superman", "batman", "shadow", "michael",
    "jennifer", "hunter2", "letmein1", "asdfghjkl", "zxcvbnm",
    "qazwsx", "1qaz2wsx", "!qaz2wsx", "0987654321", "987654321",
    "dashydora", "dashy_dora", "dashy-dora", "dora", "dorapassword",
})

PASSWORD_RULES_DOC = (
    f"Passwords must be at least {MIN_PASSWORD_LENGTH} characters. "
    "A passphrase of a few words is fine. "
    "Avoid common passwords like ‘password123’ or ‘qwerty’."
)


# Password hashing method. Pinned explicitly so an upstream werkzeug bump
# can't silently change the KDF (werkzeug's `generate_password_hash`
# default has moved between pbkdf2 and scrypt across versions). scrypt
# is memory-hard, which is what we want against GPU-parallel attackers;
# 32768/8/1 are the parameters werkzeug uses in current releases and
# match OWASP's minimum recommendation for scrypt at time of writing.
# `check_password_hash` auto-detects the method embedded in the stored
# hash string, so pinning here doesn't force a migration of existing
# hashes — a user's next successful login can be used to lazily upgrade
# their hash if we ever want to (not doing that yet).
PASSWORD_HASH_METHOD = "scrypt:32768:8:1"


# 12-char alphanumeric — readable enough to relay over chat, strong enough as
# a one-time pad until the user changes it. One minter for admin-create and
# admin-reset (finalisation 13-R14).
_ONE_TIME_ALPHABET = string.ascii_letters + string.digits


def mint_one_time_password(length: int = 12) -> str:
    return "".join(secrets.choice(_ONE_TIME_ALPHABET) for _ in range(length))


def hash_password(value: str) -> str:
    """Single-source password hash. All auth flows (register, admin-create,
    reset) MUST call this — never `werkzeug.security.generate_password_hash`
    directly — so the KDF choice stays in one place (R-003)."""
    return generate_password_hash(value, method=PASSWORD_HASH_METHOD)


def validate_password(value: str) -> str | None:
    """Return an error message, or None if the password is acceptable.

    Policy: NIST SP 800-63B — min 8, no composition rules, reject bundled
    breach-list offenders (case-insensitive). No admin override; the rules
    apply install-wide.
    """
    if not value or len(value) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if value.lower() in _COMMON_PASSWORDS:
        return (
            "That password appears on public breach lists. Pick something "
            "less common."
        )
    return None


# ── Email format ───────────────────────────────────────────────────────

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def is_valid_email(value: str | None) -> bool:
    return bool(value) and bool(_EMAIL_RE.match(value or ""))


# ── Token plumbing ─────────────────────────────────────────────────────

# Defaults; the per-purpose TTLs match the brief.
VERIFY_EMAIL_TTL = timedelta(hours=24)
RESET_PASSWORD_TTL = timedelta(hours=1)


def _hash_token(raw: str) -> str:
    """SHA-256 hex digest. Plenty for a single-use credential."""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def issue_token(
    user_id: UUID,
    purpose: str,
    ttl: timedelta,
    payload: str | None = None,
) -> str:
    """Mint a new token for `user_id`, persist its hash, return the raw
    value. Caller is responsible for embedding the raw value in the
    outbound email.
    """
    assert purpose in ALLOWED_PURPOSES, f"unknown purpose {purpose!r}"
    raw = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    row = AuthToken(
        id=uuid4(),
        user_id=user_id,
        token_hash=_hash_token(raw),
        purpose=purpose,
        payload=payload,
        expires_at=now + ttl,
        created_at=now,
        consumed_at=None,
    )
    db.session.add(row)
    db.session.commit()
    return raw


def find_active_token(raw: str, purpose: str) -> AuthToken | None:
    """Look up a fresh, unconsumed, in-date token of the given purpose
    using a constant-time hash comparison (the SHA-256 itself is
    deterministic; we use `hmac.compare_digest` on the hex digest so
    timing attacks don't leak hash candidates).
    """
    if not raw:
        return None
    table = db.metadata.tables["AuthToken"]
    candidate_hash = _hash_token(raw)
    now = datetime.now(timezone.utc)
    # Equality on the hash in SQL is safe — the digest is deterministic and
    # a wrong guess learns nothing from a row count that is 0 or 1 — and it
    # stops the lookup loading every live token of the purpose (finalisation
    # 15-R23). The constant-time compare stays as the final check.
    rows = db.session.execute(
        select(table).where(
            table.c.purpose == purpose,
            table.c.token_hash == candidate_hash,
            table.c.consumed_at.is_(None),
            table.c.expires_at > now,
        )
    ).mappings().all()
    for row in rows:
        if hmac.compare_digest(row["token_hash"], candidate_hash):
            return AuthToken(
                id=row["id"],
                user_id=row["user_id"],
                token_hash=row["token_hash"],
                purpose=row["purpose"],
                payload=row["payload"],
                expires_at=row["expires_at"],
                created_at=row["created_at"],
                consumed_at=row["consumed_at"],
            )
    return None


def consume_token(token_id: UUID) -> None:
    table = db.metadata.tables["AuthToken"]
    db.session.execute(
        table.update().where(table.c.id == token_id).values(
            consumed_at=datetime.now(timezone.utc),
        )
    )
    db.session.commit()


# ── Public URL resolution ──────────────────────────────────────────────

_DEV_PUBLIC_URL = "http://localhost:5174"


def configured_public_url() -> str:
    """`AppSetting.public_url` (Settings → Email), or "" when unset."""
    try:
        from dora_api.features.app_settings.operational_config import             resolved_operational_config
        explicit = resolved_operational_config().public_url
    except Exception:
        explicit = ""
    return (explicit or "").strip().rstrip("/")


def public_base_url() -> str:
    """Where the SPA lives. Used to build the URL embedded in verify-email /
    reset-password emails and every other e-mailed link.

    The configured public URL, else Quasar's dev address. Never a request
    header (SEC-2): the old `Origin` fallback let anyone who could reach the
    API ask for a reset link to someone else's account and have the real
    token mailed inside a link to their own host. `Host` is no better — both
    are whatever the caller sends. A production install without a public URL
    therefore can't mail links at all (`can_mail_links`).
    """
    return configured_public_url() or _DEV_PUBLIC_URL


def can_mail_links() -> bool:
    """Whether a mail built now carries links that go somewhere real: a
    configured public URL, or a development / test run where the localhost
    default is the right answer."""
    from dora_api.infrastructure.profile import is_production
    return bool(configured_public_url()) or not is_production()


def spa_deep_link(route_path: str) -> str:
    """Build a link to a specific in-app SPA route for emails.

    The SPA runs in **hash-history** mode (`web_app/quasar.config` →
    build.vueRouterMode: 'hash'), so a deep link MUST carry the in-app route in
    the URL *fragment*: ``https://host/#/reset-password?token=…``. A path-based
    link (``https://host/reset-password?token=…``) is served the SPA's
    index.html, but the hash router never sees that path — it resolves to ``/``
    and the auth guard bounces the (logged-out) visitor to ``#/login``, which is
    exactly the "reset link dumps me on the login screen" bug. Keeping every
    e-mailed deep link on this one helper means the hash coupling lives in a
    single, documented place; if the router mode ever changes, this is the only
    edit. ``route_path`` is the in-app path incl. any query, leading slash
    required, e.g. ``"/reset-password?token=abc"``.
    """
    return f"{public_base_url()}/#{route_path}"


def build_verify_url(token: str) -> str:
    return spa_deep_link(f"/verify-email?token={token}")


def build_reset_url(token: str) -> str:
    return spa_deep_link(f"/reset-password?token={token}")


# ── Rate limiter ───────────────────────────────────────────────────────

# Per-route token bucket, keyed by IP by default OR by a caller-supplied
# identity string (typically an authenticated user_id). In-memory and
# process-local — fine for a self-contained desktop install, a single
# PWA backend, or one mobile API host. For horizontally-scaled
# deployments swap for Redis later.
_buckets: dict[tuple[str, str], deque[float]] = {}
_buckets_lock = Lock()
# Per-key window length (seconds); keys absent here use the 60s default.
_bucket_windows: dict[tuple[str, str], float] = {}
_SWEEP_INTERVAL_SECONDS = 5.0
_last_sweep = 0.0


def _bucket_key(scope: str, subject: str | None = None) -> tuple[str, str]:
    """Bucket key = (scope, subject). When the caller provides `subject`
    (e.g. `str(user_id)` for post-auth routes) it's used verbatim so the
    limit is per-identity across a household on a shared IP. Otherwise
    we fall back to the request's remote address for pre-auth surfaces
    (login, register, verify)."""
    return (scope, subject or _client_address())


def _client_address() -> str:
    try:
        return request.remote_addr or "anon"
    except RuntimeError:
        return "anon"


def rate_limit(
    scope: str, max_per_minute: int, subject: str | None = None,
    window_seconds: float = 60.0,
) -> bool:
    """Returns True if the call is within the limit, False otherwise.

    `scope` is the endpoint identifier ("auth.login", "assistant.ask",
    …) so different routes don't share buckets.

    `subject` optionally overrides the per-IP default with a per-identity
    key. For post-auth routes (assistant surface, anything that already
    has a session.user_id) pass `str(user_id)` here so a shared
    household IP doesn't count multiple users against the same bucket
    (FU-458). For pre-auth routes leave it None to keep the IP fallback.

    `window_seconds` widens the sliding window (default one minute, so
    `max_per_minute` keeps its literal meaning for every existing caller).
    A wider window lets a caller express "10 per 15 minutes".
    """
    key = _bucket_key(scope, subject)
    now = time.monotonic()
    with _buckets_lock:
        _bucket_windows[key] = window_seconds
        # Evict keys whose whole window has passed — scopes embed emails and
        # IPs, so the dict otherwise grows by one entry per subject ever seen
        # (same sweep as `client_logs._allow`). Each key is judged against
        # its own window so a 15-minute bucket isn't swept after 60s. Swept
        # at most every few seconds: the scan is O(buckets) under the lock,
        # and a client spraying usernames would otherwise make every login
        # pay for the whole dict.
        global _last_sweep
        if not (0.0 <= now - _last_sweep < _SWEEP_INTERVAL_SECONDS):
            _last_sweep = now
            for stale_key in [
                k for k, b in _buckets.items()
                if not b or b[-1] < now - _bucket_windows.get(k, 60.0)
            ]:
                if stale_key != key:
                    del _buckets[stale_key]
                    _bucket_windows.pop(stale_key, None)
        cutoff = now - window_seconds
        bucket = _buckets.setdefault(key, deque())
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= max_per_minute:
            return False
        bucket.append(now)
        return True


def rate_limit_remaining_seconds(
    scope: str, max_per_minute: int, subject: str | None = None,
    window_seconds: float = 60.0,
) -> int:
    """Seconds until the oldest event in the bucket falls outside the
    sliding window. Used for the Retry-After response header. `subject`
    and `window_seconds` must match what was passed to `rate_limit` —
    same key both sides."""
    key = _bucket_key(scope, subject)
    now = time.monotonic()
    with _buckets_lock:
        bucket = _buckets.get(key)
        if not bucket or len(bucket) < max_per_minute:
            return 0
        return max(0, int(window_seconds - (now - bucket[0])) + 1)


# ── Password guessing against one account ──────────────────────────────

_GUESS_WINDOW_SECONDS = 15 * 60.0
_FREE_GUESSES = 10
_LONGEST_GUESS_WAIT_SECONDS = 30.0
_guesses: dict[str, deque[float]] = {}
# (account, address) pairs that have signed in since this process started.
_known_addresses: set[tuple[str, str]] = set()


def claim_password_guess(account: str) -> int:
    """Seconds this caller must wait before a password is checked for
    `account`, or 0, which also counts the check as a guess.

    The per-address limit does nothing against someone guessing from many
    addresses, so failures are counted per account too: after `_FREE_GUESSES`
    in the window, one password is checked at a time with a wait that doubles
    up to `_LONGEST_GUESS_WAIT_SECONDS`. A refused call says nothing about the
    password it carried.

    Nobody is locked out for good, and an address that has already signed in to
    the account skips the wait (the per-address limit still applies). The one
    case left: while somebody keeps guessing, its owner may have to retry a few
    times from an address Dora hasn't seen since it last started."""
    now = time.monotonic()
    with _buckets_lock:
        if (account, _client_address()) in _known_addresses:
            return 0
        cutoff = now - _GUESS_WINDOW_SECONDS
        for stale in [a for a, times in _guesses.items() if times[-1] < cutoff]:
            del _guesses[stale]
        times = _guesses.setdefault(account, deque())
        while times and times[0] < cutoff:
            times.popleft()
        over = len(times) - _FREE_GUESSES
        if over >= 0:
            wait = min(2.0 ** min(over, 10), _LONGEST_GUESS_WAIT_SECONDS)
            remaining = times[-1] + wait - now
            if remaining > 0:
                return int(remaining) + 1
        times.append(now)
        return 0


def note_login_success(account: str) -> None:
    """Forget the account's guesses and remember the address."""
    with _buckets_lock:
        _guesses.pop(account, None)
        _known_addresses.add((account, _client_address()))


# ── Helpers used across endpoints ──────────────────────────────────────

def normalise_email(value: str | None) -> str | None:
    return value.strip().lower() if value else None


_LOGGER = logging.getLogger(__name__)

# Two threads: one mail stuck on a dead server doesn't hold up the next.
_background = ThreadPoolExecutor(max_workers=2, thread_name_prefix="auth-mail")


def run_in_background(task, *args, **kwargs) -> None:
    """Run `task` after the response, in its own app context and session. For
    mail, and for the public routes whose timing would otherwise say whether an
    address has an account."""
    def _run() -> None:
        with app.app_context():
            try:
                task(*args, **kwargs)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("background auth task failed")

    _background.submit(_run)


def try_send(send_fn, *args, **kwargs) -> None:
    """Wrap an outbound email send so a misconfigured SMTP doesn't fail
    the originating request. We deliberately swallow + log — telling
    the user "couldn't send mail" would also reveal whether their email
    address is known to the system."""
    try:
        send_fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("auth email send failed: %s", exc)


def try_send_link_mail(send_fn, *args, **kwargs) -> None:
    """`try_send` for a mail whose point is a link (verify, reset). On a
    production install with no public URL the link could only point at
    localhost, so the mail is skipped with a warning naming the setting;
    the caller's response is unchanged, so this reveals nothing either."""
    if not can_mail_links():
        _LOGGER.warning(
            "auth email not sent: set the public URL (Settings → Email) so "
            "Dora can put a working link in it"
        )
        return
    try_send(send_fn, *args, **kwargs)


# Re-export so callers don't have to know the underlying entity layout.
__all__ = [
    "MIN_PASSWORD_LENGTH", "PASSWORD_RULES_DOC", "validate_password",
    "PASSWORD_HASH_METHOD", "hash_password",
    "is_valid_email", "normalise_email",
    "VERIFY_EMAIL_TTL", "RESET_PASSWORD_TTL",
    "issue_token", "find_active_token", "consume_token",
    "public_base_url", "configured_public_url", "can_mail_links", "spa_deep_link", "build_verify_url", "build_reset_url",
    "rate_limit", "rate_limit_remaining_seconds",
    "claim_password_guess", "note_login_success",
    "run_in_background", "try_send", "try_send_link_mail",
]
