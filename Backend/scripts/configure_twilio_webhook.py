"""Point the Twilio number at this installation's webhook. Needs the TWILIO_* settings."""

import sys

import httpx

from app.core.config import get_settings

API = "https://api.twilio.com/2010-04-01"


def main() -> int:
    """Update the number's inbound SMS URL."""
    settings = get_settings()
    if not (settings.twilio_account_sid and settings.twilio_auth_token and settings.twilio_phone_number):
        print("Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_PHONE_NUMBER first.")
        return 1
    account = settings.twilio_account_sid.get_secret_value()
    url = settings.twilio_inbound_webhook_url or f"{settings.public_api_url.rstrip('/')}/api/v1/twilio/webhook"
    if not url.startswith("https://"):
        print(f"Twilio needs a public HTTPS address, but the webhook URL is {url}.")
        return 1

    numbers = f"{API}/Accounts/{account}/IncomingPhoneNumbers"
    with httpx.Client(timeout=15, auth=(account, settings.twilio_auth_token.get_secret_value())) as client:
        found = client.get(f"{numbers}.json", params={"PhoneNumber": settings.twilio_phone_number}).raise_for_status()
        matches = found.json().get("incoming_phone_numbers") or []
        if not matches:
            print("This Twilio account does not own that number.")
            return 1
        client.post(
            f"{numbers}/{matches[0]['sid']}.json", data={"SmsUrl": url, "SmsMethod": "POST"}
        ).raise_for_status()
    print(f"Inbound texts now go to {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
