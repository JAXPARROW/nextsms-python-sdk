"""
Example: test mode. Sends go to NextSMS's /test/ endpoints: validated and
answered like a real send, but nothing is sent, stored or charged (and the
messageIds are not real). Use it to check a Sender ID, numbers and parts.
"""

from nextsms import NextSMS

with NextSMS(api_token="YOUR_API_TOKEN", test_mode=True) as sms:
    response = sms.send_sms(
        sender_id="YOUR_SENDER_ID",
        recipient="255712345678",
        message="Test message, not sent",
    )
    m = response.data["messages"][0]
    print(f"{m['status']['name']}: {m['smsCount']} part(s), price {m.get('price')}")

# Or per call on a normal client: sms.send_sms(..., test=True)
