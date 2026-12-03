"""Explicit versioned operator Orders adapters; authorize before payload/existence."""
import hashlib
import json
from uuid import UUID

from rest_framework.response import Response

from catalog.application import CatalogValidationError, VariantNotFoundError
from identity.application import require_capability
from identity.contracts import AccessDenied, AuthenticationRequired, Capability
from inventory.contracts import InventoryValidationError, InventoryVariantNotFoundError, StockConflictError
from system.http import OperatorAPIView, error_response

from . import application
from .contracts import OrderAction, OrderConflictError, OrderNotFoundError, OrderValidationError
from .safety import require_orders_test_context
from .validation import normalize, uuid, positive


def _authorize(request, capability):
    require_orders_test_context()
    return require_capability(principal=request.user, capability=capability)


def _errors(function):
    try:
        return function()
    except (AccessDenied, AuthenticationRequired):
        return error_response('access_denied', 403)
    except (OrderNotFoundError, VariantNotFoundError, InventoryVariantNotFoundError):
        return error_response('orders_not_found', 404)
    except (OrderConflictError, StockConflictError):
        return error_response('orders_conflict', 409)
    except (OrderValidationError, CatalogValidationError, InventoryValidationError, ValueError, TypeError):
        return error_response('validation_error', 400)


def _query(request, allowed):
    if set(request.query_params) - set(allowed) or any(len(request.query_params.getlist(k)) != 1 for k in request.query_params):
        raise OrderValidationError('Unknown or repeated query parameter')


def _write(request, action, order_id=None):
    actor = _authorize(request, application.CAPABILITIES[action])
    data = request.data
    if not isinstance(data, dict) or set(data) != {'operation_id', 'payload'}:
        raise OrderValidationError('Explicit operation and payload required')
    operation_id = uuid(data['operation_id'])
    payload = data['payload']
    if order_id is not None and (not isinstance(payload, dict) or payload.get('order_id') != str(uuid(order_id))):
        raise OrderValidationError('Route and order identity must agree')
    normalized = normalize(action, payload)
    fingerprint = hashlib.sha256(json.dumps({'actor_id': actor.actor_id, 'action': action.value, 'payload': normalized}, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    try:
        return Response(application.execute(principal=request.user, action=action, operation_id=operation_id, payload=normalized))
    except (OrderConflictError, StockConflictError, OrderValidationError, CatalogValidationError, InventoryValidationError,
            OrderNotFoundError, VariantNotFoundError, InventoryVariantNotFoundError) as error:
        # The atomic application command has exited and rolled back. Explicitly
        # bind a known rejection to this request; unknown failures never use it.
        code, status = ('orders_conflict', 409) if isinstance(error, (OrderConflictError, StockConflictError)) else ('orders_not_found', 404) if isinstance(error, (OrderNotFoundError, VariantNotFoundError, InventoryVariantNotFoundError)) else ('validation_error', 400)
        return Response({'error': {'code': code}, 'rejection': {'operation_id': str(operation_id), 'actor_id': actor.actor_id,
            'action': action.value, 'request_sha256': fingerprint, 'request': normalized, 'status': 'REJECTED'}}, status=status)


class DiscoverView(OperatorAPIView):
    def get(self, request):
        def read():
            _authorize(request, Capability.ORDERS_DISCOVER); _query(request, ('search', 'after'))
            return Response(application.discover(principal=request.user, search=request.query_params.get('search', ''),
                after=uuid(request.query_params['after']) if 'after' in request.query_params else None))
        return _errors(read)


class QuotesView(OperatorAPIView):
    def post(self, request):
        return _errors(lambda: _write(request, OrderAction.QUOTE))


class QuoteView(OperatorAPIView):
    def get(self, request, quote_id):
        def read():
            _authorize(request, Capability.ORDERS_QUOTE); _query(request, ())
            return Response(application.read_quote(principal=request.user, quote_id=uuid(quote_id)))
        return _errors(read)


class OrdersView(OperatorAPIView):
    def post(self, request):
        return _errors(lambda: _write(request, OrderAction.CREATE))

    def get(self, request):
        def read():
            _authorize(request, Capability.ORDERS_READ); _query(request, ('search', 'state', 'after'))
            return Response(application.list_orders(principal=request.user, search=request.query_params.get('search', ''),
                state=request.query_params.get('state', ''), after=uuid(request.query_params['after']) if 'after' in request.query_params else None))
        return _errors(read)


class OrderView(OperatorAPIView):
    def get(self, request, order_id):
        def read():
            _authorize(request, Capability.ORDERS_READ); _query(request, ('before_version',))
            return Response(application.read_order(principal=request.user, order_id=uuid(order_id),
                before_version=positive(request.query_params['before_version']) if 'before_version' in request.query_params else None))
        return _errors(read)


class TransitionView(OperatorAPIView):
    action = None

    def post(self, request, order_id):
        return _errors(lambda: _write(request, self.action, order_id))


class PrepareView(TransitionView):
    action = OrderAction.PREPARE


class ReadyView(TransitionView):
    action = OrderAction.READY


class FulfillView(TransitionView):
    action = OrderAction.FULFILL


class CancelView(TransitionView):
    action = OrderAction.CANCEL


class ReconcileView(TransitionView):
    action = OrderAction.RECONCILE


class OperationView(OperatorAPIView):
    def get(self, request, operation_id):
        def read():
            _authorize(request, Capability.ORDERS_RECOVER); _query(request, ())
            return Response(application.lookup_operation(principal=request.user, operation_id=uuid(operation_id)))
        return _errors(read)
