"""Default-off, loopback/test-only notification boundary; no guest authority."""
from ipaddress import ip_address
from urllib.parse import urlsplit
from django.conf import settings
from django.db import transaction, DatabaseError
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from identity.contracts import AccessDenied
from orders.safety import require_orders_test_context, destination_metadata_safe
from .contracts import PaymentConflictError, PaymentValidationError
from .provider_intake import receive
from .webhook_auth import MAX_BODY, WebhookContext


@transaction.non_atomic_requests
@csrf_exempt  # This dedicated HMAC endpoint only; all guest/operator CSRF remains.
@require_POST
def notification(request):
    if not getattr(settings, "PAYMENT_WEBHOOK_TEST_ENABLED", False) or not destination_metadata_safe():
        return JsonResponse({"error": "not_enabled"}, status=404)
    try:
        host = urlsplit("http://"+request.get_host()).hostname
        if host not in {"127.0.0.1", "localhost", "::1"} or not ip_address(request.META.get("REMOTE_ADDR", "")).is_loopback:
            raise PaymentValidationError("Loopback boundary required")
        context = getattr(settings, "PAYMENT_WEBHOOK_TEST_CONTEXT", None)
        if type(context) is not WebhookContext:
            raise PaymentValidationError("Configured fictional context required")
        if request.content_type != "application/json" or int(request.META.get("CONTENT_LENGTH") or "0") > MAX_BODY:
            raise PaymentValidationError("Bounded JSON notification required")
        require_orders_test_context()
        raw_headers = getattr(request, "scope", {}).get("headers")
        headers = [(k.decode("ascii"), v.decode("ascii")) for k,v in raw_headers] if raw_headers is not None else list(request.headers.items())
        query = [(k,v) for k,values in request.GET.lists() for v in values]
        receive(context=context, headers=headers, query=query, body=request.body)
    except PaymentConflictError:
        return JsonResponse({"error":"identity_conflict"},status=409)
    except (PaymentValidationError, AccessDenied, ValueError, TypeError, UnicodeError):
        return JsonResponse({"error":"invalid_notification"},status=401)
    except DatabaseError:
        return JsonResponse({"error":"persistence_unavailable"},status=503)
    return JsonResponse({"received":True},status=200)
