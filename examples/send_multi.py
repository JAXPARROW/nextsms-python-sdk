"""
Example: a different text per recipient, up to 500 in one request.
"""

from nextsms import NextSMS

with NextSMS(api_token="YOUR_API_TOKEN") as sms:
    response = sms.send_multi(
        [
            {"to": "255712345678", "text": "Hi Asha, your balance is 5,000 TZS."},
            {"to": "255754000111", "text": "Hi John, your balance is 12,500 TZS."},
        ],
        sender_id="YOUR_SENDER_ID",
        reference="balances-77",
    )
    print(response.message_ids)
