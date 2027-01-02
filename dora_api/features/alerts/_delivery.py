"""What the delivery jobs (push, daily brief, deals email) share: the fan-out
to one user's devices and the ledger's "sent" mark."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Callable
from uuid import UUID

from dora_api.domain.entities.alert_interaction import AlertInteraction
from dora_api.domain.entities.push_subscription import PushSubscription
from dora_api.infrastructure.ports import Repository
from dora_api.infrastructure.push_sender import PushGoneError

_LOGGER = logging.getLogger(__name__)


def push_to_devices(
    repository: Repository,
    subscriptions: list[PushSubscription],
    payload: dict[str, object],
    now: datetime,
    sender: Callable,
) -> int:
    """Send one payload to each device and return how many took it. A device
    the push service says is gone (404/410) is deleted and dropped from
    `subscriptions`; any other failure leaves it for the next run.

    Rows change only after the last send, so no write lock is held while
    waiting on the network. The caller saves."""
    delivered: list[PushSubscription] = []
    gone: list[PushSubscription] = []
    for sub in subscriptions:
        try:
            sender(endpoint=sub.endpoint, p256dh=sub.p256dh, auth=sub.auth, payload=payload)
            delivered.append(sub)
        except PushGoneError:
            _LOGGER.info("push: removing gone device %s (user=%s)", sub.endpoint[:80], sub.user_id)
            gone.append(sub)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "push: send failed for user=%s endpoint=%s: %s", sub.user_id, sub.endpoint[:80], exc,
            )
    for sub in delivered:
        sub.last_seen_at = now
    for sub in gone:
        repository.remove(sub)
        subscriptions.remove(sub)
    return len(delivered)


def mark_sent(
    repository: Repository,
    user_id: UUID,
    key: str,
    existing: AlertInteraction | None,
    now: datetime,
) -> None:
    """Record that `key` reached the user, and save at once so a later failure
    in the same run can't lose the mark and send it again."""
    if existing is None:
        repository.add(AlertInteraction(
            user_id=user_id, alert_key=key, created_at=now, last_pushed_at=now,
        ))
    else:
        existing.last_pushed_at = now
    repository.save_changes()
