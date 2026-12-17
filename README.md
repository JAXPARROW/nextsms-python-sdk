# nextsms-python-sdk

Python SDK for the [NextSMS](https://nextsms.co.tz) API (Tanzania), API v1 and v2.

Send SMS (one text to one or many numbers, or a different text per number), find delivery status in the send logs, receive delivery callbacks (webhooks), check the balance and count SMS parts. Built with connection pooling, duplicate-safe automatic retries, and a clean exception hierarchy.

## Installation

```bash
pip install nextsms-python-sdk
```

## Signing in

| | API v2 (recommended) | API v1 |
|---|---|---|
| Client | `NextSMS(api_token="...")` | `NextSMS(username="...", password="...")` |
| Credential | API token from Customer Profile -> Customization -> API Keys; rotate it without touching your login | your dashboard login (HTTP Basic) |
| Channels | `sms`, `mobile` (your Android gateway SIM) | `sms` |
| Extras | `sms_count()` | reseller recharge/deduct |

The client picks the version from the credentials (override with `api_version=`).

## Quick start

```python
from nextsms import NextSMS, statuses

with NextSMS(api_token="YOUR_API_TOKEN") as sms:
    resp = sms.send_sms(
        sender_id="YOUR_SENDER_ID",
        recipient="255712345678",     # or local "0712345678"
        message="Hello from NextSMS SDK!",
        reference="order-1001",       # your own id, to find it again
    )
    print(resp.message_ids)           # ['391959657196823182'] (exact strings)

    # Later: find it in the send log by its reference
    entry = sms.get_message_status(resp.message_ids[0], reference="order-1001").data["results"][0]
    print(statuses.status_outcome(entry["status"]))   # delivered / failed / pending / unknown
```

## Sending

```python
# One text, one number
sms.send_sms("SENDER", "255712345678", "Your OTP is 1234",
             reference="otp-55", schedule_time="2026-12-24T09:00")   # naive = East Africa Time

# One text, many numbers (one request, up to 1000)
sms.send_bulk_sms("SENDER", ["255712345678", "0754711158"], "Hello everyone!")

# A different text per number (up to 500; Sender ID must be enabled for bulk)
sms.send_multi([{"to": "255712345678", "text": "Hi Asha"},
                {"to": "255754000111", "text": "Hi John"}], sender_id="SENDER")

# Free dry run: validated and answered, nothing sent or charged
sms.send_sms("SENDER", "255712345678", "check", test=True)   # or NextSMS(..., test_mode=True)
```

**Check every recipient's status.** NextSMS answers 200 even when it rejects a
number: look at `resp.data["messages"][i]["status"]`, or use
`statuses.status_outcome(status)`. If *no* recipient was sent because the
account has no credit, the SDK raises `NextSMSInsufficientBalanceError` (NextSMS
reports that as a per-recipient status, not as an HTTP error).

Messages may be up to 15 GSM parts (2295 characters) or 10 Unicode parts.
`nextsms.utils.encoding.count_parts(text)` counts parts offline;
`sms.sms_count(text)` asks NextSMS (v2).

## Delivery status

Use the send log: `get_logs()` returns up to 200 entries per call (newest
first, repeatable), filterable by `to`, dates, `sender`, `reference`, `channel`,
with `offset` for paging. Logs can't be filtered by messageId, so
`get_message_status(message_id, reference=... | to=..., sent_since=...)`
fetches one narrowed page and picks the entry. Sending with a unique
`reference` makes this an exact lookup.

`get_delivery_report(message_id)` calls NextSMS's per-message report lookup.
In live tests (2026-12-17) it returned no results even for delivered messages,
so don't rely on it yet. `collect_delivery_reports()` reads the report
*inbox*: each report is returned once, then never again.

Status ids mean more than their group: `nextsms.statuses.outcome(id)` maps
every documented status to `delivered`, `failed`, `pending` or `unknown`
(e.g. 112 DISCARDED is final although NextSMS files it under PENDING).

## Delivery callbacks (webhooks)

Set the Delivery Callback URL and a Verify Token in the dashboard (Customer
Profile -> Customization -> Webhooks). NextSMS POSTs JSON with the token in the
body (no signature), waits 5 seconds and does not retry, so answer quickly and
keep polling the logs as a fallback.

```python
from nextsms import parse_callback, DeliveryCallback, NextSMSWebhookError

try:
    cb = parse_callback(request_body_bytes, verify_token=VERIFY_TOKEN)
except NextSMSWebhookError:
    ...  # wrong token / bad body: answer 401, do nothing
if isinstance(cb, DeliveryCallback) and cb.is_final:
    mark(cb.message_id, cb.outcome)   # "delivered" / "failed" / "unknown"
```

See `examples/webhook_flask.py`.

## Account balance

```python
sms.get_balance().data["display"]   # "70,890 TZS"
```

## Reseller (API v1 only)

### Recharge sub-customer

```python
resp = sms.recharge_customer(email="customer@example.com", smscount=5000)
```

### Deduct sub-customer

```python
resp = sms.deduct_customer(email="customer@example.com", smscount=2000)
```

## Phone number formats

The SDK accepts both international (`255712345678`) and local Tanzanian (`0712345678`) formats. Numbers are normalised to `255XXXXXXXXX` before being sent to the API.

## Error handling

All exceptions inherit from `NextSMSError`:

```python
from nextsms import (
    NextSMS,
    NextSMSAuthenticationError,
    NextSMSInsufficientBalanceError,
    NextSMSValidationError,
    NextSMSRateLimitError,
    NextSMSServerError,
    NextSMSConnectionError,
    NextSMSAmbiguousResponseError,
)

try:
    sms.send_sms(sender_id="YOUR_SENDER_ID", recipient="255712345678", message="Hi")
except NextSMSAuthenticationError:
    print("Bad credentials")
except NextSMSInsufficientBalanceError:
    print("Top up your account")
except NextSMSValidationError as e:
    print(f"Invalid input: {e}")
except NextSMSAmbiguousResponseError:
    # Sent, but no response came back: NextSMS may have delivered it.
    # Check get_logs() / delivery reports before resending.
    print("Unknown outcome, not resending blindly")
except NextSMSServerError:
    # 5xx on a send: the message may or may not have been accepted.
    print("NextSMS server error")
```

`NextSMSAmbiguousResponseError` subclasses `NextSMSConnectionError`, so an
existing `except NextSMSConnectionError` still catches it.

## Configuration

```python
sms = NextSMS(
    api_token="YOUR_API_TOKEN",   # or username= / password= for API v1
    test_mode=False,        # True -> sends use /test/ endpoints: nothing sent or charged
    timeout=30,             # per-request timeout in seconds
    max_retries=3,          # automatic retries (0 = disable all retries)
    pool_connections=10,    # urllib3 connection pools
    pool_maxsize=100,       # max connections per pool
    backoff_factor=2.0,     # waits 2 s, 4 s, 8 s between retries (max 30 s)
)
```

### Retry policy

Sending an SMS is not idempotent: resending a request that NextSMS already
accepted delivers (and bills) a duplicate SMS. The SDK therefore only retries
automatically when it is certain the request was **not** processed:

| Outcome | GET (balance, logs, reports) | POST (send SMS, reseller) |
|---|---|---|
| Connection error before sending (DNS, refused, connect timeout) | retried | retried |
| HTTP 429 Too Many Requests | retried | retried |
| HTTP 500 / 502 / 503 / 504 | retried | **not retried** → `NextSMSServerError` |
| Read timeout / connection lost after sending | retried | **not retried** → `NextSMSAmbiguousResponseError` |

Waits honour the server's `Retry-After` header (capped at 60 s); otherwise
`backoff_factor * 2 ** (n - 1)` seconds before the n-th retry, capped at 30 s.
Pass `max_retries=0` if your application implements its own retry policy.

## Response object

Every SDK method returns a `NextSMSResponse`:

```python
resp.success      # bool
resp.status_code  # int (HTTP status)
resp.message      # str
resp.data         # dict (full API response body)
resp.message_ids  # list[str]: messageIds of accepted recipients (send responses)
bool(resp)        # True if success
```

## Requirements

- Python 3.10+
- `requests >= 2.33.0`
- `urllib3 >= 2.8.0`

## Changelog

### 0.3.0

Built against NextSMS's API documentation of December 2026 and checked live.

- **API v2 with an API token**: `NextSMS(api_token=...)` signs in with
  `Authorization: Bearer` and uses the v2 paths; `username`/`password` keep
  using v1. New `api_version` option; `mobile` channel on v2.
- **Fixed `send_bulk_sms`**: it posted `from`/`to`/`text` to `/text/multi`,
  which expects a `messages` list. It now uses the single endpoint with a list
  of numbers, as NextSMS documents.
- **New `send_multi()`**: a different text per number (up to 500).
- **Out of credit raises `NextSMSInsufficientBalanceError`**: NextSMS never
  answered 402; it answers 200 with every recipient FAILED_NOT_ENOUGH_CREDITS
  (or REJECTED_PREPAID_PACKAGE_EXPIRED). Partial sends don't raise.
- **Fixed test mode**: `test_mode=True` pointed at a nonexistent
  `messaging-service.co.tz/test` host; it now uses the `/test/` endpoints
  (nothing sent or charged). New per-call `test=` option.
- **Scheduling actually works**: `schedule_time` was sent as `sendAt`, which
  NextSMS ignores (the message went out immediately). It is now sent as
  `date` + `time` in East Africa Time.
- **`callback_url` is deprecated and ignored** (it was always ignored by
  NextSMS: there is no per-request callback URL). It now warns.
- **`validate_number()` is local-only and deprecated**: the
  `validate-number` endpoint never existed.
- **Logs**: `limit` above 200 is capped (the API never returned more);
  new `offset`, `sender`, `reference`, `channel` filters; new
  `get_logs_with_text()`; `get_message_status(..., reference=)`.
- **New**: `get_delivery_report()`, `collect_delivery_reports()`,
  `sms_count()` (v2), `NextSMSResponse.message_ids`, `nextsms.statuses`
  (status id -> outcome), `nextsms.webhooks` (`parse_callback`, constant-time
  token check), `nextsms.utils.encoding.count_parts`.
- **Message length**: the local check now follows NextSMS's limits (15 GSM or
  10 Unicode parts) instead of a flat 1600 characters.
- **Errors**: HTML error pages (nginx 429) become a one-line message
  ("HTTP 429 Too Many Requests"); HTTP 422 carries the field `errors`.

### 0.2.0

**Behaviour change: POST requests are no longer retried on 5xx or timeouts.**
Before 0.2.0 the SDK silently resent `send_sms`, `send_bulk_sms` and other
POST requests on HTTP 500/502/503/504, read timeouts and dropped connections.
When NextSMS had already accepted the message, this sent duplicate SMS to the
recipient and billed each copy. If your code relied on that silent resend, it
will now get an exception instead and must decide itself whether to resend
(ideally after checking `get_logs()` / delivery reports).

- **Safe POST retries**: POST is retried only when the request certainly was
  not processed: connection errors before sending, and HTTP 429.
  GET requests (balance, logs, status) still retry on connection errors, read
  timeouts, 429 and 500/502/503/504.
- **New exception `NextSMSAmbiguousResponseError`** (subclass of
  `NextSMSConnectionError`): raised when a POST was sent but no response came
  back (read timeout, connection reset), so the outcome is unknown.
- **Longer 429 backoff + `Retry-After`**: the `Retry-After` header is honoured
  (capped at 60 s); otherwise waits are 2 s, 4 s, 8 s (capped at 30 s), up from
  0 s, 1 s, 2 s, which just re-hit the rate limiter. The first retry now waits too.
- **New `backoff_factor` option** on `NextSMS` / `NextSMSClient` (default `2.0`).
- **`max_retries=0`** now cleanly disables every automatic retry, for
  applications that own their retry policy. Negative values raise `ValueError`.
- **Secure dependency floors**: `requests>=2.33.0` and `urllib3>=2.8.0` (the
  lowest versions with no known vulnerabilities as of release); `urllib3` is now
  an explicit dependency. These need **Python 3.10+**, so Python 3.8 / 3.9
  (both end-of-life) are no longer supported.

### 0.1.3

- Add `get_logs()` for bulk delivery-report lookups.

## License

MIT — see [LICENSE](LICENSE).
