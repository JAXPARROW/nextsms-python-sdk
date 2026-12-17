"""
Example: health check, verify the API is reachable and credentials are valid.
"""

from nextsms import NextSMS

client = NextSMS(api_token="YOUR_API_TOKEN")

if client.is_healthy():
    print("NextSMS API is up and credentials are valid.")
else:
    print("NextSMS API is unreachable or credentials are wrong.")

client.close()
