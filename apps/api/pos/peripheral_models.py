import uuid
from django.db import models


class PeripheralDevice(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    register = models.ForeignKey('pos.CashRegister', on_delete=models.PROTECT)
    code = models.CharField(max_length=40, unique=True, db_collation='C')
    kind = models.CharField(max_length=16, db_collation='C')
    provenance = models.CharField(max_length=16, default='SIMULATED')
    connection = models.CharField(max_length=16, default='DISCONNECTED')
    version = models.PositiveBigIntegerField(default=1)
    resolution_mg = models.PositiveBigIntegerField(default=1)
    class Meta:
        permissions = [('manage_peripheral','Can configure simulated peripherals'),('read_peripheral','Can read scoped peripheral diagnostics'),('capture_measurement','Can explicitly capture simulated/manual measurements'),('print_receipt','Can request simulated receipt printing'),('resolve_peripheral','Can resolve own unknown simulated output'),('open_drawer','Can request simulated drawer action')]
        constraints = [models.CheckConstraint(condition=models.Q(kind__in=['SCANNER','SCALE','PRINTER','DRAWER'],provenance='SIMULATED',connection__in=['CONNECTED','DISCONNECTED'],version__gte=1,resolution_mg__gte=1,resolution_mg__lte=1000000),name='pos_simulated_device_shape')]


class MeasurementCapture(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor_id = models.CharField(max_length=128, db_collation='C')
    variant_id = models.UUIDField()
    device = models.ForeignKey(PeripheralDevice, null=True, on_delete=models.PROTECT)
    device_version = models.PositiveBigIntegerField(null=True)
    data = models.JSONField()
    request_sha256 = models.CharField(max_length=64)
    quote = models.ForeignKey('pos.SaleQuote', null=True, on_delete=models.PROTECT)
    consumed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class InternalReceipt(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sale = models.OneToOneField('pos.Sale', on_delete=models.PROTECT)
    snapshot = models.JSONField()
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)


class PeripheralCommand(models.Model):
    id = models.UUIDField(primary_key=True)
    actor_id = models.CharField(max_length=128, db_collation='C')
    action = models.CharField(max_length=32)
    request_sha256 = models.CharField(max_length=64)
    result = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)


class PeripheralJob(models.Model):
    id = models.UUIDField(primary_key=True)
    device = models.ForeignKey(PeripheralDevice, on_delete=models.PROTECT)
    receipt = models.ForeignKey(InternalReceipt, null=True, on_delete=models.PROTECT)
    actor_id = models.CharField(max_length=128, db_collation='C')
    kind = models.CharField(max_length=8)
    state = models.CharField(max_length=16, default='REQUESTED')
    sale_id = models.UUIDField(null=True)
    reason = models.CharField(max_length=255)
    previous = models.ForeignKey('self', null=True, on_delete=models.PROTECT)
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(state__in=['REQUESTED','SUBMITTED','CONFIRMED','FAILED','UNKNOWN'],kind__in=['PRINT','DRAWER']),name='pos_output_job_shape'),models.UniqueConstraint(fields=['previous'],condition=models.Q(previous__isnull=False),name='pos_one_reprint_successor')]


class PeripheralJobEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(PeripheralJob, on_delete=models.PROTECT, related_name='events')
    command_id = models.UUIDField()
    sequence = models.PositiveBigIntegerField(default=1)
    state = models.CharField(max_length=16)
    actor_id = models.CharField(max_length=128)
    evidence = models.CharField(max_length=255, default='SIMULATED; not physical verification')
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['job','sequence'],name='pos_job_event_sequence'),models.UniqueConstraint(fields=['job','command_id','state'],name='pos_job_event_once'),models.CheckConstraint(condition=models.Q(state__in=['REQUESTED','SUBMITTED','CONFIRMED','FAILED','UNKNOWN']),name='pos_job_event_state')]


class VariableLabelProfile(models.Model):
    id = models.UUIDField(primary_key=True)
    namespace = models.CharField(max_length=12, db_collation='C')
    prefix = models.CharField(max_length=8, unique=True, db_collation='C')
    plu_digits = models.PositiveSmallIntegerField()
    measure_digits = models.PositiveSmallIntegerField()
    decimal_places = models.PositiveSmallIntegerField()
    unit = models.CharField(max_length=2)
    check_digit = models.CharField(max_length=8)
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(plu_digits__gte=1,plu_digits__lte=8,measure_digits__gte=1,measure_digits__lte=9,decimal_places__lte=6,unit__in=['G','KG'],check_digit__in=['NONE','MOD10']),name='pos_label_profile_bounds')]
