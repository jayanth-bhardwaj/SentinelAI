"""Explicit semantics for supported outcomes. Preserve the original HTTP status."""

from typing import Literal

Stage = Literal[
    "order_created",
    "cancelled",
    "expired",
    "declined",
    "payment_error",
    "paid",
    "receipt_sent",
    "receipt_retry",
    "receipt_failed",
]
EXPECTED = {
    ("GET", "/auth/me", 401): "signed_out",
    ("POST", "/orders/{order_id}/pay", 402): "card_declined",
}


def classification(metrics):
    status = metrics["status"]
    if status < 400:
        return "ok"
    if metrics.get("expected"):
        return metrics["expected"]
    return "server_error" if status >= 500 else "client_error"


def failed(metrics):
    return classification(metrics) in ("client_error", "server_error")
