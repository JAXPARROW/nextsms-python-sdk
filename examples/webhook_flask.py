"""
Example: receive delivery callbacks (Flask).

Set the Delivery Callback URL and a Verify Token in the NextSMS dashboard:
Customer Profile -> Customization -> Webhooks. NextSMS waits 5 seconds and
does not retry, so answer fast and keep polling (get_logs) as a fallback.
"""

import os

from flask import Flask, request

from nextsms import DeliveryCallback, NextSMSWebhookError, parse_callback

app = Flask(__name__)
VERIFY_TOKEN = os.environ["NEXTSMS_VERIFY_TOKEN"]


@app.post("/nextsms/callback")
def nextsms_callback():
    try:
        cb = parse_callback(request.get_data(), verify_token=VERIFY_TOKEN)
    except NextSMSWebhookError:
        return {"ok": False}, 401
    if isinstance(cb, DeliveryCallback) and cb.is_final:
        # cb.outcome is "delivered", "failed" or "unknown"
        print(f"message {cb.message_id}: {cb.status} -> {cb.outcome}")
    return {"ok": True}, 200
