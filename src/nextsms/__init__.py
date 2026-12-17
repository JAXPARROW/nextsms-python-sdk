"""
NextSMS Python SDK: client for the NextSMS API (Tanzania), v1 and v2.
"""

from . import statuses, webhooks
from .client import NextSMSClient, NextSMSResponse
from .sms import SMSMixin
from .reseller import ResellerMixin
from .exceptions import (
    NextSMSError,
    NextSMSAuthenticationError,
    NextSMSValidationError,
    NextSMSAPIError,
    NextSMSRateLimitError,
    NextSMSInsufficientBalanceError,
    NextSMSInvalidSenderError,
    NextSMSConnectionError,
    NextSMSAmbiguousResponseError,
    NextSMSServerError,
    NextSMSWebhookError,
)
from .webhooks import DeliveryCallback, ReplyCallback, parse_callback


class NextSMS(NextSMSClient, SMSMixin, ResellerMixin):
    """
    Complete NextSMS client — entry point for all SDK features.

    Example::

        from nextsms import NextSMS

        sms = NextSMS(api_token="YOUR_API_TOKEN")   # API v2
        # or: NextSMS(username="...", password="...")  # API v1

        resp = sms.send_sms(
            sender_id="YOUR_SENDER_ID",
            recipient="255712345678",
            message="Hello from NextSMS SDK!",
            reference="order-1001",
        )
        print(resp.message_ids)

        # Same text to many numbers
        resp = sms.send_bulk_sms(
            sender_id="YOUR_SENDER_ID",
            recipients=["255712345678", "255712345679"],
            message="Bulk hello!",
        )

        # Find it again later
        sms.get_logs(reference="order-1001")

        sms.close()
    """


__version__ = "0.3.0"

__all__ = [
    "NextSMS",
    "NextSMSClient",
    "NextSMSResponse",
    "NextSMSError",
    "NextSMSAuthenticationError",
    "NextSMSValidationError",
    "NextSMSAPIError",
    "NextSMSRateLimitError",
    "NextSMSInsufficientBalanceError",
    "NextSMSInvalidSenderError",
    "NextSMSConnectionError",
    "NextSMSAmbiguousResponseError",
    "NextSMSServerError",
    "NextSMSWebhookError",
    "DeliveryCallback",
    "ReplyCallback",
    "parse_callback",
    "statuses",
    "webhooks",
]
