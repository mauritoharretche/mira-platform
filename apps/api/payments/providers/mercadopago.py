"""Checkout Pro Orders profile. PAY-03B has no network transport or credentials.

Public reference: /developers/es/reference/online-payments/checkout-pro/.
Provider payloads are untrusted and are reduced to a bounded, non-PII snapshot.
An observation here is NOT authoritative funding; that application belongs to C.
"""
from datetime import datetime, timezone
from decimal import Decimal
import json
import re
from urllib.parse import parse_qs, urlencode, urlsplit

from payments.contracts import PaymentValidationError, canonical, cents, money
from .contracts import (CheckoutContext, CreateOutcome, CreateResult, LookupOutcome,
                        LookupResult, RestRequest)

MAX_RESPONSE = 65536
SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
PROFILE = "MP_CHECKOUT_PRO_ORDERS_AR_FAKE_V1"


def provider_id(value):
    if not isinstance(value, str) or not SAFE_ID.fullmatch(value):
        raise PaymentValidationError("Bounded opaque provider identity required")
    return value


def _amount(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,2})?", value):
        raise PaymentValidationError("Invalid provider money")
    return money(cents(Decimal(value)))


def _object(pairs):
    value = {}
    for k, v in pairs:
        if k in value:
            raise PaymentValidationError("Duplicate provider field")
        value[k] = v
    return value


def decode(body):
    if not isinstance(body, bytes) or len(body) > MAX_RESPONSE:
        raise PaymentValidationError("Bounded provider response required")
    def invalid(_):
        raise PaymentValidationError("Non-finite provider JSON")
    return json.loads(body, object_pairs_hook=_object, parse_float=Decimal,
                      parse_constant=invalid)


def _instant(value):
    if not isinstance(value, str) or len(value) > 48:
        raise PaymentValidationError("Explicit provider timestamp required")
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if date.utcoffset() is None:
        raise PaymentValidationError("Aware provider timestamp required")
    return date.isoformat()


def _checkout_url(value, resource):
    if not isinstance(value, str) or len(value) > 2048:
        raise PaymentValidationError("Bounded checkout URL required")
    u = urlsplit(value)
    if (u.scheme != "https" or u.hostname != "www.mercadopago.com.ar" or u.port is not None
            or u.username or u.password or u.fragment or u.path != "/checkout/v1/redirect"
            or parse_qs(u.query).get("order_id") != [resource]):
        raise PaymentValidationError("Untrusted checkout URL")
    # B deliberately does not expose or persist navigation credentials/URLs.


def normalize(value, context, *, created=False):
    if (not isinstance(value, dict) or value.get("type") != "online"
            or value.get("processing_mode") != "manual" or value.get("capture_mode") != "automatic_async"
            or value.get("country_code") != "ARG" or value.get("currency") != "ARS"
            or value.get("external_reference") != context.reference
            or value.get("user_id") != context.terms.receiver
            or not isinstance(value.get("integration_data"), dict)
            or value["integration_data"].get("application_id") != context.terms.application
            or ("live_mode" in value and value["live_mode"] is not False)):
        raise PaymentValidationError("Provider binding mismatch")
    resource = provider_id(value.get("id"))
    total, paid = _amount(value.get("total_amount")), _amount(value.get("total_paid_amount"))
    if total != money(context.amount_ars, positive=True) or paid > total:
        raise PaymentValidationError("Provider total mismatch")
    created_at, updated_at = _instant(value.get("created_date")), _instant(value.get("last_updated_date"))
    if datetime.fromisoformat(updated_at) < datetime.fromisoformat(created_at):
        raise PaymentValidationError("Inconsistent provider timestamps")
    transactions = value.get("transactions")
    if not isinstance(transactions, dict) or not isinstance(transactions.get("payments"), list):
        raise PaymentValidationError("Explicit payment collection required")
    payments = transactions["payments"]
    if len(payments) > 20:
        raise PaymentValidationError("Too many payment resources")
    rows = []
    for row in payments:
        if not isinstance(row, dict):
            raise PaymentValidationError("Invalid payment resource")
        amount, portion = _amount(row.get("amount")), _amount(row.get("paid_amount"))
        if amount <= 0 or portion > amount:
            raise PaymentValidationError("Invalid payment portion")
        status, detail = row.get("status"), row.get("status_detail")
        if not isinstance(status, str) or not isinstance(detail, str) or max(len(status), len(detail)) > 64:
            raise PaymentValidationError("Invalid payment status")
        rows.append({"id": provider_id(row.get("id")), "amount_ars": cents(amount),
                     "paid_ars": cents(portion), "status": status, "detail": detail})
    if len({r["id"] for r in rows}) != len(rows) or sum((money(r["paid_ars"]) for r in rows), Decimal(0)) != paid:
        raise PaymentValidationError("Duplicate or inconsistent payment resources")
    status, detail = value.get("status"), value.get("status_detail")
    state, closed = "REVIEW", False
    if (status, detail) == ("created", "created") and paid == 0:
        state = "PENDING"
    elif status == "processing" and detail in {"in_process", "pending_review_manual"}:
        state = "PENDING"
    elif (status, detail) == ("action_required", "waiting_capture") and paid == 0:
        state = "PENDING"
    elif (status, detail) == ("processed", "accredited"):
        if not rows or paid != total or sum((money(r["amount_ars"]) for r in rows), Decimal(0)) != total:
            raise PaymentValidationError("Incomplete captured resource sum")
        if all(r["status"] == "processed" and r["detail"] == "accredited"
               and r["amount_ars"] == r["paid_ars"] for r in rows):
            state = "CAPTURE_OBSERVED"
    elif (status, detail) == ("canceled", "canceled") and paid == 0:
        closed = all(r["status"] in {"failed", "canceled"} and money(r["paid_ars"]) == 0 for r in rows)
        state = "CLOSED_UNPAID" if closed else "REVIEW"
    # failed payment/order is not a guarantee that another transaction cannot pay.
    if not isinstance(status, str) or not isinstance(detail, str) or max(len(status), len(detail)) > 64:
        raise PaymentValidationError("Invalid order status")
    if created:
        if (status, detail) != ("created", "created") or state != "PENDING":
            raise PaymentValidationError("Creation is not capture evidence")
        _checkout_url(value.get("checkout_url"), resource)
    return {"profile": PROFILE, "provider": context.terms.provider, "mode": context.terms.mode,
            "receiver": context.terms.receiver, "application": context.terms.application,
            "resource_id": resource, "reference": context.reference, "amount_ars": cents(total),
            "paid_ars": cents(paid), "currency": "ARS", "status": status, "detail": detail,
            "knowledge": state, "closed_unpaid": closed, "payments": rows,
            "created_at": created_at, "updated_at": updated_at}


def checkout_body(context, lines, *, now):
    """One commercial portion per item; money/weight originate in Orders only."""
    if type(context) is not CheckoutContext or context.deadline.utcoffset() is None or now.utcoffset() is None:
        raise PaymentValidationError("Explicit checkout context required")
    remaining = int((context.deadline - now).total_seconds())
    if remaining < 180:
        raise PaymentValidationError("Insufficient experimental reservation margin")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 30:
        raise PaymentValidationError("Bounded immutable commercial lines required")
    items, total = [], Decimal(0)
    for index, line in enumerate(lines, 1):
        amount = money(line["amount_ars"])
        # Zero-value lines have no provider charge item, but remain in Orders/hash.
        if amount:
            total += amount
            label = line["commercial"]["variant_label"]
            title = f"{label} · {line['quantity']} {line['unit']}"
            if not title.isprintable() or len(title) > 255:
                raise PaymentValidationError("Bounded commercial title required")
            items.append({"external_code": str(index), "title": title, "quantity": 1, "unit_price": cents(amount)})
    if total != money(context.amount_ars, positive=True):
        raise PaymentValidationError("Immutable item sum differs from order")
    return canonical({"type": "online", "processing_mode": "manual", "capture_mode": "automatic_async",
        "external_reference": context.reference, "total_amount": context.amount_ars,
        "expiration_time": f"PT{max(1, remaining - 180)}S", "payer": {"email": "fictional-payer@example.invalid"},
        "items": items, "config": {"payment_method": {
            "not_allowed_types": ["ticket", "bank_transfer", "atm"]}}}).encode()


class MercadoPagoOrders:
    def __init__(self, *, transport):
        from .fake import FakeRestTransport
        if type(transport) is not FakeRestTransport:
            raise PaymentValidationError("Only reviewed deterministic fake transport is enabled")
        self.transport = transport

    def _context(self, context):
        from .fake import FakeRestTransport
        if type(self.transport) is not FakeRestTransport:
            raise PaymentValidationError("Replacing the fake transport is forbidden")
        if type(context) is not CheckoutContext or context.terms != self.transport.terms:
            raise PaymentValidationError("Transport scope differs from binding")
        provider_id(context.reference)
        provider_id(context.idempotency_key)

    def create(self, context, body):
        self._context(context)
        try:
            response = self.transport.send(RestRequest("POST", "/v1/orders",
                (("Content-Type", "application/json"), ("X-Idempotency-Key", context.idempotency_key)), body))
            if response.status in {400, 401, 403, 422}:
                # Request rejection is NOT an authoritative unpaid/closed proof.
                return CreateResult(CreateOutcome.REJECTED, reason="REQUEST_REJECTED_REVIEW_REQUIRED")
            if response.status != 201:
                return CreateResult(CreateOutcome.UNKNOWN, reason="TRANSPORT_RESULT_UNCERTAIN")
            observation = normalize(decode(response.body), context, created=True)
            return CreateResult(CreateOutcome.CREATED, observation)
        except (TimeoutError, ConnectionError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
            return CreateResult(CreateOutcome.UNKNOWN, reason="UNVERIFIED_CREATE_RESPONSE")

    def lookup(self, context, resource_id=None):
        self._context(context)
        try:
            if resource_id is not None:
                path = "/v1/orders/" + provider_id(resource_id)
            else:
                now = datetime.now(timezone.utc)
                if context.created_at.utcoffset() is None or not 0 <= (now - context.created_at).total_seconds() <= 30 * 86400:
                    return LookupResult(LookupOutcome.UNAVAILABLE, reason="SEARCH_WINDOW_REQUIRES_REVIEW")
                path = "/v1/orders?" + urlencode({"external_reference": context.reference,
                    "begin_date": context.created_at.isoformat(), "end_date": now.isoformat(),
                    "offset": "0", "limit": "20"})
            response = self.transport.send(RestRequest("GET", path))
            if response.status == 404:
                return LookupResult(LookupOutcome.NOT_OBSERVED, reason="NOT_PROOF_OF_FAILURE")
            if response.status != 200:
                return LookupResult(LookupOutcome.UNAVAILABLE, reason="READ_UNAVAILABLE")
            value = decode(response.body)
            if resource_id is None:
                if not isinstance(value, dict) or not isinstance(value.get("data"), list) or len(value["data"]) > 20:
                    raise PaymentValidationError("Bounded search response required")
                paging = value.get("paging")
                if not isinstance(paging, dict) or any(not isinstance(paging.get(k), str)
                        or not re.fullmatch(r"0|[1-9][0-9]{0,8}", paging[k]) for k in ("total", "total_pages", "offset", "limit")):
                    raise PaymentValidationError("Explicit search pagination required")
                if not value["data"]:
                    return LookupResult(LookupOutcome.NOT_OBSERVED, reason="EMPTY_PAGE_NOT_PROOF_OF_FAILURE")
                if len(value["data"]) != 1 or paging["total"] != "1" or paging["offset"] != "0" or paging["total_pages"] != "1":
                    return LookupResult(LookupOutcome.UNAVAILABLE, reason="AMBIGUOUS_OR_INCOMPLETE_SEARCH")
                value = value["data"][0]
            observation = normalize(value, context)
            if resource_id is not None and observation["resource_id"] != resource_id:
                raise PaymentValidationError("Returned resource identity differs")
            return LookupResult(LookupOutcome.OBSERVED, observation)
        except (TimeoutError, ConnectionError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
            return LookupResult(LookupOutcome.UNAVAILABLE, reason="UNVERIFIED_LOOKUP_RESPONSE")

    def discover(self, terms, resource_id):
        """One configured-account fake GET, returning only a correlation hint.

        Payload is transient/bounded and hidden from repr; only normalize() with
        an exact persisted CheckoutContext may interpret it economically.
        """
        from orders.web_policy import ExternalPaymentTerms
        from .fake import FakeRestTransport
        from .contracts import ResourceProbe
        if type(self.transport) is not FakeRestTransport or type(terms) is not ExternalPaymentTerms or terms!=self.transport.terms:
            raise PaymentValidationError('Explicit fictional discovery scope required')
        resource_id=provider_id(resource_id)
        try:
            response=self.transport.send(RestRequest('GET','/v1/orders/'+resource_id))
            if response.status==404:
                return ResourceProbe(LookupOutcome.NOT_OBSERVED,terms,resource_id,reason='RESOURCE_NOT_OBSERVED')
            if response.status!=200:
                return ResourceProbe(LookupOutcome.UNAVAILABLE,terms,resource_id,reason='READ_UNAVAILABLE')
            value=decode(response.body)
            if (not isinstance(value,dict) or value.get('id')!=resource_id or value.get('type')!='online'
                    or value.get('user_id')!=terms.receiver or value.get('currency')!='ARS'
                    or value.get('country_code')!='ARG' or value.get('processing_mode')!='manual'
                    or value.get('capture_mode')!='automatic_async'
                    or not isinstance(value.get('integration_data'),dict)
                    or value['integration_data'].get('application_id')!=terms.application
                    or ('live_mode' in value and value['live_mode'] is not False)):
                raise PaymentValidationError('Discovery scope differs')
            reference=provider_id(value.get('external_reference'))
            return ResourceProbe(LookupOutcome.OBSERVED,terms,resource_id,reference,response.body)
        except (TimeoutError,ConnectionError):
            return ResourceProbe(LookupOutcome.UNAVAILABLE,terms,resource_id,reason='READ_UNAVAILABLE')
        except (ValueError,TypeError,KeyError,OverflowError,RecursionError):
            return ResourceProbe(LookupOutcome.UNAVAILABLE,terms,resource_id,reason='UNVERIFIED_DISCOVERY_RESPONSE')

    def verify_discovery(self, probe, context):
        from .contracts import ResourceProbe
        self._context(context)
        if type(probe) is not ResourceProbe or probe.terms!=context.terms or probe.reference!=context.reference:
            raise PaymentValidationError('Discovery is not an exact persisted context')
        try:
            observation=normalize(decode(probe.payload),context)
            if observation['resource_id']!=probe.resource_id:
                raise PaymentValidationError('Discovery resource differs')
            return LookupResult(LookupOutcome.OBSERVED,observation)
        except (ValueError,TypeError,KeyError,OverflowError,RecursionError):
            return LookupResult(LookupOutcome.UNAVAILABLE,reason='UNVERIFIED_DISCOVERY_RESPONSE')
