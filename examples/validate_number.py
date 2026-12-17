"""
Example: check a phone number.

NextSMS has no validation endpoint. Format checks happen locally; to check a
number against NextSMS's networks, do a free test send and read its status.
"""

from nextsms import NextSMS, NextSMSValidationError, statuses
from nextsms.utils.validators import PhoneNumberValidator

number = "0712345678"
if not PhoneNumberValidator.validate(number):
    raise SystemExit(f"{number} is not a valid Tanzanian number")

with NextSMS(api_token="YOUR_API_TOKEN") as sms:
    try:
        r = sms.send_sms("YOUR_SENDER_ID", number, "check", test=True)
        status = r.data["messages"][0]["status"]
        print(f"{number}: {status['name']} ({statuses.status_outcome(status)})")
    except NextSMSValidationError as e:
        print(f"Invalid: {e}")
