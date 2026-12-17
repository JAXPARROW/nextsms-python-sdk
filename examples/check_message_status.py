"""
Example: find the delivery status of a message you sent.

Logs can't be filtered by messageId, so narrow the search: by the reference
you sent it with (exact), or by recipient and date.
"""

from nextsms import NextSMS, statuses

with NextSMS(api_token="YOUR_API_TOKEN") as sms:
    response = sms.get_message_status("391959657196823182", reference="order-1001")
    if response.data["results"]:
        entry = response.data["results"][0]
        print(f"{entry['to']}: {entry['status']['name']} -> {statuses.status_outcome(entry['status'])}")
    else:
        print("Not found in the fetched log page")
