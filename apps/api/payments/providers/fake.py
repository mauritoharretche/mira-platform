"""Scripted in-memory REST peer, never sockets, tokens, accounts or real money."""
from copy import deepcopy
from datetime import datetime, timezone
from threading import RLock
from urllib.parse import parse_qs, urlsplit
from uuid import NAMESPACE_URL, uuid5

from django.db import connection
from orders.web_policy import ExternalPaymentTerms
from payments.contracts import PaymentConflictError, canonical
from .contracts import RestResponse


class FakeRestTransport:
    def __init__(self, terms, *, scenario="CREATED"):
        if type(terms) is not ExternalPaymentTerms or scenario not in {
                "CREATED", "REJECTED", "TIMEOUT", "LOST", "UNAVAILABLE", "MALFORMED"}:
            raise ValueError("Explicit fictional transport configuration required")
        self.terms, self.scenario = terms, scenario
        self.requests, self.resources, self.keys, self.responses = [], {}, {}, []
        self._lock = RLock()

    def enqueue(self, response):
        with self._lock:
            self.responses.append(response)

    def send(self, request):
        if connection.in_atomic_block:
            raise RuntimeError("Provider I/O inside a database transaction is forbidden")
        with self._lock:
            self.requests.append(request)
            if self.responses:
                response = self.responses.pop(0)
                if isinstance(response, Exception):
                    raise response
                return response
            if request.method == "POST":
                if request.path != "/v1/orders":
                    raise ValueError("No other fake write operation is implemented")
                from .mercadopago import decode
                value = decode(request.body)
                key = dict(request.headers)["X-Idempotency-Key"]
                if key in self.keys and self.keys[key] != request.body:
                    raise PaymentConflictError("Fake idempotency key payload mismatch")
                self.keys[key] = request.body
                if self.scenario == "TIMEOUT":
                    raise TimeoutError("Fictional timeout before any observed effect")
                if self.scenario == "REJECTED":
                    return RestResponse(400, b'{}')
                if self.scenario == "UNAVAILABLE":
                    return RestResponse(503, b'{}')
                resource_id = "ORD" + uuid5(NAMESPACE_URL, canonical(self.terms.snapshot()) + value["external_reference"]).hex.upper()
                now = datetime.now(timezone.utc).isoformat()
                self.resources.setdefault(resource_id, {"id": resource_id, "type": "online", "processing_mode": "manual",
                    "capture_mode": "automatic_async", "country_code": "ARG", "currency": "ARS",
                    "status": "created", "status_detail": "created", "user_id": self.terms.receiver,
                    "integration_data": {"application_id": self.terms.application},
                    "external_reference": value["external_reference"], "total_amount": value["total_amount"],
                    "total_paid_amount": "0.00", "transactions": {"payments": []},
                    "created_date": now, "last_updated_date": now,
                    "checkout_url": "https://www.mercadopago.com.ar/checkout/v1/redirect?order_id=" + resource_id})
                if self.scenario == "LOST":
                    raise ConnectionError("Fictional effect persisted, response lost")
                if self.scenario == "MALFORMED":
                    return RestResponse(201, b'{"id":null}')
                return RestResponse(201, canonical(self.resources[resource_id]).encode())
            if request.method != "GET":
                raise ValueError("Unsupported fake method")
            url = urlsplit(request.path)
            if url.path == "/v1/orders":
                reference = parse_qs(url.query).get("external_reference", [None])[0]
                rows = [deepcopy(v) for v in self.resources.values() if v["external_reference"] == reference]
                return RestResponse(200, canonical({"data": rows, "paging": {"total": str(len(rows)),
                    "total_pages": "1" if rows else "0", "offset": "0", "limit": "20"}}).encode())
            resource = self.resources.get(url.path.removeprefix("/v1/orders/"))
            return RestResponse(404, b'{}') if resource is None else RestResponse(200, canonical(resource).encode())
