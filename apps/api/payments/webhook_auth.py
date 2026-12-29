"""Strict fictional profile of the documented signature manifest, using stdlib.

The signature does not sign financial body fields. Only a verified resource GET
can supply economic authority. No real key, SDK or outbound request is accepted.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import hmac
import re

from orders.web_policy import ExternalPaymentTerms
from .contracts import PaymentValidationError, fingerprint
from .providers.mercadopago import decode, provider_id

MAX_BODY = 16384
PROFILE = "MP_RAW_SIGNED_FAKE_V1"
WINDOW_SECONDS = 300


@dataclass(frozen=True)
class WebhookContext:
    terms: ExternalPaymentTerms
    secret: str = field(repr=False)

    def __post_init__(self):
        if (type(self.terms) is not ExternalPaymentTerms or not isinstance(self.secret, str)
                or not self.secret.startswith("fictional-") or not 32 <= len(self.secret) <= 128):
            raise PaymentValidationError("Only a configured fictional webhook context is allowed")


def authenticate(*, context, headers, query, body, now):
    if type(context) is not WebhookContext or not isinstance(body, bytes) or len(body) > MAX_BODY:
        raise PaymentValidationError("Bounded fictional notification required")
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise PaymentValidationError("Aware intake clock required")
    required = {"x-signature", "x-request-id"}
    parsed = {}
    for key, value in headers:
        key = key.lower()
        if key in required:
            if key in parsed or not isinstance(value, str):
                raise PaymentValidationError("Ambiguous authentication headers")
            parsed[key] = value
    if set(parsed) != required:
        raise PaymentValidationError("Required authentication headers missing")
    signature = re.fullmatch(r"ts=([0-9]{10}|[0-9]{13}),v1=([0-9a-f]{64})", parsed["x-signature"])
    request_id = parsed["x-request-id"]
    if not signature or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request_id):
        raise PaymentValidationError("Malformed authentication headers")
    params = {}
    for key, value in query:
        if key not in {"data.id", "type"} or key in params or not isinstance(value, str):
            raise PaymentValidationError("Ambiguous notification query")
        params[key] = value
    if set(params) != {"data.id", "type"}:
        raise PaymentValidationError("Required notification query missing")
    resource = provider_id(params["data.id"])
    ts, received = signature.groups()
    # Preserve case/raw signed fields, as the reviewed current official SDK does.
    manifest = f"id:{resource};request-id:{request_id};ts:{ts};"
    expected = hmac.new(context.secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        raise PaymentValidationError("Notification authentication failed")
    instant = datetime.fromtimestamp(int(ts) / (1000 if len(ts) == 13 else 1), timezone.utc)
    try:
        value = decode(body)
        payload_sha256=fingerprint(value)
    except (ValueError,TypeError,RecursionError,UnicodeError) as error:
        raise PaymentValidationError("Invalid bounded notification JSON") from error
    if (not isinstance(value, dict) or not isinstance(value.get("data"), dict)
            or value["data"].get("id") != resource or value.get("type") != params["type"]
            or value.get("api_version") != "v1" or value.get("live_mode") is not False
            or str(value.get("user_id")) != context.terms.receiver
            or str(value.get("application_id")) != context.terms.application):
        raise PaymentValidationError("Notification context or query/body mismatch")
    topic, action = value["type"], value.get("action")
    if (not isinstance(topic, str) or not re.fullmatch(r"[a-z_]{1,32}", topic)
            or not isinstance(action, str) or not re.fullmatch(r"[a-z_.]{1,64}", action)):
        raise PaymentValidationError("Invalid notification type")
    event = value.get("id")
    if event is not None and (type(event) not in (str, int) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", str(event))):
        raise PaymentValidationError("Invalid notification identity")
    reference = value["data"].get("external_reference", "")
    if reference:
        provider_id(reference)
    # Only the authenticated delivery manifest defines intake identity. A body
    # event ID is not signed and must not turn one replay into unlimited jobs.
    # Re-signed deliveries may repeat an event; economic application deduplicates
    # independently by the persistent attempt/intent, never by order/topic alone.
    delivery_sha256=hashlib.sha256(manifest.encode()).hexdigest()
    return {"provider": context.terms.provider, "mode": context.terms.mode,
        "receiver": context.terms.receiver, "application": context.terms.application,
        "notification_key": "delivery:" + delivery_sha256,
        "resource_id": resource, "reference": reference, "topic": topic, "action": action,
        "payload_sha256": payload_sha256, "delivery_sha256": delivery_sha256,
        "signed_at": instant, "profile": PROFILE,
        "fresh": abs((now - instant).total_seconds()) <= WINDOW_SECONDS}
