"""Payment-owned records. Historic facts have database immutability guards."""
import uuid
from django.db import models
from .contracts import ACTIONS, EVENTS, SCENARIOS


def bounds(field, *, positive=False):
    return models.Q(**{field + ("__gt" if positive else "__gte"): 0,
                       field + "__lte": "999999999999.99"})


class PaymentIntent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order_id = models.UUIDField(unique=True)
    actor_id = models.CharField(max_length=128)
    snapshot_sha256 = models.CharField(max_length=64)
    amount_ars = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default="ARS")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        permissions = [("read_payment", "Read own isolated payment evidence"),
            ("manage_payment", "Create own isolated intents and attempts"),
            ("simulate_payment", "Dispatch and resolve own deterministic simulator commands"),
            ("refund_payment", "Request own simulated refunds"),
            ("reconcile_payment", "Reconcile own payment evidence"),
            ("recover_payment", "Look up own immutable command receipts")]
        constraints = [models.CheckConstraint(condition=bounds("amount_ars", positive=True) & models.Q(currency="ARS"), name="pay_intent_amount")]


class PaymentOperation(models.Model):
    operation_id = models.UUIDField(primary_key=True, editable=False)
    actor_id = models.CharField(max_length=128)
    action = models.CharField(max_length=16)
    request_sha256 = models.CharField(max_length=64)
    request = models.JSONField()
    result = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(action__in=ACTIONS), name="pay_operation_action")]


class PaymentCommand(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    intent = models.ForeignKey(PaymentIntent, on_delete=models.PROTECT, related_name="commands")
    kind = models.CharField(max_length=8)
    amount_ars = models.DecimalField(max_digits=14, decimal_places=2)
    scenario = models.CharField(max_length=16)
    state = models.CharField(max_length=16, default="QUEUED")
    claimed_at = models.DateTimeField(null=True)
    revision = models.PositiveBigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=bounds("amount_ars", positive=True), name="pay_command_amount"),
            models.CheckConstraint(condition=(models.Q(kind="CHARGE") & ~models.Q(state="REFUNDED")) | (models.Q(kind="REFUND") & ~models.Q(state="CAPTURED")), name="pay_command_kind_state"),
            models.CheckConstraint(condition=models.Q(kind__in=["CHARGE", "REFUND"], scenario__in=SCENARIOS,
                state__in=["QUEUED", "DISPATCHING", "UNKNOWN", "PENDING", "CAPTURED", "REFUNDED", "REJECTED"]), name="pay_command_shape"),
            models.UniqueConstraint(fields=["intent"], condition=models.Q(kind="CHARGE", state__in=["QUEUED", "DISPATCHING", "UNKNOWN", "PENDING", "CAPTURED"]), name="pay_one_live_charge"),
        ]


class PaymentEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    intent = models.ForeignKey(PaymentIntent, on_delete=models.PROTECT, related_name="events")
    actor_id = models.CharField(max_length=128)
    action = models.CharField(max_length=32)
    command_id = models.UUIDField(null=True)
    details = models.JSONField(default=dict)
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(action__in=EVENTS), name="pay_event_action")]


class SimulatorResource(models.Model):
    """Fictional remote-side effect, committed outside business application locks."""
    economic_id = models.UUIDField(primary_key=True, editable=False)
    kind = models.CharField(max_length=8)
    amount_ars = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default="ARS")
    account = models.CharField(max_length=32, default="FICTIONAL_PILOT")
    mode = models.CharField(max_length=16, default="SIMULATOR")
    state = models.CharField(max_length=16)
    revision = models.PositiveBigIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=(models.Q(kind="CHARGE") & ~models.Q(state="REFUNDED")) | (models.Q(kind="REFUND") & ~models.Q(state="CAPTURED")), name="pay_simulator_kind_state"), models.CheckConstraint(condition=bounds("amount_ars", positive=True) &
            models.Q(kind__in=["CHARGE", "REFUND"], currency="ARS", account="FICTIONAL_PILOT", mode="SIMULATOR", state__in=["PENDING", "CAPTURED", "REFUNDED", "REJECTED"], revision__gte=1), name="pay_simulator_shape")]


class InboxEvidence(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    command = models.ForeignKey(PaymentCommand, on_delete=models.PROTECT)
    revision_hint = models.PositiveBigIntegerField()
    observation = models.JSONField()
    applied = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class Reconciliation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    intent = models.ForeignKey(PaymentIntent, on_delete=models.PROTECT, related_name="reconciliations")
    actor_id = models.CharField(max_length=128)
    snapshot = models.JSONField()
    snapshot_sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
