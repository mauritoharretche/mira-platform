"""Explicit native-session peripheral surface. No generic transport endpoint."""
from rest_framework import serializers
from rest_framework.response import Response
from system.http import OperatorAPIView, StrictSerializer, StrictTextField
from identity.application import require_capability
from identity.contracts import Capability
from catalog.pos_lookup import register_lookup
from .http import CanonicalUUIDField, VersionInput, _uuid, _query, _respond
from . import peripherals as app, labels


class DeviceInput(StrictSerializer):
    operation_id=CanonicalUUIDField()
    register_id=CanonicalUUIDField()
    code=StrictTextField(max_length=40)
    kind=serializers.ChoiceField(choices=['SCANNER','SCALE','PRINTER','DRAWER'])
    resolution_mg=VersionInput()


class ConnectionInput(StrictSerializer):
    operation_id=CanonicalUUIDField()
    expected_version=VersionInput()
    connected=serializers.BooleanField()
    def validate_connected(self,value):
        if type(self.initial_data.get('connected')) is not bool:raise serializers.ValidationError('Boolean required')
        return value


class CaptureData(StrictSerializer):
    net=StrictTextField(max_length=30,trim_whitespace=False)
    unit=serializers.ChoiceField(choices=['G','KG'])
    source=serializers.ChoiceField(choices=['manual','device'])
    measured_at=StrictTextField(max_length=40)
    resolution=StrictTextField(max_length=30,trim_whitespace=False)
    gross=StrictTextField(max_length=30,allow_null=True)
    tare=StrictTextField(max_length=30,allow_null=True)


class CaptureInput(StrictSerializer):
    operation_id=CanonicalUUIDField()
    variant_id=CanonicalUUIDField()
    data=CaptureData()
    device_id=CanonicalUUIDField(required=False,allow_null=True,default=None)
    stable=serializers.BooleanField(required=False,allow_null=True,default=None)
    def validate_stable(self,value):
        if self.initial_data.get('stable') is not None and type(self.initial_data['stable']) is not bool:raise serializers.ValidationError('Explicit boolean required')
        return value


class OutputInput(StrictSerializer):
    operation_id=CanonicalUUIDField()
    device_id=CanonicalUUIDField()
    kind=serializers.ChoiceField(choices=['PRINT','DRAWER'])
    scenario=serializers.ChoiceField(choices=['SUCCESS','FAILED','UNKNOWN'])
    reason=StrictTextField(max_length=255)
    receipt_id=CanonicalUUIDField(required=False,allow_null=True,default=None)
    previous_id=CanonicalUUIDField(required=False,allow_null=True,default=None)
    sale_id=CanonicalUUIDField(required=False,allow_null=True,default=None)


class ResolveInput(StrictSerializer):
    operation_id=CanonicalUUIDField()
    observed=serializers.ChoiceField(choices=['CONFIRMED','FAILED'])
    reason=StrictTextField(max_length=200)


class LookupInput(StrictSerializer):
    operation_id=CanonicalUUIDField()
    variant_id=CanonicalUUIDField()
    namespace=StrictTextField(max_length=12)
    code=StrictTextField(max_length=8)


class LabelInput(StrictSerializer):
    operation_id=CanonicalUUIDField()
    namespace=StrictTextField(max_length=12)
    prefix=StrictTextField(max_length=8)
    plu_digits=serializers.IntegerField(min_value=1,max_value=8)
    measure_digits=serializers.IntegerField(min_value=1,max_value=9)
    decimal_places=serializers.IntegerField(min_value=0,max_value=6)
    unit=serializers.ChoiceField(choices=['G','KG'])
    check_digit=serializers.ChoiceField(choices=['NONE','MOD10'])
    def validate(self,attrs):
        if any(type(self.initial_data.get(k)) is not int for k in ['plu_digits','measure_digits','decimal_places']):raise serializers.ValidationError('Exact integers required')
        return attrs


def data(request,capability,serializer):
    require_capability(principal=request.user,capability=capability);_query(request,set())
    s=serializer(data=request.data);s.is_valid(raise_exception=True);return dict(s.validated_data)


class DevicesView(OperatorAPIView):
    def get(self,request):
        require_capability(principal=request.user,capability=Capability.POS_PERIPHERAL_READ);_query(request,set())
        return _respond(lambda:app.diagnostics(principal=request.user))
    def post(self,request):
        d=data(request,Capability.POS_PERIPHERAL_MANAGE,DeviceInput)
        return _respond(lambda:app.configure(principal=request.user,**d))


class DeviceConnectionView(OperatorAPIView):
    def post(self,request,device_id):
        d=data(request,Capability.POS_PERIPHERAL_MANAGE,ConnectionInput)
        return _respond(lambda:app.connection(principal=request.user,device_id=_uuid(device_id),**d))


class CaptureView(OperatorAPIView):
    def post(self,request):
        d=data(request,Capability.POS_CAPTURE,CaptureInput)
        return _respond(lambda:app.capture(principal=request.user,**d))


class ReceiptView(OperatorAPIView):
    def get(self,request,sale_id):
        require_capability(principal=request.user,capability=Capability.POS_PRINT);_query(request,set())
        return _respond(lambda:app.receipt(principal=request.user,sale_id=_uuid(sale_id)))
    def post(self,request,sale_id):
        require_capability(principal=request.user,capability=Capability.POS_PRINT);_query(request,set())
        if request.data!={'action':'prepare'}:raise serializers.ValidationError('Explicit receipt preparation required')
        return _respond(lambda:app.receipt(principal=request.user,sale_id=_uuid(sale_id),prepare=True))


class OutputView(OperatorAPIView):
    def get(self,request):
        require_capability(principal=request.user,capability=Capability.POS_PERIPHERAL_READ);q=_query(request,{'device_id','receipt_id','after'})
        return _respond(lambda:app.output_history(principal=request.user,**{k:_uuid(v) for k,v in q.items()}))
    def post(self,request):
        # Authorize both possible actions before examining the command body.
        # A permitted PRINT caller still receives an independent DRAWER denial.
        try:require_capability(principal=request.user,capability=Capability.POS_PRINT)
        except PermissionError:require_capability(principal=request.user,capability=Capability.POS_DRAWER)
        kind=request.data.get('kind') if isinstance(request.data,dict) else None
        d=data(request,Capability.POS_PRINT if kind=='PRINT' else Capability.POS_DRAWER,OutputInput)
        return _respond(lambda:app.submit_output(principal=request.user,**d))


class ResolveOutputView(OperatorAPIView):
    def post(self,request,job_id):
        d=data(request,Capability.POS_OUTPUT_RESOLVE,ResolveInput)
        return _respond(lambda:app.resolve_output(principal=request.user,job_id=_uuid(job_id),**d))


class PeripheralOperationView(OperatorAPIView):
    def get(self,request,operation_id):
        require_capability(principal=request.user,capability=Capability.POS_PERIPHERAL_READ);_query(request,set())
        return _respond(lambda:app.operation(principal=request.user,operation_id=_uuid(operation_id)))


class PosLookupView(OperatorAPIView):
    def post(self,request):
        d=data(request,Capability.CATALOG_PLU,LookupInput)
        from inventory.pos_safety import require_test_sale_context
        require_test_sale_context()
        return _respond(lambda:register_lookup(principal=request.user,**d))


class LabelProfilesView(OperatorAPIView):
    def post(self,request):
        d=data(request,Capability.POS_PERIPHERAL_MANAGE,LabelInput)
        return _respond(lambda:labels.configure_label(principal=request.user,**d))


class ScanView(OperatorAPIView):
    def get(self,request):
        require_capability(principal=request.user,capability=Capability.POS_DISCOVER);q=_query(request,{'code'})
        return _respond(lambda:labels.scan(principal=request.user,code=q.get('code','')))
