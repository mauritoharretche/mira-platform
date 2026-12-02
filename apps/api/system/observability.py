"""Low-cardinality technical events, deliberately separate from transactional Audit."""
import json
import logging
import math
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from ipaddress import ip_address
from uuid import uuid4

from django.conf import settings
from django.db import connections

request_id = ContextVar("mira_request_id", default=None)
EVENTS = frozenset({"request", "database_probe", "inventory_gate", "financial_delivery", "recovery_lookup"})
OUTCOMES = frozenset({"available", "unavailable", "completed", "failed", "delivery_uncertain", "found", "absent_not_failure", "denied"})
SURFACES = frozenset({"health", "financial", "recovery", "operator", "other"})


def event(name, **fields):
    logging.getLogger("mira.runtime").info("technical_event", extra={"mira_event": name, "mira_fields": fields, "mira_request_id": request_id.get()})


class SafeJSONFormatter(logging.Formatter):
    def format(self, record):
        name = getattr(record, "mira_event", None)
        result = {"time": datetime.now(timezone.utc).isoformat(), "level": record.levelname if record.levelname in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"} else "ERROR",
                  "event": name if isinstance(name, str) and name in EVENTS else "unclassified_log"}
        correlation = getattr(record, "mira_request_id", None)
        if isinstance(correlation, str) and len(correlation) == 32 and all(c in "0123456789abcdef" for c in correlation):
            result["request_id"] = correlation
        fields = getattr(record, "mira_fields", {})
        if isinstance(fields, dict):
            for key, allowed in [("outcome", OUTCOMES), ("surface", SURFACES)]:
                if isinstance(fields.get(key), str) and fields[key] in allowed:
                    result[key] = fields[key]
            if isinstance(fields.get("method"), str) and fields["method"] in {"GET", "POST", "HEAD", "OPTIONS"}:
                result["method"] = fields["method"]
            status = fields.get("status")
            if type(status) is int and 100 <= status <= 599:
                result["status_class"] = str(status // 100) + "xx"
            duration = fields.get("duration_ms")
            if type(duration) in {int, float} and math.isfinite(duration) and 0 <= duration <= 3_600_000:
                result["duration_ms"] = round(duration, 3)
        # No getMessage(), args, exc_info, raw URLs/SQL, payloads or arbitrary extras.
        return json.dumps(result, separators=(",", ":"), allow_nan=False)


class TrustedProxyMiddleware:
    """Exact peer IPs only; the HTTP server must not pre-trust forwarded headers."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            trusted = ip_address(request.META.get("REMOTE_ADDR", "")) in {ip_address(ip) for ip in settings.MIRA_TRUSTED_PROXY_IPS}
        except ValueError:
            trusted = False
        proto = request.META.pop("HTTP_X_FORWARDED_PROTO", None)
        for key in ("HTTP_FORWARDED", "HTTP_X_FORWARDED_HOST", "HTTP_X_FORWARDED_PORT", "HTTP_X_FORWARDED_FOR"):
            request.META.pop(key, None)
        if trusted and proto == "https":
            request.META["wsgi.url_scheme"] = "https"
        return self.get_response(request)


class RequestTelemetryMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        correlation = uuid4().hex  # Incoming correlation headers are untrusted input.
        token = request_id.set(correlation)
        start = time.perf_counter()
        path = request.path
        recovery = path.startswith(("/api/v1/operator/pos/financial-operations/", "/api/v1/operator/pos/peripheral-operations/"))
        financial = path.startswith("/api/v1/operator/pos/") and request.method == "POST"
        surface = "health" if path.startswith("/api/v1/health/") else "recovery" if recovery else "financial" if financial else "operator" if path.startswith("/api/v1/operator/") else "other"

        def measured(execute, sql, params, many, context):
            if sql != "SELECT pg_advisory_xact_lock(%s)" or params != [0x4D495241494E56]:
                return execute(sql, params, many, context)
            gate_start = time.perf_counter()
            try:
                result = execute(sql, params, many, context)
            except Exception:
                event("inventory_gate", outcome="failed", duration_ms=(time.perf_counter() - gate_start) * 1000)
                raise
            event("inventory_gate", outcome="completed", duration_ms=(time.perf_counter() - gate_start) * 1000)
            return result

        try:
            with connections["default"].execute_wrapper(measured):
                response = self.get_response(request)
            event("request", surface=surface, method=request.method, status=response.status_code, duration_ms=(time.perf_counter() - start) * 1000)
            if financial and response.status_code >= 500:
                event("financial_delivery", outcome="delivery_uncertain")
            if recovery:
                event("recovery_lookup", outcome="found" if response.status_code == 200 else "absent_not_failure" if response.status_code == 404 else "denied" if response.status_code == 403 else "unavailable")
            response["X-Request-ID"] = correlation
            return response
        finally:
            request_id.reset(token)
