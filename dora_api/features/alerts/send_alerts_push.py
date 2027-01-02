"""C-9.8 — Alerts web-push job.

Hourly tick. For each user with at least one active push subscription,
evaluates the canonical actionable set (`GetAlertsHandler` — R-003,
same source the in-app hub and email digest read), then pushes every
**newly-fired** alert (not present → present in the ledger, dedup'd via
`AlertInteraction.last_pushed_at`) to every browser the user has
subscribed.

Dedup: an alert is marked once at least one device took it, so a run that
reached nobody is retried on the next one. The top of each user's turn clears
`last_pushed_at` for any alert they no longer have, so a later re-fire pushes
fresh. The daily brief and the deals email keep their marks in the same column
under their own keys; this job leaves those alone.

When a push fails permanently (HTTP 404/410: browser unregistered or
permission revoked), the subscription row is deleted so we don't keep
retrying it forever.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Callable
from uuid import UUID

from dora_api.app import app, db
from dora_api.domain.entities.alert_interaction import AlertInteraction
from dora_api.domain.entities.push_subscription import PushSubscription
from dora_api.features.alerts import _ledger as ledger
from dora_api.features.alerts._delivery import mark_sent, push_to_devices
from dora_api.features.alerts.alert_key import is_digest_key
from dora_api.features.alerts.alert_kinds import TIER_ACTIONABLE
from dora_api.features.alerts.get_alerts import (AlertDto, AlertsDto,
                                                 GetAlertsHandler)
from dora_api.infrastructure.push_sender import is_configured, send_push
from dora_api.persistence.sqlalchemy_repository import SqlAlchemyRepository

_LOGGER = logging.getLogger(__name__)


def send_alerts_push(
    now: datetime | None = None,
    _send_push: Callable = send_push,
) -> int:
    """One scheduler tick. Returns the number of pushes sent (counted
    per (alert, device) — a user with 3 devices and 2 new alerts adds 6).

    `_send_push` is the test seam (defaults to the production sender).
    """
    now = now or datetime.now(timezone.utc)
    sent = 0
    try:
        with app.app_context():
            # Short-circuit when VAPID isn't configured. The dry-run path
            # in the sender would still update last_pushed_at — fine if
            # the user is testing locally; but the more honest behaviour
            # is to do nothing at all so an unconfigured install never
            # mutates ledger state from a job they didn't authorise.
            if not is_configured() and _send_push is send_push:
                return 0
            repository = SqlAlchemyRepository()
            subscriptions_by_user = ledger.subscriptions_by_user(repository)
            for user_id, subs in subscriptions_by_user.items():
                try:
                    sent += _process_user(repository, user_id, subs, now, _send_push)
                except Exception as exc:  # noqa: BLE001
                    db.session.rollback()
                    _LOGGER.warning(
                        "alerts_push: user %s failed: %s", user_id, exc,
                    )
            if sent:
                _LOGGER.info(
                    "alerts_push: delivered %d push(es) at %s",
                    sent, now.isoformat(),
                )
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("alerts_push: job failed: %s", exc)
    return sent


def _process_user(
    repository: SqlAlchemyRepository,
    user_id: UUID,
    subscriptions: list[PushSubscription],
    now: datetime,
    sender: Callable,
) -> int:
    alerts: AlertsDto = GetAlertsHandler(repository).handle(user_id=user_id)
    current_keys = {a.alert_id for a in alerts.items} | {
        a.alert_id for a in alerts.snoozed
    }

    interactions_by_key = ledger.interactions_by_key(repository, user_id)

    # An alert the user no longer has loses its mark, so it pushes again if it
    # comes back. Only this job's own marks: the digests keep theirs.
    for key, row in interactions_by_key.items():
        if row.last_pushed_at is not None and key not in current_keys and not is_digest_key(key):
            row.last_pushed_at = None
    repository.save_changes()

    # Only push **actionable** alerts (PROPOSAL_ALERTS §3.5: push is for
    # things that need a response; FYI nudges stay in the hub + digest
    # so a quiet device doesn't buzz for low-signal items). Skip the
    # ones we've already pushed this cycle.
    to_push: list[AlertDto] = [
        a for a in alerts.items
        if a.tier == TIER_ACTIONABLE
        and _not_yet_pushed(interactions_by_key.get(a.alert_id))
    ]

    sent_count = 0
    devices = list(subscriptions)
    for alert in to_push:
        delivered = push_to_devices(repository, devices, _payload_for(alert), now, sender)
        sent_count += delivered
        if delivered:
            mark_sent(
                repository, user_id, alert.alert_id,
                interactions_by_key.get(alert.alert_id), now,
            )
        if not devices:
            break

    repository.save_changes()
    return sent_count


def _not_yet_pushed(row: AlertInteraction | None) -> bool:
    return row is None or row.last_pushed_at is None


def _payload_for(alert: AlertDto) -> dict[str, object]:
    """Push payload shape consumed by `web_app/public/push-sw.js`. Kept
    small (web-push body is size-constrained ~4KB) and stable — the SW
    pattern-matches on `kind` for icon routing."""
    return {
        "alert_id": alert.alert_id,
        "kind": alert.kind,
        "severity": alert.severity,
        "title": "Dashy Dora",
        "body": alert.message,
        "detail": alert.detail,
        "stock_item_id": str(alert.stock_item_id) if alert.stock_item_id else None,
        "target_id": alert.target_id,
        # The alerts page is gone (owner 2026-10-15); the SPA opens the bell
        # panel on `?alerts=open`. Hash route: the SPA runs in hash mode.
        "url": "/#/?alerts=open",
    }
