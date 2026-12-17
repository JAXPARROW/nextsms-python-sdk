"""
Main NextSMS client: authentication, API version, endpoint paths, response
handling and health check.
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .utils.http_client import (
    BASE_URL,
    DEFAULT_BACKOFF_FACTOR,
    PooledHTTPClient,
)
from .exceptions import (
    NextSMSAPIError,
    NextSMSAuthenticationError,
    NextSMSInsufficientBalanceError,
    NextSMSInvalidSenderError,
    NextSMSRateLimitError,
    NextSMSServerError,
    NextSMSValidationError,
)

#: Send channels. v1 only has ``sms``.
CHANNELS = ("sms", "mobile", "whatsapp")


@dataclass
class NextSMSResponse:
    """Unified response object returned by every SDK method."""

    success: bool
    status_code: int
    message: str
    data: Dict[str, Any] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return self.success

    @property
    def message_ids(self) -> List[str]:
        """messageIds of the accepted recipients in a send response, as exact
        strings (NextSMS ids are 64-bit; never handle them as floats)."""
        return [str(m["messageId"]) for m in self.data.get("messages") or []
                if isinstance(m, dict) and m.get("messageId") is not None]


_API_CODE_EXCEPTIONS = {
    "INVALID_SENDER_ID": NextSMSInvalidSenderError,
    "INVALID_RECIPIENT": NextSMSAPIError,
    "EMPTY_MESSAGE": NextSMSAPIError,
    "MESSAGE_TOO_LONG": NextSMSAPIError,
    "INSUFFICIENT_BALANCE": NextSMSInsufficientBalanceError,
}


class NextSMSClient:
    """
    Main client for the NextSMS API.

    Two ways to sign in:

    * ``api_token=...``: API v2 (``Authorization: Bearer``). The token comes
      from the dashboard: Customer Profile -> Customization -> API Keys, and
      can be rotated without changing your login password. Recommended.
    * ``username=..., password=...``: API v1 (HTTP Basic, your dashboard
      login).

    Example::

        client = NextSMSClient(api_token="YOUR_API_TOKEN")
        response = client.send_sms(
            sender_id="YOUR_SENDER_ID",
            recipient="255712345678",
            message="Hello!",
        )
        print(response.message_ids)

    ``test_mode=True`` sends every message to NextSMS's ``/test/`` endpoints:
    validated and answered as normal, but nothing is sent, stored or charged
    (and the messageIds returned are not real). Reads are unaffected.
    """

    def __init__(
        self,
        username: Optional[str] = None,
        password: Optional[str] = None,
        test_mode: bool = False,
        timeout: int = 30,
        max_retries: int = 3,
        pool_connections: int = 10,
        pool_maxsize: int = 100,
        logger: Optional[logging.Logger] = None,
        backoff_factor: float = DEFAULT_BACKOFF_FACTOR,
        api_token: Optional[str] = None,
        api_version: Optional[str] = None,
    ):
        """
        Args:
            username: NextSMS dashboard username (API v1)
            password: NextSMS dashboard password (API v1)
            test_mode: When True, sends go to the /test/ endpoints (nothing
                sent or charged)
            timeout: Per-request timeout in seconds
            max_retries: Maximum automatic retries for transient failures;
                0 disables automatic retries entirely. POST requests (sending
                SMS) are only retried when NextSMS certainly did not process
                them (connection never established, or HTTP 429).
            pool_connections: Number of urllib3 connection pools to cache
            pool_maxsize: Maximum connections per pool
            logger: Optional custom logger
            backoff_factor: Wait ``backoff_factor * 2 ** (n - 1)`` seconds
                before the n-th retry (default 2.0 -> 2 s, 4 s, 8 s; capped at
                30 s). A ``Retry-After`` header from the server takes precedence.
            api_token: API token (API v2).
            api_version: "v1" or "v2". Defaults to v2 with an api_token and
                v1 with username/password (v1 only accepts Basic auth, v2
                only the token).
        """
        api_token = (api_token or "").strip() or None
        if not api_token and not (username and password):
            raise NextSMSValidationError(
                "Give an api_token (API v2), or both username and password (API v1)"
            )
        if api_version is None:
            api_version = "v2" if api_token else "v1"
        if api_version not in ("v1", "v2"):
            raise NextSMSValidationError(f"api_version must be 'v1' or 'v2', got {api_version!r}")
        if api_version == "v2" and not api_token:
            raise NextSMSValidationError("API v2 needs an api_token")
        if api_version == "v1" and api_token:
            raise NextSMSValidationError("API v1 needs username and password, not an api_token")

        self.username = username
        self.api_version = api_version
        self.test_mode = test_mode
        self.logger = logger or logging.getLogger(__name__)

        self.http = PooledHTTPClient(
            username=username,
            password=password,
            api_token=api_token,
            base_url=BASE_URL,
            timeout=timeout,
            max_retries=max_retries,
            pool_connections=pool_connections,
            pool_maxsize=pool_maxsize,
            backoff_factor=backoff_factor,
            logger=self.logger,
        )

    # ------------------------------------------------------------------
    # Endpoint paths
    # ------------------------------------------------------------------

    def _channel(self, channel: str) -> str:
        channel = (channel or "sms").strip().lower()
        if channel not in CHANNELS:
            raise NextSMSValidationError(f"channel must be one of {CHANNELS}, got {channel!r}")
        if self.api_version == "v1" and channel != "sms":
            raise NextSMSValidationError(f"channel {channel!r} needs API v2 (api_token)")
        return channel

    def _send_path(self, kind: str, channel: str = "sms", test: Optional[bool] = None) -> str:
        """kind: 'single' or 'multi'."""
        ch = self._channel(channel)
        test_part = "test/" if (self.test_mode if test is None else test) else ""
        return f"api/{ch}/{self.api_version}/{test_part}text/{kind}"

    def _read_path(self, kind: str) -> str:
        """kind: 'balance', 'logs', 'msglogs' or 'reports'."""
        if self.api_version == "v1":
            return f"api/sms/v1/{kind}"
        return f"api/v2/{kind}"

    # ------------------------------------------------------------------
    # Health check
    # ------------------------------------------------------------------

    def is_healthy(self) -> bool:
        """
        Check if the NextSMS API is reachable and credentials are valid.

        Never raises; always returns True or False. Use for monitoring.
        """
        try:
            response = self.http.request("GET", self._read_path("balance"), timeout=5.0)
            return response.status_code == 200
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Internal response handler
    # ------------------------------------------------------------------

    def _handle_response(self, response) -> NextSMSResponse:
        """Convert a raw requests.Response into a NextSMSResponse."""
        status_code = response.status_code

        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            body = {"results": body} if isinstance(body, list) else {}

        if status_code == 200:
            message = body.get("message")
            return NextSMSResponse(
                success=True,
                status_code=status_code,
                message=message if isinstance(message, str) else "OK",
                data=body,
            )

        api_code = body.get("code", "") or ""
        api_message = body.get("message")
        if not isinstance(api_message, str) or not api_message:
            # Non-JSON error pages (e.g. nginx's HTML 429) -> one short line.
            reason = getattr(response, "reason", "") or ""
            api_message = f"HTTP {status_code} {reason}".strip()

        if status_code == 401:
            raise NextSMSAuthenticationError(api_message)
        if status_code == 402:
            raise NextSMSInsufficientBalanceError(api_message, code=api_code, response_data=body)
        if status_code == 429:
            raise NextSMSRateLimitError(api_message, code=api_code or "429", response_data=body)
        if 500 <= status_code < 600:
            raise NextSMSServerError(api_message, code=str(status_code), response_data=body)
        if status_code == 422:
            raise NextSMSAPIError(api_message, code=api_code or "VALIDATION_ERROR", response_data=body)

        exc_class = _API_CODE_EXCEPTIONS.get(api_code, NextSMSAPIError)
        raise exc_class(api_message, code=api_code, response_data=body)

    # ------------------------------------------------------------------
    # Resource management
    # ------------------------------------------------------------------

    def close(self):
        """Close underlying HTTP session and free resources."""
        self.http.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
