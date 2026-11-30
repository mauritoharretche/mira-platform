"""POS-owned immutable financial records. No provider/payment credential fields."""
import uuid
from django.db import models

MAX_MONEY = "999999999999.99"


def amount_bounds(field, *, zero=True):
    return models.Q(**{field + ("__gte" if zero else "__gt"): 0, field + "__lte": MAX_MONEY})


class CashRegister(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=40, unique=True, db_collation="C")
    name = models.CharField(max_length=120)
    assigned_actor_id = models.CharField(max_length=128, db_collation="C")
    active = models.BooleanField(default=True)
    version = models.PositiveBigIntegerField(default=1)

    class Meta:
        permissions = [("manage_register", "Can administer isolated registers"),
            ("open_cash_session", "Can open assigned cash sessions"), ("read_cash_session", "Can read assigned cash sessions"),
            ("settle_sale", "Can settle isolated sales"), ("move_cash", "Can record justified cash movements"),
            ("return_sale", "Can record isolated returns and simulated refunds"), ("count_cash", "Can enter blind cash counts"),
            ("close_cash_session", "Can review and close cash sessions"), ("supervise_cash", "Can supervise another operator's session"),
            ("read_financial_history", "Can read financial ledger and histories"),
            ("recover_financial_operation", "Can recover own financial outcomes"),
            ("confirm_legacy_unsettled", "Can run isolated POS-01 compatibility confirmation")]
        constraints = [models.CheckConstraint(condition=models.Q(version__gte=1, version__lte=2**63-1), name="pos_register_version_valid")]


class CashSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    register = models.ForeignKey(CashRegister, on_delete=models.PROTECT, related_name="sessions")
    operation_id = models.UUIDField(unique=True)
    responsible_actor_id = models.CharField(max_length=128, db_collation="C")
    opening_ars = models.DecimalField(max_digits=14, decimal_places=2)
    state = models.CharField(max_length=16, default="OPEN", db_collation="C")
    version = models.PositiveBigIntegerField(default=1)
    opened_at = models.DateTimeField(auto_now_add=True)
    opened_by = models.CharField(max_length=128)
    closed_at = models.DateTimeField(null=True)
    closed_by = models.CharField(max_length=128, null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["register"], condition=models.Q(state__in=["OPEN", "COUNTED"]), name="pos_one_active_register_session"),
            models.CheckConstraint(condition=amount_bounds("opening_ars"), name="pos_opening_bounds"),
            models.CheckConstraint(condition=models.Q(version__gte=1, version__lte=2**63-1), name="pos_session_version_valid"),
            models.CheckConstraint(condition=models.Q(state__in=["OPEN", "COUNTED"], closed_at__isnull=True, closed_by__isnull=True) | models.Q(state="CLOSED", closed_at__isnull=False, closed_by__isnull=False), name="pos_session_lifecycle_valid")]
        indexes = [models.Index(fields=["responsible_actor_id", "state"], name="pos_session_responsible_state")]


class FinancialOperation(models.Model):
    operation_id = models.UUIDField(primary_key=True)
    action = models.CharField(max_length=32, db_collation="C")
    actor_id = models.CharField(max_length=128, db_collation="C")
    request_sha256 = models.CharField(max_length=64, db_collation="C")
    result = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(action__in=["register.saved", "session.opened", "sale.settled", "cash.deposited", "cash.withdrawn", "sale.returned", "session.counted", "session.closed"]), name="pos_financial_action_valid")]


class SaleSettlement(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sale = models.OneToOneField("pos.Sale", on_delete=models.PROTECT, related_name="local_settlement")
    session = models.ForeignKey(CashSession, on_delete=models.PROTECT, related_name="settlements")
    operation_id = models.UUIDField(unique=True)
    actor_id = models.CharField(max_length=128)
    amount_ars = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default="ARS", db_collation="C")
    provenance = models.CharField(max_length=24, default="LOCAL_SIMULATED", db_collation="C")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=amount_bounds("amount_ars", zero=False), name="pos_settlement_amount_valid"),
            models.CheckConstraint(condition=models.Q(currency="ARS", provenance="LOCAL_SIMULATED"), name="pos_settlement_simulated_only")]


class TenderAllocation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    settlement = models.ForeignKey(SaleSettlement, on_delete=models.PROTECT, related_name="tenders")
    kind = models.CharField(max_length=8, db_collation="C")
    applied_ars = models.DecimalField(max_digits=14, decimal_places=2)
    received_ars = models.DecimalField(max_digits=14, decimal_places=2)
    change_ars = models.DecimalField(max_digits=14, decimal_places=2)
    provenance = models.CharField(max_length=24, default="LOCAL_SIMULATED", db_collation="C")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["settlement", "kind"], name="pos_one_tender_per_kind"),
            models.CheckConstraint(condition=amount_bounds("applied_ars", zero=False) & amount_bounds("received_ars") & amount_bounds("change_ars"), name="pos_tender_amount_valid"),
            models.CheckConstraint(condition=models.Q(provenance="LOCAL_SIMULATED", received_ars=models.F("applied_ars")+models.F("change_ars")) & (models.Q(kind="CASH") | models.Q(kind__in=["CARD", "TRANSFER", "QR"], change_ars=0)), name="pos_tender_shape_valid")]


class CashLedgerEntry(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(CashSession, on_delete=models.PROTECT, related_name="ledger")
    operation_id = models.UUIDField(unique=True)
    kind = models.CharField(max_length=16, db_collation="C")
    direction = models.CharField(max_length=3, db_collation="C")
    amount_ars = models.DecimalField(max_digits=14, decimal_places=2)
    actor_id = models.CharField(max_length=128)
    reason = models.CharField(max_length=255, null=True)
    sale_id = models.UUIDField(null=True)
    return_id = models.UUIDField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["session"],condition=models.Q(kind="OPENING"),name="pos_one_opening_per_session"),
            models.CheckConstraint(condition=amount_bounds("amount_ars"), name="pos_cash_amount_valid"),
            models.CheckConstraint(condition=models.Q(kind="OPENING", direction="IN", reason__isnull=True, sale_id__isnull=True, return_id__isnull=True)
                | models.Q(kind="CASH_SALE", direction="IN", amount_ars__gt=0, reason__isnull=True, sale_id__isnull=False, return_id__isnull=True)
                | models.Q(kind="CASH_REFUND", direction="OUT", amount_ars__gt=0, reason__isnull=False, sale_id__isnull=False, return_id__isnull=False)
                | models.Q(kind="DEPOSIT", direction="IN", amount_ars__gt=0, reason__isnull=False, sale_id__isnull=True, return_id__isnull=True)
                | models.Q(kind="WITHDRAWAL", direction="OUT", amount_ars__gt=0, reason__isnull=False, sale_id__isnull=True, return_id__isnull=True), name="pos_cash_entry_shape_valid")]


class SaleReturn(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sale = models.ForeignKey("pos.Sale", on_delete=models.PROTECT, related_name="returns")
    session = models.ForeignKey(CashSession, on_delete=models.PROTECT, related_name="returns")
    operation_id = models.UUIDField(unique=True)
    actor_id = models.CharField(max_length=128)
    amount_ars = models.DecimalField(max_digits=14, decimal_places=2)
    reason = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=amount_bounds("amount_ars"), name="pos_return_amount_valid")]


class ReturnLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sale_return = models.ForeignKey(SaleReturn, on_delete=models.PROTECT, related_name="lines")
    original_line = models.ForeignKey("pos.SaleLine", on_delete=models.PROTECT, related_name="returns")
    quantity_base = models.PositiveBigIntegerField()
    amount_ars = models.DecimalField(max_digits=14, decimal_places=2)
    disposition = models.CharField(max_length=24, db_collation="C")
    stock_trace = models.JSONField(default=list)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["sale_return", "original_line"], name="pos_return_line_unique"),
            models.CheckConstraint(condition=models.Q(quantity_base__gt=0, quantity_base__lte=2**63-1), name="pos_return_quantity_valid"),
            models.CheckConstraint(condition=amount_bounds("amount_ars"), name="pos_return_line_money_valid"),
            models.CheckConstraint(condition=models.Q(disposition__in=["NONE", "PENDING_INSPECTION", "UNSUITABLE"]), name="pos_return_disposition_valid")]


class RefundAllocation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sale_return = models.ForeignKey(SaleReturn, on_delete=models.PROTECT, related_name="refunds")
    original_tender = models.ForeignKey(TenderAllocation, on_delete=models.PROTECT, related_name="refunds")
    amount_ars = models.DecimalField(max_digits=14, decimal_places=2)
    provenance = models.CharField(max_length=24, default="LOCAL_SIMULATED", db_collation="C")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["sale_return", "original_tender"], name="pos_refund_tender_unique"),
            models.CheckConstraint(condition=amount_bounds("amount_ars", zero=False) & models.Q(provenance="LOCAL_SIMULATED"), name="pos_refund_amount_valid")]


class CashCount(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(CashSession, on_delete=models.PROTECT, related_name="counts")
    operation_id = models.UUIDField(unique=True)
    actor_id = models.CharField(max_length=128)
    session_version = models.PositiveBigIntegerField()
    counted_ars = models.DecimalField(max_digits=14, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=amount_bounds("counted_ars"), name="pos_count_amount_valid"),
            models.UniqueConstraint(fields=["session", "session_version"], name="pos_count_version_unique")]


class SessionClosing(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.OneToOneField(CashSession, on_delete=models.PROTECT, related_name="closing")
    count = models.OneToOneField(CashCount, on_delete=models.PROTECT)
    operation_id = models.UUIDField(unique=True)
    actor_id = models.CharField(max_length=128)
    snapshot = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
