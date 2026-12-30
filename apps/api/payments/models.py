"""Payment-owned records. Historic facts have database immutability guards."""
import uuid
from django.db import models
from django.utils import timezone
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
            ("manage_provider", "Manage isolated fictional provider contracts"),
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
    provider = models.CharField(max_length=16, default="SIMULATOR")
    amount_ars = models.DecimalField(max_digits=14, decimal_places=2)
    scenario = models.CharField(max_length=16, blank=True)
    state = models.CharField(max_length=16, default="QUEUED")
    claimed_at = models.DateTimeField(null=True)
    revision = models.PositiveBigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=bounds("amount_ars", positive=True), name="pay_command_amount"),
            models.CheckConstraint(condition=(models.Q(kind="CHARGE") & ~models.Q(state="REFUNDED")) | (models.Q(kind="REFUND") & ~models.Q(state="CAPTURED")), name="pay_command_kind_state"),
            models.CheckConstraint(condition=models.Q(kind__in=["CHARGE", "REFUND"],
                state__in=["QUEUED", "DISPATCHING", "UNKNOWN", "PENDING", "CAPTURED", "REFUNDED", "REJECTED"]) & (
                models.Q(provider="SIMULATOR", scenario__in=SCENARIOS)
                | models.Q(provider="MERCADO_PAGO", scenario="", kind="CHARGE",
                    state__in=["QUEUED", "DISPATCHING", "UNKNOWN", "PENDING", "REJECTED", "CAPTURED"])), name="pay_command_shape"),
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


class ProviderBinding(models.Model):
    """Frozen external context; existing intents remain exclusively SIMULATOR."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    intent = models.OneToOneField(PaymentIntent, on_delete=models.PROTECT, related_name="provider_binding")
    provider = models.CharField(max_length=16, default="MERCADO_PAGO")
    mode = models.CharField(max_length=16, default="SANDBOX")
    receiver = models.CharField(max_length=32)
    application = models.CharField(max_length=32)
    policy = models.CharField(max_length=32)
    terms_sha256 = models.CharField(max_length=64)
    external_reference = models.CharField(max_length=64, default=uuid.uuid4)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(provider="MERCADO_PAGO", mode="SANDBOX",
            policy="EXTERNAL_FULL_MP_FAKE_V1"), name="pay_provider_fake_only"),
            models.UniqueConstraint(fields=["provider", "mode", "receiver", "external_reference"], name="pay_provider_reference_unique")]


class ProviderAttempt(models.Model):
    command = models.OneToOneField(PaymentCommand, primary_key=True, on_delete=models.PROTECT, related_name="provider_attempt")
    binding = models.ForeignKey(ProviderBinding, on_delete=models.PROTECT, related_name="attempts")
    idempotency_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    external_reference = models.CharField(max_length=64, unique=True)
    request_body = models.JSONField()
    request_sha256 = models.CharField(max_length=64)
    deadline = models.DateTimeField()
    generation = models.PositiveBigIntegerField(default=0)
    applied_generation = models.PositiveBigIntegerField(default=0)
    knowledge = models.CharField(max_length=24, default="PREPARED")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(generation__gte=models.F("applied_generation"),
            knowledge__in=["PREPARED", "UNKNOWN", "PENDING", "REVIEW", "CAPTURE_OBSERVED", "CLOSED_UNPAID"]), name="pay_provider_attempt_shape")]


class ProviderResource(models.Model):
    attempt = models.ForeignKey(ProviderAttempt, on_delete=models.PROTECT, related_name="resources")
    provider = models.CharField(max_length=16)
    mode = models.CharField(max_length=16)
    receiver = models.CharField(max_length=32)
    kind = models.CharField(max_length=8)
    external_id = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(provider="MERCADO_PAGO", mode="SANDBOX", kind__in=["ORDER", "PAYMENT"]), name="pay_provider_resource_shape"),
            models.UniqueConstraint(fields=["provider", "mode", "receiver", "kind", "external_id"], name="pay_provider_resource_unique"),
            models.UniqueConstraint(fields=["attempt"], condition=models.Q(kind="ORDER"), name="pay_provider_order_per_attempt")]


class ProviderObservation(models.Model):
    """Normalized, non-authoritative B evidence; no raw provider body or PII."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    attempt = models.ForeignKey(ProviderAttempt, on_delete=models.PROTECT, related_name="observations")
    generation = models.PositiveBigIntegerField()
    result = models.CharField(max_length=24)
    snapshot = models.JSONField()
    applied_to_knowledge = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["attempt", "generation"], name="pay_provider_observation_generation")]


class ProviderReceipt(models.Model):
    """Authenticated fictional change signal; never a financial assertion."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.CharField(max_length=16, default="MERCADO_PAGO")
    mode = models.CharField(max_length=16, default="SANDBOX")
    receiver = models.CharField(max_length=32)
    application = models.CharField(max_length=32)
    notification_key = models.CharField(max_length=96)
    resource_id = models.CharField(max_length=64)
    reference = models.CharField(max_length=64, blank=True)
    topic = models.CharField(max_length=32)
    action = models.CharField(max_length=64)
    payload_sha256 = models.CharField(max_length=64)
    delivery_sha256 = models.CharField(max_length=64)
    signed_at = models.DateTimeField()
    received_at = models.DateTimeField(auto_now_add=True)
    profile = models.CharField(max_length=32, default="MP_RAW_SIGNED_FAKE_V1")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["provider", "mode", "receiver", "application", "notification_key"], name="pay_notice_scoped_identity"),
            models.CheckConstraint(condition=models.Q(provider="MERCADO_PAGO", mode="SANDBOX", profile="MP_RAW_SIGNED_FAKE_V1"), name="pay_notice_fake_context"),
        ]


class ProviderJob(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    receipt = models.OneToOneField(ProviderReceipt, on_delete=models.PROTECT, related_name="job")
    state = models.CharField(max_length=16, default="READY")
    fence = models.PositiveBigIntegerField(default=0)
    attempts = models.PositiveSmallIntegerField(default=0)
    due_at = models.DateTimeField(default=timezone.now)
    token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    attempt = models.ForeignKey(ProviderAttempt, on_delete=models.PROTECT, null=True)
    observation_generation = models.PositiveBigIntegerField(null=True)
    reason = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["state", "due_at"], name="pay_job_ready"), models.Index(fields=["lease_until"], name="pay_job_lease")]
        constraints = [models.CheckConstraint(condition=models.Q(state__in=["READY", "CLAIMED", "RETRY", "REVIEW", "DONE"], attempts__lte=5), name="pay_job_state_budget"),
            models.CheckConstraint(condition=(models.Q(state="CLAIMED", token__isnull=False, lease_until__isnull=False) | (~models.Q(state="CLAIMED") & models.Q(token__isnull=True, lease_until__isnull=True))), name="pay_job_lease_shape")]


class ProviderFetch(models.Model):
    """Immutable bounded GET journal committed before business application."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(ProviderJob, on_delete=models.PROTECT, null=True)
    attempt = models.ForeignKey(ProviderAttempt, on_delete=models.PROTECT)
    fence = models.PositiveBigIntegerField()
    token = models.UUIDField()
    generation = models.PositiveBigIntegerField()
    snapshot = models.JSONField()
    snapshot_sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["job", "fence"], name="pay_fetch_claim_unique"),
            models.CheckConstraint(condition=(models.Q(job__isnull=True, fence=0) | models.Q(job__isnull=False, fence__gte=1)), name="pay_fetch_authority_shape"),
            models.UniqueConstraint(fields=["attempt", "generation"], name="pay_fetch_generation_unique")]


class ProviderApplication(models.Model):
    """Application proof or durable exception; not a second monetary ledger."""
    id = models.UUIDField(primary_key=True, editable=False)
    receipt = models.ForeignKey(ProviderReceipt, on_delete=models.PROTECT)
    intent = models.ForeignKey(PaymentIntent, on_delete=models.PROTECT, null=True)
    attempt = models.ForeignKey(ProviderAttempt, on_delete=models.PROTECT, null=True)
    fetch = models.ForeignKey(ProviderFetch, on_delete=models.PROTECT, null=True)
    kind = models.CharField(max_length=16)
    reason = models.CharField(max_length=64)
    fence = models.PositiveBigIntegerField(default=0)
    event_id = models.UUIDField(null=True)
    paid_commitment_id = models.UUIDField(null=True)
    evidence_sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(kind__in=["APPLIED", "EXCEPTION"]), name="pay_application_kind"),
            models.UniqueConstraint(fields=["intent"], condition=models.Q(kind="APPLIED"), name="pay_capture_once_per_intent")]
