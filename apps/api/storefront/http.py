"""Separate guest cookies and native Django CSRF; no operator session borrowing."""
from urllib.parse import urlsplit
from ipaddress import ip_address

from django.conf import settings
from django.http import HttpRequest
from django.middleware.csrf import CsrfViewMiddleware, get_token
from rest_framework.views import APIView
from rest_framework.parsers import JSONParser
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied

from catalog import storefront as catalog
from catalog.application import CatalogValidationError, VariantNotFoundError
from identity import guests
from identity.application import require_capability
from identity.contracts import AccessDenied, AuthenticationRequired, Capability
from identity.guest_safety import require_storefront_context
from inventory.contracts import InventoryValidationError, StockConflictError
from orders import customer
from orders.contracts import OrderAction, OrderConflictError, OrderNotFoundError, OrderValidationError
from orders.validation import uuid
from system.http import OperatorAPIView, error_response
from . import application
from payments import checkout_contracts as checkout_context, guest_checkout
from payments.contracts import PaymentConflictError, PaymentValidationError

COOKIE = 'mira_storefront_guest'
CSRF_COOKIE = 'mira_storefront_csrf'
COOKIE_PATH = '/api/v1/storefront/'


def _csrf_request(request):
    original = request._request
    clone = HttpRequest()
    clone.method, clone.path, clone.path_info = original.method, original.path, original.path_info
    clone.META = {key: value for key, value in original.META.items() if not key.startswith('CSRF_')}
    clone.COOKIES = {settings.CSRF_COOKIE_NAME: original.COOKIES[CSRF_COOKIE]} if CSRF_COOKIE in original.COOKIES else {}
    clone._body = original.body
    clone._get_scheme = original._get_scheme
    middleware = CsrfViewMiddleware(lambda _: None)
    middleware.process_request(clone)
    return clone, middleware


def _cookie(response, name, value, *, age):
    response.set_cookie(name, value, max_age=age, path=COOKIE_PATH, httponly=True,
        secure=settings.SESSION_COOKIE_SECURE, samesite='Lax')


def _principal(request):
    return guests.GuestCredential(request.COOKIES.get(COOKIE, ''))


def _query(request, allowed=()):
    if set(request.query_params)-set(allowed) or any(len(request.query_params.getlist(k)) != 1 for k in request.query_params):
        raise OrderValidationError('Unknown or repeated query parameter')


def _envelope(request):
    data = request.data
    if not isinstance(data, dict) or set(data) != {'operation_id', 'payload'}:
        raise OrderValidationError('Exact operation envelope required')
    return uuid(data['operation_id']), data['payload']


class GuestAPIView(APIView):
    authentication_classes = []
    permission_classes = []
    parser_classes = [JSONParser]
    http_method_names = ['get', 'post', 'options']

    def initial(self, request, *args, **kwargs):
        require_storefront_context()
        request.get_host()
        origin = urlsplit(settings.STOREFRONT_PUBLIC_ORIGIN)
        if origin.scheme not in {'http', 'https'} or origin.hostname not in {'localhost', '127.0.0.1', '::1'} or origin.username or origin.password or origin.path not in {'', '/'} or origin.query or origin.fragment or not ip_address(request.META.get('REMOTE_ADDR', '')).is_loopback:
            raise PermissionDenied('Isolated loopback surface required')
        if len(request.body) > 16 * 1024:
            raise PermissionDenied('Bounded request required')
        if request.method not in ('GET', 'HEAD', 'OPTIONS'):
            if request.content_type != 'application/json' or request.META.get('HTTP_ORIGIN') != settings.STOREFRONT_PUBLIC_ORIGIN.rstrip('/'):
                raise PermissionDenied('Same-origin JSON required')
            clone, middleware = _csrf_request(request)
            if middleware.process_view(clone, lambda _: None, (), {}) is not None:
                raise PermissionDenied('Guest CSRF required')
        if request.method == 'GET':
            guests.reserve_surface_read(surface='catalog' if request.path.rsplit('/', 1)[-1] in {'catalog', 'categories', 'estimate'} or '/products/' in request.path else 'session')
        super().initial(request, *args, **kwargs)

    def handle_exception(self, error):
        if isinstance(error, guests.GuestLimited): return error_response('limited', 429)
        if isinstance(error, (AccessDenied, AuthenticationRequired, PermissionDenied)): return error_response('access_denied', 403)
        if isinstance(error, (VariantNotFoundError, OrderNotFoundError)): return error_response('not_found', 404)
        if isinstance(error, (OrderConflictError, StockConflictError, PaymentConflictError)): return error_response('conflict', 409)
        if isinstance(error, (CatalogValidationError, OrderValidationError, InventoryValidationError, PaymentValidationError, ValueError, TypeError)):
            return error_response('validation_error', 400)
        return super().handle_exception(error)


class CsrfView(GuestAPIView):
    def get(self, request):
        _query(request)
        clone, _ = _csrf_request(request)
        token = get_token(clone)
        response = Response({'csrf_token': token})
        _cookie(response, CSRF_COOKIE, clone.META['CSRF_COOKIE'], age=3600)
        return response


class SessionView(GuestAPIView):
    def get(self, request):
        _query(request)
        owner = guests.guest_owner(principal=_principal(request))
        return Response({'owner_id': str(owner.pk), 'expires_at': owner.expires_at.isoformat(), 'channel': customer.CHANNEL, 'provider_checkout_enabled': settings.STOREFRONT_PROVIDER_CHECKOUT_ENABLED is True})

    def post(self, request):
        _query(request)
        if request.data != {}: raise OrderValidationError('Empty session request required')
        credential, owner = guests.create_guest(source=request.META['REMOTE_ADDR'])
        response = Response({'owner_id': str(owner.pk), 'expires_at': owner.expires_at.isoformat(), 'channel': customer.CHANNEL, 'provider_checkout_enabled': settings.STOREFRONT_PROVIDER_CHECKOUT_ENABLED is True})
        _cookie(response, COOKIE, credential.token, age=guests.GUEST_SECONDS)
        return response


class RotateView(GuestAPIView):
    def post(self, request):
        _query(request)
        if request.data != {}: raise OrderValidationError('Empty rotation request required')
        credential, owner = guests.rotate_guest(principal=_principal(request))
        response = Response({'owner_id': str(owner.pk), 'expires_at': owner.expires_at.isoformat(), 'channel': customer.CHANNEL, 'provider_checkout_enabled': settings.STOREFRONT_PROVIDER_CHECKOUT_ENABLED is True})
        _cookie(response, COOKIE, credential.token, age=max(1, int((owner.expires_at-guests.timezone.now()).total_seconds())))
        return response


class LogoutView(GuestAPIView):
    def post(self, request):
        _query(request)
        if request.data != {}: raise OrderValidationError('Empty invalidation request required')
        guests.invalidate_guest(principal=_principal(request))
        response = Response({'invalidated': True})
        response.delete_cookie(COOKIE, path=COOKIE_PATH, samesite='Lax')
        return response


class CatalogView(GuestAPIView):
    def get(self, request):
        _query(request, ('query', 'category', 'unit', 'sort', 'after', 'featured'))
        values = dict(request.query_params.items())
        if 'featured' in values:
            if values['featured'] not in ('true', 'false'): raise OrderValidationError('Explicit featured filter required')
            values['featured'] = values['featured'] == 'true'
        return Response(application.browse(**values))


class CategoriesView(GuestAPIView):
    def get(self, request):
        _query(request)
        return Response({'items': catalog.categories()})


class ProductView(GuestAPIView):
    def get(self, request, slug):
        _query(request)
        return Response(application.detail(slug=slug))


class EstimateView(GuestAPIView):
    def get(self, request):
        _query(request, ('variant_id', 'quantity', 'unit'))
        if set(request.query_params) != {'variant_id', 'quantity', 'unit'}: raise OrderValidationError('Exact estimate query required')
        return Response(application.estimate(**dict(request.query_params.items())))


class QuotesView(GuestAPIView):
    def post(self, request):
        require_capability(principal=_principal(request), capability=Capability.WEB_QUOTE)
        _query(request); operation, payload = _envelope(request)
        return Response(customer.execute(principal=_principal(request), action=OrderAction.QUOTE, operation_id=operation, payload=payload))


class QuoteView(GuestAPIView):
    def get(self, request, quote_id):
        require_capability(principal=_principal(request), capability=Capability.WEB_QUOTE); _query(request)
        return Response(customer.read_quote(principal=_principal(request), quote_id=uuid(quote_id)))


class OrdersView(GuestAPIView):
    def get(self, request):
        require_capability(principal=_principal(request), capability=Capability.WEB_READ); _query(request)
        return Response(customer.list_orders(principal=_principal(request)))

    def post(self, request):
        require_capability(principal=_principal(request), capability=Capability.WEB_CREATE)
        _query(request); operation, payload = _envelope(request)
        return Response(customer.execute(principal=_principal(request), action=OrderAction.CREATE, operation_id=operation, payload=payload))


class OrderView(GuestAPIView):
    def get(self, request, order_id):
        require_capability(principal=_principal(request), capability=Capability.WEB_READ)
        _query(request, ('before_version',))
        from orders.validation import positive
        return Response(customer.read_order(principal=_principal(request), order_id=uuid(order_id),
            before_version=positive(request.query_params['before_version']) if 'before_version' in request.query_params else None))


class OperationView(GuestAPIView):
    def get(self, request, operation_id):
        require_capability(principal=_principal(request), capability=Capability.WEB_RECOVER); _query(request)
        return Response(customer.lookup_operation(principal=_principal(request), operation_id=uuid(operation_id)))


class PublicationView(OperatorAPIView):
    def get(self, request, product_id):
        require_capability(principal=request.user, capability=Capability.STOREFRONT_PREVIEW)
        _query(request)
        return Response(catalog.preview_publication(principal=request.user, product_id=uuid(product_id)))

    def post(self, request, product_id):
        require_capability(principal=request.user, capability=Capability.STOREFRONT_EDIT)
        _query(request)
        data = request.data
        if isinstance(data, dict) and data.get('published') is True:
            require_capability(principal=request.user, capability=Capability.STOREFRONT_PUBLISH)
        required = {'expected_version', 'title', 'description', 'published', 'featured', 'content'}
        if not isinstance(data, dict) or set(data) != required: raise OrderValidationError('Exact publication fields required')
        from orders.validation import positive
        version = None if data['expected_version'] is None else positive(data['expected_version'])
        return Response(catalog.save_publication(principal=request.user, product_id=uuid(product_id), **{**data, 'expected_version': version}))

    def handle_exception(self, error):
        if isinstance(error, catalog.PublicationConflictError): return error_response('publication_conflict', 409)
        if isinstance(error, (OrderValidationError, CatalogValidationError, ValueError, TypeError)): return error_response('validation_error', 400)
        if isinstance(error, VariantNotFoundError): return error_response('not_found', 404)
        return super().handle_exception(error)


class CustomerOrdersView(OperatorAPIView):
    action = None

    def get(self, request, order_id=None, operation_id=None):
        capability = Capability.CUSTOMER_RECOVER if operation_id else Capability.CUSTOMER_READ
        require_capability(principal=request.user, capability=capability); _query(request)
        if operation_id: return Response(customer.lookup_operation(principal=request.user, operation_id=uuid(operation_id)))
        if order_id: return Response(customer.read_order(principal=request.user, order_id=uuid(order_id)))
        return Response(customer.list_orders(principal=request.user))

    def post(self, request, order_id):
        capability = customer.STAFF_ACTIONS.get(self.action)
        if capability is None: raise AccessDenied('Explicit staff action required')
        require_capability(principal=request.user, capability=capability)
        _query(request); operation, payload = _envelope(request)
        if not isinstance(payload, dict) or payload.get('order_id') != str(uuid(order_id)): raise OrderValidationError('Route identity mismatch')
        return Response(customer.execute(principal=request.user, action=self.action, operation_id=operation, payload=payload))

    def handle_exception(self, error):
        if isinstance(error, OrderNotFoundError): return error_response('not_found', 404)
        if isinstance(error, (OrderValidationError, ValueError, TypeError)): return error_response('validation_error', 400)
        if isinstance(error, OrderConflictError): return error_response('conflict', 409)
        return super().handle_exception(error)


class GuestPaymentView(GuestAPIView):
    """Payment selection, amount and result never come from the guest."""
    def post(self, request, order_id):
        from payments.contracts import PaymentConflictError, PaymentNotFoundError
        from payments.storefront import pay
        principal = _principal(request)
        require_capability(principal=principal, capability=Capability.WEB_PAY)
        _query(request)
        operation_id, data = _envelope(request)
        if (not isinstance(data, dict) or set(data) != {'action', 'expected_version'}
                or data['action'] not in ('pay', 'recover')):
            raise OrderValidationError('Exact web payment payload required')
        try:
            return Response(pay(principal=principal, order_id=uuid(order_id),
                operation_id=operation_id, expected_version=data['expected_version'],
                recover=data['action'] == 'recover'))
        except PaymentConflictError:
            return error_response('conflict', 409)
        except PaymentNotFoundError:
            return error_response('not_found', 404)


class CheckoutOrdersView(GuestAPIView):
    def post(self, request):
        checkout_context.require_enabled()
        require_capability(principal=_principal(request), capability=Capability.WEB_CREATE)
        _query(request); operation, payload = _envelope(request)
        return Response(customer.execute(principal=_principal(request), action=OrderAction.CREATE,
            operation_id=operation, payload=payload, payment_terms=checkout_context.terms()))


class GuestCheckoutView(GuestAPIView):
    def get(self, request, order_id):
        _query(request)
        return Response(guest_checkout.projection(principal=_principal(request), order_id=uuid(order_id)))

    def post(self, request, order_id):
        _query(request); operation, payload = _envelope(request)
        expected = checkout_context.request_version(payload)
        return Response(guest_checkout.start(principal=_principal(request), order_id=uuid(order_id),
            operation_id=operation, expected_version=expected))


class CheckoutOperationView(GuestAPIView):
    def get(self, request, operation_id):
        _query(request)
        return Response(guest_checkout.recover(principal=_principal(request), operation_id=uuid(operation_id)))
