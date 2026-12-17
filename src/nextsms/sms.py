"""
SMS functionality for NextSMS: send (one text to one or many numbers, or a
different text per number), balance, delivery reports, send logs and part
counting. Works with API v1 (username/password) and API v2 (api_token); the
client picks the paths.
"""

import warnings
from datetime import date as _date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple, Union, TYPE_CHECKING

from . import statuses
from .client import NextSMSResponse
from .exceptions import NextSMSInsufficientBalanceError, NextSMSValidationError
from .utils.encoding import MAX_GSM_PARTS, MAX_UNICODE_PARTS, count_parts
from .utils.validators import PhoneNumberValidator

if TYPE_CHECKING:
    from .client import NextSMSClient

#: NextSMS times (scheduling, sentAt/doneAt in logs) are East Africa Time.
EAT = timezone(timedelta(hours=3))

MAX_RECIPIENTS = 1000  # per send_bulk_sms call (SDK guard)
MAX_MULTI_MESSAGES = 500  # API limit for /text/multi
MAX_PAGE = 200  # API limit for logs (limit) and reports (size)
MAX_TEXT_LOG_PAGE = 15  # logs include the text only up to this limit
MAX_REFERENCE = 50

Schedule = Union[str, datetime]


class SMSMixin:
    """SMS feature mixin, applied to NextSMSClient via NextSMS."""

    # ------------------------------------------------------------------
    # Send one text (to one number)
    # ------------------------------------------------------------------

    def send_sms(
        self: "NextSMSClient",
        sender_id: str,
        recipient: str,
        message: str,
        callback_url: Optional[str] = None,
        schedule_time: Optional[Schedule] = None,
        *,
        reference: Optional[str] = None,
        flash: bool = False,
        channel: str = "sms",
        test: Optional[bool] = None,
    ) -> NextSMSResponse:
        """
        Send one SMS to one number.

        Args:
            sender_id: Your approved Sender ID, exactly as registered (max 11,
                letters and digits). Ignored by NextSMS for channel "mobile".
            recipient: Phone number, 255XXXXXXXXX or 0XXXXXXXXX
            message: The text. At most 15 GSM parts or 10 Unicode parts.
            callback_url: Deprecated and ignored: NextSMS has no per-request
                callback URL. Set it in the dashboard (Customization ->
                Webhooks) and parse callbacks with ``nextsms.webhooks``.
            schedule_time: Send later: a datetime (naive = East Africa Time)
                or an ISO string like "2026-12-24T09:00" / "...Z". Sent to
                NextSMS as date + time (minute precision, EAT).
            reference: Your own label (max 50 chars, no spaces). Logs can be
                searched by it (``get_logs(reference=...)``), which makes it
                the reliable way to find one message again.
            flash: Flash SMS (shown on screen, not saved)
            channel: "sms" (default) or "mobile" (Android gateway SIM, v2)
            test: Override the client's test_mode for this call (True = the
                /test/ endpoint: nothing sent or charged)

        Returns:
            NextSMSResponse; ``.data["messages"]`` has one entry per recipient
            with its ``status`` (check it: a 200 can still be REJECTED) and
            ``messageId``; ``.message_ids`` gives the ids as strings.

        Raises:
            NextSMSValidationError: Invalid sender_id, recipient, message, ...
            NextSMSAuthenticationError: Wrong credentials / token
            NextSMSInsufficientBalanceError: The account has no usable credit
                (every recipient came back FAILED_NOT_ENOUGH_CREDITS or
                REJECTED_PREPAID_PACKAGE_EXPIRED; nothing was sent or charged)
            NextSMSRateLimitError: HTTP 429 (after retries)
            NextSMSServerError: HTTP 5xx (not retried; the SMS may have been sent)
            NextSMSAmbiguousResponseError: Sent, but no response arrived (not
                retried; check the logs, ideally by reference, before resending)
        """
        to = self._clean_phone(recipient)
        payload = self._send_payload(sender_id, to, message, callback_url, schedule_time,
                                     reference, flash, channel)
        response = self.http.request("POST", self._send_path("single", channel, test), json=payload)
        return self._check_send(self._handle_response(response))

    # ------------------------------------------------------------------
    # Send one text to many numbers
    # ------------------------------------------------------------------

    def send_bulk_sms(
        self: "NextSMSClient",
        sender_id: str,
        recipients: List[str],
        message: str,
        callback_url: Optional[str] = None,
        schedule_time: Optional[Schedule] = None,
        *,
        reference: Optional[str] = None,
        flash: bool = False,
        channel: str = "sms",
        test: Optional[bool] = None,
    ) -> NextSMSResponse:
        """
        Send the same text to many numbers in one request (the single-send
        endpoint with a list in "to"; NextSMS sends repeated numbers once).

        Args: as send_sms, with ``recipients`` a list (max 1000 per call).

        Returns:
            NextSMSResponse; ``.data["messages"]`` has one entry per recipient.
            Check each status: rejected numbers have no messageId. If credit
            runs out part way, the rest come back FAILED_NOT_ENOUGH_CREDITS
            and the earlier ones are still sent (no exception then; only when
            none were sent).

        Raises: as send_sms.
        """
        if not recipients:
            raise NextSMSValidationError("At least one recipient is required")
        if len(recipients) > MAX_RECIPIENTS:
            raise NextSMSValidationError(
                f"Too many recipients: {len(recipients)} (max {MAX_RECIPIENTS} per request)"
            )
        to = [self._clean_phone(p) for p in recipients]
        payload = self._send_payload(sender_id, to, message, callback_url, schedule_time,
                                     reference, flash, channel)
        response = self.http.request("POST", self._send_path("single", channel, test), json=payload)
        return self._check_send(self._handle_response(response))

    # ------------------------------------------------------------------
    # Send a different text per number
    # ------------------------------------------------------------------

    def send_multi(
        self: "NextSMSClient",
        messages: Iterable[Mapping[str, Any]],
        sender_id: Optional[str] = None,
        schedule_time: Optional[Schedule] = None,
        *,
        reference: Optional[str] = None,
        channel: str = "sms",
        test: Optional[bool] = None,
    ) -> NextSMSResponse:
        """
        Send a different text to each number, up to 500 in one request.

        Args:
            messages: items like ``{"to": "2557...", "text": "Hi Asha"}``;
                each may set its own ``"from"``, else ``sender_id`` is used.
                ``to`` may also be a list of numbers.
            sender_id: Default Sender ID for items without "from"
            schedule_time, reference, channel, test: as send_sms

        Note:
            The Sender ID must be enabled for bulk sending on your account.
            NextSMS refuses a request whose first message is identical to the
            first message of a request sent in the last 24 hours.

        Returns / Raises: as send_bulk_sms.
        """
        items = list(messages or [])
        if not items:
            raise NextSMSValidationError("At least one message is required")
        if len(items) > MAX_MULTI_MESSAGES:
            raise NextSMSValidationError(
                f"Too many messages: {len(items)} (max {MAX_MULTI_MESSAGES} per request)"
            )
        ch = self._channel(channel)
        if ch == "whatsapp":
            raise NextSMSValidationError("WhatsApp is not supported by the multi endpoint")

        out = []
        for i, item in enumerate(items):
            if not isinstance(item, Mapping):
                raise NextSMSValidationError(f"messages[{i}] must be a dict")
            sid = item.get("from") or sender_id
            if ch == "sms":
                self._validate_sender_id(sid)
            text = item.get("text")
            self._validate_text(text)
            raw_to = item.get("to")
            if isinstance(raw_to, (list, tuple)):
                if not raw_to:
                    raise NextSMSValidationError(f"messages[{i}] has no recipient")
                to: Union[str, List[str]] = [self._clean_phone(p) for p in raw_to]
            else:
                to = self._clean_phone(raw_to)
            entry = {"to": to, "text": text}
            if sid:
                entry = {"from": sid, **entry}
            out.append(entry)

        payload: Dict[str, Any] = {"messages": out}
        self._add_reference(payload, reference)
        self._add_schedule(payload, schedule_time)
        response = self.http.request("POST", self._send_path("multi", channel, test), json=payload)
        return self._check_send(self._handle_response(response))

    # ------------------------------------------------------------------
    # Delivery reports
    # ------------------------------------------------------------------

    def get_delivery_report(
        self: "NextSMSClient",
        message_id: str,
        channel: Optional[str] = None,
    ) -> NextSMSResponse:
        """
        Delivery report of one message (GET reports?messageId=...). Can be
        repeated; it does not consume the report.

        Only messages that already have a final result appear. NOTE: in live
        tests on 2026-12-17 this returned ``{"results": []}`` even for
        delivered messages (sent via v1 and v2) that ``get_logs`` showed as
        DELIVERED; until NextSMS fixes that, prefer
        ``get_logs(reference=...)`` or ``get_message_status``.
        """
        mid = str(message_id or "").strip()
        if not mid:
            raise NextSMSValidationError("message_id cannot be empty")
        params: Dict[str, Any] = {"messageId": mid}
        if channel:
            params["channel"] = self._channel(channel)
        response = self.http.request("GET", self._read_path("reports"), params=params)
        return self._handle_response(response)

    def collect_delivery_reports(
        self: "NextSMSClient",
        size: int = MAX_PAGE,
        sent_since: Optional[Union[str, _date]] = None,
        sent_until: Optional[Union[str, _date]] = None,
        sender: Optional[str] = None,
        reference: Optional[str] = None,
        channel: Optional[str] = None,
    ) -> NextSMSResponse:
        """
        Collect NEW delivery reports (GET reports without messageId), oldest
        first. This is an inbox: every report is returned once and then never
        again, so only one consumer per account may call it, and the caller
        must store what it receives. Call until ``results`` is empty.
        """
        params: Dict[str, Any] = {"size": self._page(size, "size")}
        self._date_params(params, sent_since, sent_until)
        if sender:
            params["sender"] = sender
        if reference:
            params["reference"] = reference
        if channel:
            params["channel"] = self._channel(channel)
        response = self.http.request("GET", self._read_path("reports"), params=params)
        return self._handle_response(response)

    # ------------------------------------------------------------------
    # Send logs
    # ------------------------------------------------------------------

    def get_logs(
        self: "NextSMSClient",
        to: Optional[str] = None,
        sent_since: Optional[Union[str, _date]] = None,
        sent_until: Optional[Union[str, _date]] = None,
        limit: int = MAX_PAGE,
        *,
        offset: int = 0,
        sender: Optional[str] = None,
        reference: Optional[str] = None,
        channel: Optional[str] = None,
    ) -> NextSMSResponse:
        """
        A page of the send log, newest first (repeatable; nothing consumed).
        Every entry has messageId (string), reference, sentAt, doneAt (EAT;
        sentAt is cut to the minute), to, from, smsCount, status, delivery.

        Args:
            to: Only this recipient (255XXXXXXXXX)
            sent_since / sent_until: Date range, "YYYY-MM-DD" or a date
            limit: Rows to return, at most 200 (larger values are capped;
                the API never returns more than 200). Text is included only
                when limit <= 15 (see get_logs_with_text).
            offset: Rows to skip (paging)
            sender: Only this Sender ID
            reference: Only messages sent with this reference
            channel: Only this channel (sms, mobile, whatsapp)
        """
        params = self._log_params(to, sent_since, sent_until, self._page(limit, "limit"),
                                  offset, sender, reference, channel)
        response = self.http.request("GET", self._read_path("logs"), params=params)
        return self._handle_response(response)

    def get_logs_with_text(
        self: "NextSMSClient",
        to: Optional[str] = None,
        sent_since: Optional[Union[str, _date]] = None,
        sent_until: Optional[Union[str, _date]] = None,
        limit: int = MAX_TEXT_LOG_PAGE,
        *,
        offset: int = 0,
        sender: Optional[str] = None,
        reference: Optional[str] = None,
        channel: Optional[str] = None,
    ) -> NextSMSResponse:
        """Like get_logs, but each entry includes the "text" sent (GET
        msglogs; 15 rows per page; above 15 the text is left out)."""
        if limit < 1 or limit > MAX_TEXT_LOG_PAGE:
            raise NextSMSValidationError(f"limit must be 1..{MAX_TEXT_LOG_PAGE} to include the text")
        params = self._log_params(to, sent_since, sent_until, limit,
                                  offset, sender, reference, channel)
        response = self.http.request("GET", self._read_path("msglogs"), params=params)
        return self._handle_response(response)

    def get_message_status(
        self: "NextSMSClient",
        message_id: str,
        to: Optional[str] = None,
        sent_since: Optional[Union[str, _date]] = None,
        sent_until: Optional[Union[str, _date]] = None,
        limit: int = MAX_PAGE,
        *,
        reference: Optional[str] = None,
    ) -> NextSMSResponse:
        """
        Find one message's status in the send log.

        Logs cannot be filtered by messageId, so this fetches one page of
        logs and keeps the matching entry. Narrow it with ``reference`` (an
        exact match if you set one per send), or ``to`` plus a date range;
        without them the message can fall outside the page and look missing.

        Returns:
            NextSMSResponse whose .data["results"] holds the one matching
            entry, or is empty.
        """
        mid = str(message_id or "").strip()
        if not mid:
            raise NextSMSValidationError("message_id cannot be empty")

        result = self.get_logs(to=to, sent_since=sent_since, sent_until=sent_until,
                               limit=limit, reference=reference)
        if result.success:
            match = next(
                (r for r in result.data.get("results", []) or []
                 if isinstance(r, dict) and str(r.get("messageId")) == mid),
                None,
            )
            result.data = {"results": [match] if match else []}
        return result

    # ------------------------------------------------------------------
    # Balance and part count
    # ------------------------------------------------------------------

    def get_balance(self: "NextSMSClient") -> NextSMSResponse:
        """
        Account balance. ``.data`` holds sms_balance, over_draft, type,
        default_balance, default and display (e.g. "70,890 TZS").
        """
        response = self.http.request("GET", self._read_path("balance"))
        return self._handle_response(response)

    def sms_count(self: "NextSMSClient", text: str, channel: str = "sms") -> NextSMSResponse:
        """
        Ask NextSMS how many parts ``text`` is billed as (API v2 only).
        ``.data``: smsCount, charUsed, charRemaining, charPerSms, encoding.
        For an offline count use ``nextsms.utils.encoding.count_parts``.
        """
        if self.api_version != "v2":
            raise NextSMSValidationError(
                "sms_count needs API v2 (api_token); use nextsms.utils.encoding.count_parts offline"
            )
        if not text:
            raise NextSMSValidationError("text cannot be empty")
        path = f"api/{self._channel(channel)}/v2/sms_count"
        response = self.http.request("POST", path, json={"text": text})
        return self._handle_response(response)

    # ------------------------------------------------------------------
    # Number validation (local)
    # ------------------------------------------------------------------

    def validate_number(
        self: "NextSMSClient",
        phone_number: str,
    ) -> NextSMSResponse:
        """
        Deprecated: NextSMS has no number-validation endpoint (the one this
        SDK used to call does not exist). Validates the format locally and
        makes no API call. To check a number against NextSMS, send to it
        with ``test=True`` and look at the recipient's status.
        """
        warnings.warn(
            "validate_number() only checks the format locally; NextSMS has no "
            "validation endpoint. Use send_sms(..., test=True) to check a number.",
            DeprecationWarning,
            stacklevel=2,
        )
        clean = self._clean_phone(phone_number)
        return NextSMSResponse(
            success=True, status_code=200, message="OK",
            data={"valid": True, "phone_number": clean, "country_code": "TZ"},
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _send_payload(self, sender_id, to, message, callback_url, schedule_time,
                      reference, flash, channel) -> Dict[str, Any]:
        ch = self._channel(channel)
        if ch == "whatsapp":
            raise NextSMSValidationError(
                "WhatsApp needs a template message, which this SDK does not send yet"
            )
        if ch == "sms":
            self._validate_sender_id(sender_id)
        self._validate_text(message)
        if callback_url:
            warnings.warn(
                "callback_url is ignored: NextSMS has no per-request callback URL. "
                "Set the Delivery Callback URL in the NextSMS dashboard "
                "(Customization -> Webhooks) and parse callbacks with nextsms.webhooks.",
                DeprecationWarning,
                stacklevel=3,
            )
        payload: Dict[str, Any] = {"to": to, "text": message}
        if sender_id:
            payload = {"from": sender_id, **payload}
        self._add_reference(payload, reference)
        if flash:
            payload["flash"] = 1
        self._add_schedule(payload, schedule_time)
        return payload

    def _check_send(self: "NextSMSClient", result: NextSMSResponse) -> NextSMSResponse:
        """Raise NextSMSInsufficientBalanceError when no recipient was sent
        because the account has no usable credit (a 200 with every status
        FAILED_NOT_ENOUGH_CREDITS / REJECTED_PREPAID_PACKAGE_EXPIRED)."""
        messages = [m for m in (result.data or {}).get("messages") or [] if isinstance(m, dict)]
        if messages and all(statuses.is_no_credit(m.get("status")) for m in messages):
            status = messages[0].get("status") or {}
            raise NextSMSInsufficientBalanceError(
                status.get("description") or status.get("name") or "Not enough credits",
                code=status.get("name") or "FAILED_NOT_ENOUGH_CREDITS",
                response_data=result.data,
            )
        return result

    @staticmethod
    def _clean_phone(phone: Any) -> str:
        try:
            return PhoneNumberValidator.clean(phone if isinstance(phone, str) else str(phone or ""))
        except ValueError as exc:
            raise NextSMSValidationError(str(exc)) from exc

    @staticmethod
    def _validate_text(message: Any) -> None:
        if not isinstance(message, str) or not message.strip():
            raise NextSMSValidationError("Message cannot be empty")
        count = count_parts(message)
        limit = MAX_GSM_PARTS if count.encoding == "GSM" else MAX_UNICODE_PARTS
        if count.parts > limit:
            raise NextSMSValidationError(
                f"Message too long: {count.parts} {count.encoding} parts (max {limit})"
            )

    @staticmethod
    def _add_reference(payload: Dict[str, Any], reference: Optional[str]) -> None:
        if reference is None or reference == "":
            return
        reference = str(reference)
        if len(reference) > MAX_REFERENCE or any(c.isspace() for c in reference):
            raise NextSMSValidationError(
                f"reference must be at most {MAX_REFERENCE} characters with no spaces"
            )
        payload["reference"] = reference

    @staticmethod
    def _add_schedule(payload: Dict[str, Any], schedule_time: Optional[Schedule]) -> None:
        if not schedule_time:
            return
        d, t = _schedule_date_time(schedule_time)
        payload["date"] = d
        payload["time"] = t

    @staticmethod
    def _page(value: int, name: str) -> int:
        try:
            value = int(value)
        except (TypeError, ValueError):
            raise NextSMSValidationError(f"{name} must be an integer")
        if value < 1:
            raise NextSMSValidationError(f"{name} must be at least 1")
        return min(value, MAX_PAGE)

    @staticmethod
    def _date_params(params: Dict[str, Any], sent_since, sent_until) -> None:
        if sent_since:
            params["sentSince"] = _fmt_date(sent_since)
        if sent_until:
            params["sentUntil"] = _fmt_date(sent_until)

    def _log_params(self, to, sent_since, sent_until, limit, offset, sender,
                    reference, channel) -> Dict[str, Any]:
        params: Dict[str, Any] = {"limit": limit}
        if to:
            params["to"] = str(to).strip()
        self._date_params(params, sent_since, sent_until)
        if offset:
            if int(offset) < 0:
                raise NextSMSValidationError("offset must be >= 0")
            params["offset"] = int(offset)
        if sender:
            params["from"] = sender
        if reference:
            params["reference"] = reference
        if channel:
            params["channel"] = self._channel(channel)
        return params

    @staticmethod
    def _validate_sender_id(sender_id: Optional[str]) -> None:
        if not sender_id or not sender_id.strip():
            raise NextSMSValidationError("sender_id cannot be empty")
        if len(sender_id) > 11:
            raise NextSMSValidationError(
                f"sender_id must be at most 11 characters, got {len(sender_id)}"
            )
        if not sender_id.isalnum():
            raise NextSMSValidationError(
                "sender_id must be alphanumeric (letters and digits only)"
            )


def _fmt_date(value: Union[str, _date]) -> str:
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, _date):
        return value.isoformat()
    return str(value)


def _schedule_date_time(value: Schedule) -> Tuple[str, str]:
    """(date "YYYY-MM-DD", time "HH:MM") in East Africa Time."""
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        s = value.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
        except ValueError as exc:
            raise NextSMSValidationError(
                f"schedule_time must be ISO 8601, e.g. 2026-12-24T09:00, got {value!r}"
            ) from exc
    else:
        raise NextSMSValidationError("schedule_time must be a datetime or an ISO 8601 string")
    if dt.tzinfo is not None:
        dt = dt.astimezone(EAT)
    return dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M")
