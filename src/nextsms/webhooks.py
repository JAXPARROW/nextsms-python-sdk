"""
Parse and verify NextSMS callbacks (webhooks).

NextSMS POSTs JSON to the Delivery Callback URL set in the dashboard
(Customer Profile -> Customization -> Webhooks), for messages sent while a URL
is configured. There is no signature: the body carries the Verify Token you
set there, and the receiver must compare it. NextSMS waits 5 seconds and does
NOT retry, so answer HTTP 200 quickly and keep a polling fallback for
callbacks that never arrive.

Delivery callback::

    {"token": "...", "messageId": "7391827364512378881", "status": "DELIVERED", "id": "73"}

WhatsApp button reply (same URL)::

    {"token": "...", "messageId": "...", "response": "Yes", "payload": "confirm-1001", "text": "Yes"}

Example (Flask)::

    from nextsms.webhooks import parse_callback, DeliveryCallback
    from nextsms.exceptions import NextSMSWebhookError

    @app.post("/nextsms/callback")
    def nextsms_callback():
        try:
            cb = parse_callback(request.get_data(), verify_token=VERIFY_TOKEN)
        except NextSMSWebhookError:
            return {"ok": False}, 401
        if isinstance(cb, DeliveryCallback):
            mark_message(cb.message_id, cb.outcome)
        return {"ok": True}, 200
"""

import hmac
import json
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional, Union

from . import statuses
from .exceptions import NextSMSWebhookError


@dataclass(frozen=True)
class DeliveryCallback:
    """A delivery status update for one message."""

    message_id: str
    status: str  # status name, e.g. "DELIVERED", "UNDELIVERABLE"
    status_id: Optional[int]
    outcome: str  # delivered / failed / pending / unknown (see nextsms.statuses)
    raw: Dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def is_final(self) -> bool:
        return self.outcome != statuses.PENDING


@dataclass(frozen=True)
class ReplyCallback:
    """A WhatsApp quick-reply button tap."""

    message_id: str
    response: str
    payload: str
    text: str
    raw: Dict[str, Any] = field(default_factory=dict, repr=False, compare=False)


Callback = Union[DeliveryCallback, ReplyCallback]


def _load(body: Union[bytes, bytearray, str, Mapping[str, Any]]) -> Dict[str, Any]:
    if isinstance(body, Mapping):
        return dict(body)
    if isinstance(body, (bytes, bytearray)):
        try:
            body = body.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise NextSMSWebhookError("Callback body is not UTF-8") from exc
    try:
        # parse_int=str keeps 64-bit messageIds exact even if sent as numbers.
        data = json.loads(body, parse_int=str)
    except (TypeError, ValueError) as exc:
        raise NextSMSWebhookError("Callback body is not valid JSON") from exc
    if not isinstance(data, dict):
        raise NextSMSWebhookError("Callback body is not a JSON object")
    return data


def token_matches(received: Any, expected: str) -> bool:
    """Constant-time comparison of the callback's token with your Verify Token."""
    if not expected:
        raise ValueError("verify token is not configured")
    if not isinstance(received, str) or not received:
        return False
    return hmac.compare_digest(received.encode("utf-8"), expected.encode("utf-8"))


def parse_callback(body: Union[bytes, bytearray, str, Mapping[str, Any]],
                   verify_token: str) -> Callback:
    """Verify and parse one NextSMS callback.

    Args:
        body: the raw request body (bytes/str) or an already-parsed dict.
        verify_token: the Verify Token configured in the NextSMS dashboard.

    Returns:
        DeliveryCallback or ReplyCallback.

    Raises:
        NextSMSWebhookError: bad JSON, wrong/missing token, or no messageId.
        ValueError: ``verify_token`` is empty (a configuration error, never
            silently accept unauthenticated callbacks).
    """
    data = _load(body)
    if not token_matches(data.get("token"), verify_token):
        raise NextSMSWebhookError("Callback token does not match the Verify Token")

    message_id = str(data.get("messageId") or "").strip()
    if not message_id:
        raise NextSMSWebhookError("Callback has no messageId")

    if "status" in data:
        name = str(data.get("status") or "").strip().upper()
        try:
            sid: Optional[int] = int(str(data.get("id")).strip())
        except (TypeError, ValueError):
            sid = None
        return DeliveryCallback(
            message_id=message_id,
            status=name,
            status_id=sid,
            outcome=statuses.outcome(sid, name),
            raw=data,
        )

    if "response" in data or "payload" in data:
        return ReplyCallback(
            message_id=message_id,
            response=str(data.get("response") or ""),
            payload=str(data.get("payload") or ""),
            text=str(data.get("text") or ""),
            raw=data,
        )

    raise NextSMSWebhookError("Callback is neither a delivery status nor a reply")
