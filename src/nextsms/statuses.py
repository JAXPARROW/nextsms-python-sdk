"""
NextSMS message status codes and what they mean for the sender.

Every recipient in a send response, delivery report, send log or delivery
callback carries a status ``id`` (and a ``name``). This module maps each one
to an *outcome*, the only thing most callers need:

``delivered``  the phone (or WhatsApp) received the message
``failed``     final: it will not be delivered (or was never sent)
``pending``    accepted / on its way; a final result is still to come
``unknown``    final, but the network gave no usable result (id 78)

Source: https://nextsms.co.tz/api-docs/llms (status codes table).

Use :func:`outcome` rather than ``groupName``: some final failures are filed
under group PENDING (112 DISCARDED), WhatsApp SENT (109) is filed under the
DELIVERY group although it is not delivered yet, and in send responses the
FAILED group currently arrives as groupId 19 / REJECTED.
"""

from typing import Any, Dict, Mapping, NamedTuple, Optional

DELIVERED = "delivered"
FAILED = "failed"
PENDING = "pending"
UNKNOWN = "unknown"


class Status(NamedTuple):
    id: int
    group: str
    name: str
    outcome: str


def _table(*rows):
    return {r[0]: Status(*r) for r in rows}


#: Every documented status, by id.
STATUSES: Dict[int, Status] = _table(
    # PENDING (groupId 18)
    (50, "PENDING", "PENDING_WAITING_DELIVERY", PENDING),
    (51, "PENDING", "ENROUTE (SENT)", PENDING),
    (52, "PENDING", "ACCEPTED", PENDING),
    (88, "PENDING", "DISPATCHED", PENDING),
    (112, "PENDING", "DISCARDED", FAILED),  # operator dropped it
    # DELIVERY (groupId 20)
    (73, "DELIVERY", "DELIVERED", DELIVERED),
    (74, "DELIVERY", "EXPIRED", FAILED),
    (75, "DELIVERY", "DELETED", FAILED),
    (76, "DELIVERY", "UNDELIVERABLE", FAILED),
    (77, "DELIVERY", "ACCEPTED", PENDING),
    (78, "DELIVERY", "UNKNOWN", UNKNOWN),
    (79, "DELIVERY", "REJECTED", FAILED),
    (80, "DELIVERY", "SKIPPED", FAILED),
    (108, "DELIVERY", "READ", DELIVERED),  # WhatsApp: opened, so delivered
    (109, "DELIVERY", "SENT", PENDING),  # WhatsApp: not on the phone yet
    (114, "DELIVERY", "SPAM_RATE_LIMIT", FAILED),
    (120, "DELIVERY", "FAILED", FAILED),
    # FAILED (groupId 22; arrives as 19/REJECTED in send responses)
    (57, "FAILED", "FAILED_NOT_ENOUGH_CREDITS", FAILED),
    (58, "FAILED", "FAILED_SENDER", FAILED),
    # REJECTED (groupId 19)
    (53, "REJECTED", "REJECTED_NETWORK", FAILED),
    (54, "REJECTED", "REJECTED_PREFIX_MISSING", FAILED),
    (55, "REJECTED", "REJECTED_DND", FAILED),
    (56, "REJECTED", "REJECTED_SOURCE", FAILED),
    (59, "REJECTED", "REJECTED_DESTINATION", FAILED),
    (60, "REJECTED", "REJECTED_PREPAID_PACKAGE_EXPIRED", FAILED),
    (61, "REJECTED", "REJECTED_DESTINATION_NOT_REGISTERED", FAILED),
    (62, "REJECTED", "REJECTED_ROUTE_NOT_AVAILABLE", FAILED),
    (63, "REJECTED", "REJECTED_FLOODING_FILTER", FAILED),
    (64, "REJECTED", "REJECTED_SYSTEM_ERROR", FAILED),
    (65, "REJECTED", "REJECTED_DUPLICATE_MESSAGE_ID", FAILED),
    (66, "REJECTED", "REJECTED_INVALID_UDH", FAILED),
    (67, "REJECTED", "REJECTED_MESSAGE_TOO_LONG", FAILED),
    (68, "REJECTED", "MISSING_TO", FAILED),
    (69, "REJECTED", "REJECTED_INVALID_DESTINATION", FAILED),
    (107, "REJECTED", "REJECTED_PRICE_NOT_DEFINED", FAILED),
    (110, "REJECTED", "REJECTED_EXCEEDED_MESSAGE_LIMIT", FAILED),
    (111, "REJECTED", "REJECTED_MISSING_OUTLET", FAILED),
)

#: Statuses meaning "your NextSMS account has no usable credit": the message
#: was not sent and not charged, and can be sent again after a top-up.
NO_CREDIT_STATUS_IDS = frozenset({57, 60})

_BY_NAME = {s.name: s for s in STATUSES.values()}
_DELIVERED_NAMES = {"DELIVERED", "READ"}
_PENDING_NAMES = {"PENDING", "ACCEPTED", "SENT", "ENROUTE", "DISPATCHED"}


def _to_int(value: Any) -> Optional[int]:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def outcome(status_id: Any = None, name: Optional[str] = None,
            group_name: Optional[str] = None) -> str:
    """Outcome (``delivered``/``failed``/``pending``/``unknown``) of a status.

    Looks up the numeric ``status_id`` first; falls back to the status
    ``name`` and then the ``group_name`` for ids this table does not know.
    Anything unrecognised is ``pending`` (never guess a final result).
    """
    sid = _to_int(status_id)
    if sid is not None and sid in STATUSES:
        return STATUSES[sid].outcome
    n = (name or "").strip().upper()
    if n in _BY_NAME:
        # "ACCEPTED" exists as 52 and 77, both pending; other names are unique.
        return _BY_NAME[n].outcome
    if n in _DELIVERED_NAMES:
        return DELIVERED
    if n.startswith("REJECTED") or n.startswith("FAILED"):
        return FAILED
    g = (group_name or "").strip().upper()
    if g in ("REJECTED", "FAILED"):
        return FAILED
    if g == "DELIVERED":
        return DELIVERED
    return PENDING


def status_outcome(status: Optional[Mapping[str, Any]]) -> str:
    """Outcome of a ``status`` object as found in send responses, reports and
    logs: ``{"groupId": .., "groupName": .., "id": .., "name": ..}``.
    A missing/empty status is ``pending``."""
    if not status:
        return PENDING
    return outcome(status.get("id"), status.get("name"), status.get("groupName"))


def is_no_credit(status: Optional[Mapping[str, Any]]) -> bool:
    """True if a recipient status means the account ran out of credit."""
    return bool(status) and _to_int(status.get("id")) in NO_CREDIT_STATUS_IDS
