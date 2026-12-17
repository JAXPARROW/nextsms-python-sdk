"""
Example: send a single SMS.

Give it a reference (your own id, max 50 chars, no spaces) so you can find
the message again with get_logs(reference=...).
"""

from nextsms import NextSMS, NextSMSInsufficientBalanceError, NextSMSValidationError, statuses

with NextSMS(api_token="YOUR_API_TOKEN") as sms:
    try:
        response = sms.send_sms(
            sender_id="YOUR_SENDER_ID",
            recipient="255712345678",
            message="Hello from NextSMS Python SDK!",
            reference="order-1001",
        )
        # A 200 can still reject a number: check each recipient's status.
        for m in response.data["messages"]:
            outcome = statuses.status_outcome(m["status"])
            print(f"{m['to']}: {m['status']['name']} ({outcome}) id={m.get('messageId')}")
    except NextSMSValidationError as e:
        print(f"Validation error: {e}")
    except NextSMSInsufficientBalanceError:
        print("Not enough SMS credits: nothing was sent.")
