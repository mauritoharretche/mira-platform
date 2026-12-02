"""Strict versioned POS adapters; authorize before parsing or revealing existence."""
from datetime import datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID

from rest_framework import serializers
from rest_framework.response import Response

from catalog.application import CatalogValidationError, VariantNotFoundError
from .peripheral_contracts import CapturedMeasurement
from catalog.contracts import MeasurementUnit
from identity.application import require_capability
from identity.contracts import Capability
from inventory.contracts import InventoryValidationError, StockConflictError
from system.http import OperatorAPIView, StrictSerializer, StrictTextField, error_response
from . import application
from .contracts import CartLine, PosConflictError, PosNotFoundError, PosValidationError


def _uuid(value):
    try:
        result=UUID(value)
        if str(result)!=value.lower():raise ValueError
        return result
    except (ValueError,TypeError,AttributeError):raise serializers.ValidationError("UUID required") from None


def _query(request, allowed):
    if set(request.query_params)-set(allowed) or any(len(request.query_params.getlist(k))!=1 for k in request.query_params):
        raise serializers.ValidationError("Unexpected or duplicate query parameter")
    return dict(request.query_params.items())


def _respond(call):
    try:return Response(call())
    except (PosConflictError,StockConflictError):return error_response("pos_conflict",409)
    except (PosNotFoundError,VariantNotFoundError):return error_response("not_found",404)
    except (PosValidationError,CatalogValidationError,InventoryValidationError,ValueError,InvalidOperation):return error_response("validation_error",400)


class CanonicalUUIDField(serializers.UUIDField):
    def to_internal_value(self, data):
        return _uuid(data)


class MeasurementInput(StrictSerializer):
    capture_id=CanonicalUUIDField(required=False,allow_null=True,default=None)
    net=StrictTextField(max_length=30)
    unit=serializers.ChoiceField(choices=["G","KG"])
    source=serializers.ChoiceField(choices=["manual","device"])
    measured_at=StrictTextField(max_length=40)
    resolution=StrictTextField(max_length=30)
    gross=StrictTextField(max_length=30,allow_null=True,required=False,default=None)
    tare=StrictTextField(max_length=30,allow_null=True,required=False,default=None)

    def validate(self, attrs):
        import re
        for k in ("net","resolution","gross","tare"):
            v=attrs[k]
            if v is not None and not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.[0-9]+)?",v):raise serializers.ValidationError("Canonical exact decimal required")
        try:
            m=CapturedMeasurement(capture_id=attrs["capture_id"],net=Decimal(attrs['net']),unit=MeasurementUnit(attrs['unit']),source=attrs['source'],
                measured_at=datetime.fromisoformat(attrs['measured_at']),resolution=Decimal(attrs['resolution']),
                gross=Decimal(attrs['gross']) if attrs['gross'] is not None else None,tare=Decimal(attrs['tare']) if attrs['tare'] is not None else None).validate()
        except (ValueError,InvalidOperation):raise serializers.ValidationError("Invalid explicit manual measurement") from None
        return m


class LineInput(StrictSerializer):
    variant_id=CanonicalUUIDField()
    quantity=StrictTextField(max_length=30,trim_whitespace=False)
    unit=serializers.ChoiceField(choices=["EACH","G","KG"])
    measurement=MeasurementInput(required=False,allow_null=True,default=None)


class QuoteInput(StrictSerializer):
    lines=LineInput(many=True,allow_empty=False,max_length=30)


class ConfirmInput(StrictSerializer):
    operation_id=CanonicalUUIDField()
    quote_id=CanonicalUUIDField()


class DiscoveryView(OperatorAPIView):
    def get(self,request):
        require_capability(principal=request.user,capability=Capability.POS_DISCOVER)
        q=_query(request,{"search","after","category_id"})
        return _respond(lambda:application.discover(principal=request.user,search=q.get('search',''),after=_uuid(q['after']) if q.get('after') else None,category_id=_uuid(q['category_id']) if q.get('category_id') else None))


class QuotesView(OperatorAPIView):
    def post(self,request):
        require_capability(principal=request.user,capability=Capability.POS_QUOTE)
        data=QuoteInput(data=request.data);data.is_valid(raise_exception=True)
        lines=tuple(CartLine(variant_id=l['variant_id'],quantity=l['quantity'],unit=MeasurementUnit(l['unit']),measurement=l['measurement']) for l in data.validated_data['lines'])
        return _respond(lambda:{"quote":application.quote_sale(principal=request.user,lines=lines)})


class QuoteView(OperatorAPIView):
    def get(self,request,quote_id):
        require_capability(principal=request.user,capability=Capability.POS_QUOTE)
        _query(request,set())
        return _respond(lambda:{"quote":application.read_quote(principal=request.user,quote_id=_uuid(quote_id))})

    def post(self,request,quote_id):
        require_capability(principal=request.user,capability=Capability.POS_QUOTE)
        if request.data!={"action":"cancel"}:raise serializers.ValidationError("Explicit cancel action required")
        return _respond(lambda:{"quote":application.cancel_quote(principal=request.user,quote_id=_uuid(quote_id))})


class SalesView(OperatorAPIView):
    def get(self,request):
        require_capability(principal=request.user,capability=Capability.POS_HISTORY)
        q=_query(request,{"after","actor_id","on_date","sale_id"})
        for k in ('after','sale_id'):
            if q.get(k):q[k]=_uuid(q[k])
        return _respond(lambda:application.history(principal=request.user,**q))

    def post(self,request):
        require_capability(principal=request.user,capability=Capability.POS_CONFIRM)
        require_capability(principal=request.user,capability=Capability.POS_LEGACY_CONFIRM)
        data=ConfirmInput(data=request.data);data.is_valid(raise_exception=True)
        return _respond(lambda:{"sale":application.confirm_sale(principal=request.user,**data.validated_data)})


class SaleView(OperatorAPIView):
    def get(self,request,sale_id):
        require_capability(principal=request.user,capability=Capability.POS_READ)
        _query(request,set())
        return _respond(lambda:{"sale":application.read_sale(principal=request.user,sale_id=_uuid(sale_id))})


class OperationView(OperatorAPIView):
    def get(self,request,operation_id):
        require_capability(principal=request.user,capability=Capability.POS_CONFIRM)
        _query(request,set())
        return _respond(lambda:{"sale":application.lookup_operation(principal=request.user,operation_id=_uuid(operation_id))})


# POS-02: explicit independent capabilities; all writes remain one HTTP command.
from . import financial, returns as return_application  # noqa: E402
from .financial_contracts import Tender, ReturnedLine, Refund  # noqa: E402
from inventory.quantities import parse_quantity  # noqa: E402
from inventory import sale_returns  # noqa: E402


class VersionInput(StrictTextField):
    def __init__(self,**kwargs):
        super().__init__(trim_whitespace=False,**kwargs)

    def to_internal_value(self, value):
        import re
        value=super().to_internal_value(value)
        if not re.fullmatch(r'[1-9][0-9]{0,18}',value) or int(value)>2**63-1:raise serializers.ValidationError('Bounded canonical version required')
        return int(value)


class RegisterInput(StrictSerializer):
    operation_id=CanonicalUUIDField()
    code=StrictTextField(max_length=40)
    name=StrictTextField(max_length=120)
    assigned_actor_id=StrictTextField(max_length=19)
    active=serializers.BooleanField()
    register_id=CanonicalUUIDField(allow_null=True,required=False,default=None)
    expected_version=VersionInput(allow_null=True,required=False,default=None)

    def validate_active(self,value):
        if type(self.initial_data.get('active')) is not bool:raise serializers.ValidationError('Explicit boolean required')
        return value


class OpenSessionInput(StrictSerializer):
    operation_id=CanonicalUUIDField()
    register_id=CanonicalUUIDField()
    opening_ars=StrictTextField(max_length=15,trim_whitespace=False)


class TenderInput(StrictSerializer):
    kind=serializers.ChoiceField(choices=['CASH','CARD','TRANSFER','QR'])
    applied_ars=StrictTextField(max_length=15,trim_whitespace=False)
    received_ars=StrictTextField(max_length=15,trim_whitespace=False)


class SettlementInput(StrictSerializer):
    operation_id=CanonicalUUIDField()
    session_id=CanonicalUUIDField()
    quote_id=CanonicalUUIDField()
    tenders=TenderInput(many=True,allow_empty=False,max_length=4)


class CashMoveInput(StrictSerializer):
    operation_id=CanonicalUUIDField()
    kind=serializers.ChoiceField(choices=['DEPOSIT','WITHDRAWAL'])
    amount_ars=StrictTextField(max_length=15,trim_whitespace=False)
    reason=StrictTextField(max_length=255)
    expected_version=VersionInput()


class CashCountInput(StrictSerializer):
    operation_id=CanonicalUUIDField()
    counted_ars=StrictTextField(max_length=15,trim_whitespace=False)
    expected_version=VersionInput()


class CloseSessionInput(StrictSerializer):
    operation_id=CanonicalUUIDField()
    count_id=CanonicalUUIDField()
    expected_version=VersionInput()
    reason=StrictTextField(max_length=255,allow_blank=True,trim_whitespace=False)


class ReturnedLineInput(StrictSerializer):
    line_id=CanonicalUUIDField()
    quantity=StrictTextField(max_length=30,trim_whitespace=False)
    unit=serializers.ChoiceField(choices=['EACH','G'])
    disposition=serializers.ChoiceField(choices=['NONE','PENDING_INSPECTION','UNSUITABLE'])
    location_id=CanonicalUUIDField(allow_null=True)


class RefundInput(StrictSerializer):
    tender_id=CanonicalUUIDField()
    amount_ars=StrictTextField(max_length=15,trim_whitespace=False)


class ReturnInput(StrictSerializer):
    operation_id=CanonicalUUIDField()
    session_id=CanonicalUUIDField()
    sale_id=CanonicalUUIDField()
    expected_return_state=StrictTextField(max_length=64,trim_whitespace=False)
    lines=ReturnedLineInput(many=True,allow_empty=False,max_length=30)
    refunds=RefundInput(many=True,allow_empty=True,max_length=4)
    reason=StrictTextField(max_length=255)


def _financial_data(request,capability,serializer):
    require_capability(principal=request.user,capability=capability)
    _query(request,set())
    data=serializer(data=request.data);data.is_valid(raise_exception=True)
    return dict(data.validated_data)


class RegistersView(OperatorAPIView):
    def get(self,request):
        require_capability(principal=request.user,capability=Capability.POS_SESSION_READ);_query(request,set())
        return _respond(lambda:financial.list_registers(principal=request.user))

    def post(self,request):
        data=_financial_data(request,Capability.POS_REGISTER_ADMIN,RegisterInput)
        return _respond(lambda:financial.save_register(principal=request.user,**data))


class CashSessionsView(OperatorAPIView):
    def get(self,request):
        require_capability(principal=request.user,capability=Capability.POS_SESSION_READ);_query(request,set())
        return _respond(lambda:financial.list_sessions(principal=request.user))

    def post(self,request):
        data=_financial_data(request,Capability.POS_SESSION_OPEN,OpenSessionInput)
        return _respond(lambda:financial.open_session(principal=request.user,**data))


class CashSessionView(OperatorAPIView):
    def get(self,request,session_id):
        require_capability(principal=request.user,capability=Capability.POS_SESSION_READ);_query(request,set())
        return _respond(lambda:financial.read_session(principal=request.user,session_id=_uuid(session_id)))


class CashMovementsView(OperatorAPIView):
    def post(self,request,session_id):
        data=_financial_data(request,Capability.POS_CASH_MOVE,CashMoveInput)
        return _respond(lambda:financial.move_cash(principal=request.user,session_id=_uuid(session_id),**data))


class CashCountsView(OperatorAPIView):
    def post(self,request,session_id):
        data=_financial_data(request,Capability.POS_COUNT,CashCountInput)
        return _respond(lambda:financial.count_cash(principal=request.user,session_id=_uuid(session_id),**data))


class CashCloseView(OperatorAPIView):
    def post(self,request,session_id):
        data=_financial_data(request,Capability.POS_CLOSE,CloseSessionInput)
        return _respond(lambda:financial.close_session(principal=request.user,session_id=_uuid(session_id),**data))


class SettlementsView(OperatorAPIView):
    def post(self,request):
        data=_financial_data(request,Capability.POS_SETTLE,SettlementInput)
        data['tenders']=tuple(Tender(**r) for r in data['tenders'])
        return _respond(lambda:financial.settle_sale(principal=request.user,**data))


class ReturnsView(OperatorAPIView):
    def post(self,request):
        data=_financial_data(request,Capability.POS_RETURN,ReturnInput)
        def call():
            lines=tuple(ReturnedLine(line_id=l['line_id'],quantity_base=parse_quantity(l['quantity'],l['unit'],positive=True),unit=l['unit'],disposition=l['disposition'],location_id=l['location_id']) for l in data.pop('lines'))
            refunds=tuple(Refund(**r) for r in data.pop('refunds'))
            return return_application.return_sale(principal=request.user,lines=lines,refunds=refunds,**data)
        return _respond(call)


class FinancialOperationView(OperatorAPIView):
    def get(self,request,operation_id):
        require_capability(principal=request.user,capability=Capability.POS_RECOVER);_query(request,set())
        return _respond(lambda:financial.lookup_financial_operation(principal=request.user,operation_id=_uuid(operation_id)))


class SaleFinancialsView(OperatorAPIView):
    def get(self,request,sale_id):
        require_capability(principal=request.user,capability=Capability.POS_FINANCIAL_HISTORY);_query(request,set())
        return _respond(lambda:financial.sale_financials(principal=request.user,sale_id=_uuid(sale_id)))


class ReturnLocationsView(OperatorAPIView):
    def get(self,request):
        require_capability(principal=request.user,capability=Capability.POS_RETURN);_query(request,set())
        return _respond(lambda:sale_returns.list_return_locations(principal=request.user))


class ReturnPreviewInput(StrictSerializer):
    lines=ReturnedLineInput(many=True,allow_empty=False,max_length=30)


class ReturnPreviewView(OperatorAPIView):
    def post(self,request,sale_id):
        data=_financial_data(request,Capability.POS_RETURN,ReturnPreviewInput)
        return _respond(lambda:return_application.preview_return(principal=request.user,sale_id=_uuid(sale_id),
            lines=tuple(ReturnedLine(line_id=l['line_id'],quantity_base=parse_quantity(l['quantity'],l['unit'],positive=True),unit=l['unit'],disposition=l['disposition'],location_id=l['location_id']) for l in data['lines'])))


class FinancialHistoryView(OperatorAPIView):
    def get(self,request):
        require_capability(principal=request.user,capability=Capability.POS_FINANCIAL_HISTORY)
        query=_query(request,{'after'})
        return _respond(lambda:financial.financial_history(principal=request.user,after=_uuid(query['after']) if query.get('after') else None))
