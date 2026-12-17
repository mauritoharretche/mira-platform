"""Staff-only isolated payment surface. There is no public provider webhook."""
from rest_framework.response import Response
from identity.application import require_capability
from identity.contracts import AccessDenied, AuthenticationRequired, Capability
from orders.contracts import OrderConflictError, OrderNotFoundError
from orders.safety import require_orders_test_context
from system.http import OperatorAPIView, error_response
from . import application
from .contracts import PaymentConflictError, PaymentNotFoundError, PaymentValidationError, identifier


def respond(work):
    try:
        return work()
    except (AccessDenied, AuthenticationRequired):
        return error_response("access_denied", 403)
    except (PaymentNotFoundError, OrderNotFoundError):
        return error_response("payment_not_found", 404)
    except (PaymentConflictError, OrderConflictError):
        return error_response("payment_conflict", 409)
    except (PaymentValidationError, ValueError, TypeError):
        return error_response("validation_error", 400)


def authorize(request, capability):
    require_orders_test_context()
    return require_capability(principal=request.user, capability=capability)


class CommandsView(OperatorAPIView):
    def post(self, request):
        def write():
            # A valid action selects its independent capability; no object lookup
            # or payload normalization is performed before that authorization.
            require_orders_test_context()
            data = request.data
            if not isinstance(data, dict) or not isinstance(data.get("action"), str) or data["action"] not in application.CAPABILITIES:
                raise AccessDenied("Explicit authorized payment action required")
            authorize(request, application.CAPABILITIES[data["action"]])
            if set(data) != {"action", "operation_id", "payload"}:
                raise PaymentValidationError("Closed payment command required")
            operation_id = identifier(data["operation_id"])
            try:
                return Response(application.execute(principal=request.user,
                    operation_id=operation_id, action=data["action"], value=data["payload"]))
            except (PaymentConflictError, OrderConflictError):
                rejection = application.rejected_receipt(principal=request.user,
                    operation_id=operation_id, action=data["action"], value=data["payload"])
                return Response({"error": {"code": "payment_conflict"}, "rejection": rejection}, status=409)
        return respond(write)


class OrderPaymentView(OperatorAPIView):
    def get(self, request, order_id):
        def read():
            authorize(request, Capability.PAY_READ)
            if request.query_params:
                raise PaymentValidationError("No query parameters allowed")
            return Response({"intent": application.for_order(principal=request.user, order_id=identifier(order_id))})
        return respond(read)


class OperationView(OperatorAPIView):
    def get(self, request, operation_id):
        def read():
            authorize(request, Capability.PAY_RECOVER)
            if request.query_params:
                raise PaymentValidationError("No query parameters allowed")
            return Response(application.lookup_operation(principal=request.user, operation_id=identifier(operation_id)))
        return respond(read)
