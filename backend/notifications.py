import os
import requests

# Set these as environment variables (see README) — get them from twilio.com.
TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN")
TWILIO_FROM_NUMBER = os.environ.get("TWILIO_FROM_NUMBER")  # your Twilio phone number, e.g. +15551234567


def sms_configured() -> bool:
    return bool(TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER)


def send_sms(to_number: str, message: str) -> bool:
    """Send an SMS via Twilio. Never raises — logs and returns False on any failure
    so a notification problem never breaks order status updates."""
    if not to_number:
        return False

    if not sms_configured():
        print(f"[SMS] Not configured — would have sent to {to_number}: {message}")
        return False

    url = f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_ACCOUNT_SID}/Messages.json"
    try:
        resp = requests.post(
            url,
            data={"To": to_number, "From": TWILIO_FROM_NUMBER, "Body": message},
            auth=(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN),
            timeout=10,
        )
        if resp.status_code >= 300:
            print(f"[SMS] Failed ({resp.status_code}) sending to {to_number}: {resp.text}")
            return False
        return True
    except Exception as e:
        print(f"[SMS] Error sending to {to_number}: {e}")
        return False
