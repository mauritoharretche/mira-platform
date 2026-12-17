"""Native Django session adapters. No client-provided principal is accepted."""
from datetime import timedelta

from django.contrib.auth import login, logout
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.views import LoginView
from django.db import DatabaseError
from django.http import JsonResponse
from django.middleware.csrf import get_token, rotate_token
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from system.http import DEADLINE_KEY, error_response, security_log

from .application import require_capability
from .contracts import AccessDenied, AuthenticationRequired, Capability
from .login_throttle import LoginThrottled, reserve_login_attempt

_SURFACE_CAPABILITIES = (
    Capability.PAY_READ, Capability.PAY_MANAGE, Capability.PAY_SIMULATE, Capability.PAY_REFUND, Capability.PAY_RECONCILE, Capability.PAY_RECOVER,
    Capability.CUSTOMER_READ, Capability.CUSTOMER_PREPARE, Capability.CUSTOMER_READY,
    Capability.CUSTOMER_FULFILL, Capability.CUSTOMER_CANCEL, Capability.CUSTOMER_RECONCILE, Capability.CUSTOMER_RECOVER,
    Capability.STOREFRONT_EDIT, Capability.STOREFRONT_PUBLISH, Capability.STOREFRONT_PREVIEW,
    Capability.ORDERS_DISCOVER,
    Capability.ORDERS_READ,
    Capability.ORDERS_QUOTE,
    Capability.ORDERS_CREATE,
    Capability.ORDERS_PREPARE,
    Capability.ORDERS_READY,
    Capability.ORDERS_FULFILL,
    Capability.ORDERS_CANCEL,
    Capability.ORDERS_RECONCILE,
    Capability.ORDERS_RECOVER,
    Capability.POS_PERIPHERAL_MANAGE,
    Capability.POS_PERIPHERAL_READ,
    Capability.POS_CAPTURE,
    Capability.POS_PRINT,
    Capability.POS_OUTPUT_RESOLVE,
    Capability.POS_DRAWER,
    Capability.CATALOG_PLU,

    Capability.SET_VARIANT_ACTIVE,
    Capability.POS_REGISTER_ADMIN, Capability.POS_SESSION_OPEN, Capability.POS_SESSION_READ, Capability.POS_SETTLE,
    Capability.POS_CASH_MOVE, Capability.POS_RETURN, Capability.POS_COUNT, Capability.POS_CLOSE,
    Capability.POS_SUPERVISE, Capability.POS_FINANCIAL_HISTORY, Capability.POS_RECOVER, Capability.POS_LEGACY_CONFIRM,
    Capability.POS_DISCOVER, Capability.POS_QUOTE, Capability.POS_CONFIRM, Capability.POS_READ, Capability.POS_HISTORY,
    Capability.CREATE_PRODUCT_WITH_INITIAL_VARIANT, Capability.READ_PRODUCT, Capability.ADD_VARIANT_TO_PRODUCT,
    Capability.RECEIVE_STOCK, Capability.ADJUST_STOCK, Capability.READ_STOCK, Capability.READ_STOCK_MOVEMENTS,
    Capability.READ_STOCK_LOTS, Capability.MANAGE_STOCK_LOCATIONS, Capability.MANAGE_STOCK_LOTS,
    Capability.ALLOCATE_STOCK_LOTS, Capability.TRANSFER_STOCK_LOTS, Capability.CORRECT_STOCK_LOTS,
    Capability.READ_PHYSICAL_INVENTORY, Capability.CREATE_PHYSICAL_COUNT, Capability.RECORD_PHYSICAL_COUNT,
    Capability.REVIEW_PHYSICAL_COUNT, Capability.COMPLETE_PHYSICAL_COUNT, Capability.WRITE_OFF_STOCK,
    Capability.READ_AVAILABILITY, Capability.READ_RESERVATION, Capability.RESERVE_STOCK,
    Capability.RELEASE_RESERVATION, Capability.EXPIRE_RESERVATION, Capability.CONSUME_RESERVATION,
    Capability.CLASSIFY_STOCK, Capability.SET_LOCATION_ELIGIBILITY,
    Capability.CREATE_CATEGORY, Capability.LIST_CATEGORIES,
    Capability.SET_PRODUCT_CATEGORY, Capability.SET_PRODUCT_ACTIVE,
    Capability.SET_VARIANT_PRICE, Capability.READ_VARIANT_PRICE, Capability.READ_VARIANT_PRICE_HISTORY,
    Capability.SET_VARIANT_MEASUREMENT_SPEC, Capability.READ_VARIANT_MEASUREMENT_SPEC,
    Capability.READ_SUPPLIER, Capability.MANAGE_SUPPLIER,
    Capability.READ_PURCHASE_ORDER, Capability.CREATE_PURCHASE_ORDER,
    Capability.EDIT_PURCHASE_ORDER, Capability.CONFIRM_PURCHASE_ORDER,
    Capability.RECEIVE_PURCHASE_ORDER,
)


@require_GET
def csrf_token(request):
    return JsonResponse({"csrf_token": get_token(request)})


@method_decorator(csrf_protect, name="dispatch")
class OperatorLoginView(LoginView):
    http_method_names = ["post", "options"]
    authentication_form = AuthenticationForm
    redirect_authenticated_user = False

    def post(self, request, *args, **kwargs):
        if request.content_type != "application/x-www-form-urlencoded":
            return error_response("unsupported_media_type", 415)
        if set(request.POST) != {"username", "password"} or any(len(request.POST.getlist(key)) != 1 for key in request.POST):
            return error_response("validation_error", 400)
        username, password = request.POST["username"], request.POST["password"]
        if not username.strip() or len(username) > 150 or not password or len(password) > 1024:
            return error_response("invalid_credentials", 401)
        try:
            reserve_login_attempt(username.strip())
            return super().post(request, *args, **kwargs)
        except LoginThrottled as exc:
            security_log.info("login_throttled")
            response = error_response("login_throttled", 429)
            response["Retry-After"] = str(exc.retry_after)
            return response
        except DatabaseError:
            security_log.warning("login_store_unavailable")
            return error_response("unavailable", 503)

    def form_valid(self, form):
        login(self.request, form.get_user())
        deadline = timezone.now() + timedelta(hours=8)
        self.request.session[DEADLINE_KEY] = deadline.isoformat()
        self.request.session.set_expiry(deadline)
        security_log.info("login_succeeded")
        return JsonResponse({"authenticated": True, "csrf_token": get_token(self.request)})

    def form_invalid(self, form):
        security_log.info("login_failed")
        return error_response("invalid_credentials", 401)


@require_GET
def session_status(request):
    if not request.user.is_authenticated:
        return JsonResponse({"authenticated": False, "capabilities": []})
    capabilities = []
    for capability in _SURFACE_CAPABILITIES:
        try:
            require_capability(principal=request.user, capability=capability)
        except (AccessDenied, AuthenticationRequired):
            continue
        capabilities.append(capability.value)
    return JsonResponse({"authenticated": True, "capabilities": capabilities, "actor_id": str(request.user.pk)})


@require_POST
@csrf_protect
def session_logout(request):
    logout(request)
    rotate_token(request)
    security_log.info("logout_succeeded")
    return JsonResponse({}, status=200)
