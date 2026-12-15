"""Every call to the M-Pesa gateway lives in this one file.

Today it can point at your existing PHP gateway; later at the new MPESA APP.
Only this module changes when the gateway changes.

Settings (environment variables): PAYMENTS_API_URL, PAYMENTS_API_KEY
"""
import os
import re

import httpx


class PaymentsNotConfigured(Exception):
    """Raised when the gateway settings are missing."""


class PaymentsError(Exception):
    """Raised when the gateway call fails."""


# Words a gateway might use for a result, mapped to our three states.
STATUS_MAP = {
    "completed": "completed", "success": "completed", "paid": "completed",
    "failed": "failed", "cancelled": "failed", "canceled": "failed", "timeout": "failed",
}

_PHONE = re.compile(r"^(?:254|0)?([17]\d{8})$")


def normalize_phone(raw: str):
    """Return 2547XXXXXXXX / 2541XXXXXXXX, or None if the number is not valid."""
    cleaned = re.sub(r"[\s\-()]", "", raw or "")
    if cleaned.startswith("+"):
        cleaned = cleaned[1:]
    match = _PHONE.match(cleaned)
    return "254" + match.group(1) if match else None


def request_stk_push(phone: str, amount: int, reference: str) -> dict:
    if os.getenv("PAYMENTS_FAKE") == "1":
        # LOCAL TESTING ONLY: pretend the gateway accepted the request, so you can test the
        # payment -> webhook -> review popup flow with Postman. Never set this on the live site.
        return {"checkout_request_id": "FAKE-" + reference[:8]}

    url = os.getenv("PAYMENTS_API_URL")
    key = os.getenv("PAYMENTS_API_KEY")
    if not url or not key:
        raise PaymentsNotConfigured

    # TODO: adapt this request (and the response handling) to the gateway you call.
    try:
        response = httpx.post(
            url,
            json={"phone": phone, "amount": amount, "reference": reference},
            headers={"Authorization": f"Bearer {key}"},
            timeout=15,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise PaymentsError(str(exc)) from exc

    try:
        return response.json()
    except ValueError:
        return {}


def query_payment_status(reference: str) -> str:
    """Ask the gateway whether a payment finished: "completed", "failed" or "pending".

    Settings: PAYMENTS_STATUS_URL (and PAYMENTS_API_KEY). Without them, or on any
    error, the answer is "pending" and the webhook remains the main source of truth.
    """
    url = os.getenv("PAYMENTS_STATUS_URL")
    key = os.getenv("PAYMENTS_API_KEY")
    if not url or not key:
        return "pending"
    # TODO: adapt the query and the response to your gateway's real format.
    try:
        response = httpx.get(url, params={"reference": reference},
                             headers={"Authorization": f"Bearer {key}"}, timeout=10)
        response.raise_for_status()
        status = str(response.json().get("status", "")).lower()
    except (httpx.HTTPError, ValueError, AttributeError):
        return "pending"
    return STATUS_MAP.get(status, "pending")
