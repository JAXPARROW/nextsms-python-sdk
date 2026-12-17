"""
Example: account balance.
"""

from nextsms import NextSMS

with NextSMS(api_token="YOUR_API_TOKEN") as sms:
    d = sms.get_balance().data
    print(f"Balance: {d['display']} (default channel: {d.get('default')})")
