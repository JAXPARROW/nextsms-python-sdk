"""
Example: send one message to many recipients (one request).
"""

from nextsms import NextSMS, NextSMSValidationError, statuses

RECIPIENTS = [
    "255712345678",
    "255712345679",
    "0712345680",
]

with NextSMS(api_token="YOUR_API_TOKEN") as sms:
    try:
        response = sms.send_bulk_sms(
            sender_id="YOUR_SENDER_ID",
            recipients=RECIPIENTS,
            message="Bulk announcement from NextSMS SDK!",
            reference="announce-2026-12",
        )
        accepted = [m for m in response.data["messages"]
                    if statuses.status_outcome(m["status"]) != statuses.FAILED]
        print(f"Accepted {len(accepted)} of {len(response.data['messages'])}")
    except NextSMSValidationError as e:
        print(f"Validation error: {e}")
