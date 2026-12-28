"""Additive Orders records. Cross-table accounting belongs to atomic services."""
import uuid

from django.db import models

from .contracts import EVENTS, MAX_INTEGER, STATES


class OrderQuote(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    guest_owner = models.ForeignKey('identity.GuestIdentity', null=True, on_delete=models.PROTECT)
    channel = models.CharField(max_length=24, default="INTERNAL_OPERATOR")
    actor_id = models.CharField(max_length=128)
    snapshot = models.JSONField()
    state = models.CharField(max_length=12, default="QUOTED")
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(state__in=["QUOTED", "CONSUMED"]), name="orders_quote_state"),
            models.CheckConstraint(condition=models.Q(channel="INTERNAL_OPERATOR", guest_owner__isnull=True) | models.Q(channel="ISOLATED_STOREFRONT", guest_owner__isnull=False), name="orders_quote_owner")]


class Order(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    guest_owner = models.ForeignKey('identity.GuestIdentity', null=True, on_delete=models.PROTECT)
    actor_id = models.CharField(max_length=128, db_index=True)
    quote = models.OneToOneField(OrderQuote, on_delete=models.PROTECT, related_name="order")
    channel = models.CharField(max_length=24, default="INTERNAL_OPERATOR")
    method = models.CharField(max_length=8)
    state = models.CharField(max_length=16, default="RESERVED")
    version = models.PositiveBigIntegerField(default=1)
    currency = models.CharField(max_length=3, default="ARS")
    total_ars = models.DecimalField(max_digits=14, decimal_places=2)
    reservation_id = models.UUIDField(unique=True)
    reservation_expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        permissions = [(value, "Can " + value + " isolated Orders") for value in (
            "discover", "read", "quote", "create", "prepare", "ready", "fulfill", "cancel", "reconcile", "recover",
            "customer_read", "customer_prepare", "customer_ready", "customer_fulfill", "customer_cancel", "customer_reconcile", "customer_recover")]
        constraints = [
            models.CheckConstraint(condition=models.Q(state__in=STATES), name="orders_state"),
            models.CheckConstraint(condition=models.Q(channel="INTERNAL_OPERATOR", guest_owner__isnull=True) | models.Q(channel="ISOLATED_STOREFRONT", guest_owner__isnull=False), name="orders_channel_owner"),
            models.CheckConstraint(condition=models.Q(method__in=["PICKUP", "DELIVERY"]), name="orders_method"),
            models.CheckConstraint(condition=models.Q(currency="ARS", total_ars__gte=0, total_ars__lte="999999999999.99"), name="orders_money"),
            models.CheckConstraint(condition=models.Q(version__gte=1, version__lte=MAX_INTEGER), name="orders_version"),
        ]
        indexes = [models.Index(fields=["actor_id", "state", "-created_at", "-id"], name="orders_actor_state_page")]


class OrderLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="lines")
    ordinal = models.PositiveSmallIntegerField()
    variant_id = models.UUIDField()
    base_quantity = models.PositiveBigIntegerField()
    unit = models.CharField(max_length=4)
    amount_ars = models.DecimalField(max_digits=14, decimal_places=2)
    snapshot = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["order", "ordinal"], name="orders_line_ordinal"),
            models.UniqueConstraint(fields=["order", "variant_id"], name="orders_line_variant"),
            models.CheckConstraint(condition=models.Q(ordinal__gte=1, ordinal__lte=30), name="orders_line_bound"),
            models.CheckConstraint(condition=models.Q(base_quantity__gte=1, base_quantity__lte=MAX_INTEGER, unit__in=["EACH", "G"]), name="orders_line_quantity"),
            models.CheckConstraint(condition=models.Q(amount_ars__gte=0, amount_ars__lte="999999999999.99"), name="orders_line_amount"),
        ]


class OrderMeasurement(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    line = models.ForeignKey(OrderLine, on_delete=models.PROTECT)
    actor_id = models.CharField(max_length=128)
    snapshot = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)


class PreparedAllocation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    allocation_id = models.UUIDField(unique=True)
    line = models.ForeignKey(OrderLine, on_delete=models.PROTECT, related_name="preparation")
    quantity = models.PositiveBigIntegerField()
    measurement = models.OneToOneField(OrderMeasurement, null=True, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(quantity__gte=1, quantity__lte=MAX_INTEGER), name="orders_prepared_quantity")]


class OrderOperation(models.Model):
    operation_id = models.UUIDField(primary_key=True, editable=False)
    guest_owner = models.ForeignKey('identity.GuestIdentity', null=True, on_delete=models.PROTECT)
    channel = models.CharField(max_length=24, default="INTERNAL_OPERATOR")
    actor_id = models.CharField(max_length=128)
    action = models.CharField(max_length=16)
    outcome = models.CharField(max_length=12, default="COMMITTED")
    request_sha256 = models.CharField(max_length=64)
    request = models.JSONField()
    result = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(channel="INTERNAL_OPERATOR", guest_owner__isnull=True, outcome="COMMITTED") | models.Q(channel="ISOLATED_STOREFRONT", guest_owner__isnull=False, outcome__in=["COMMITTED", "REJECTED"]), name="orders_operation_owner"),
            models.CheckConstraint(condition=models.Q(action__in=["quote", "create", "prepare", "ready", "fulfill", "cancel", "reconcile"]), name="orders_operation_action")]


class OrderEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    operation_id = models.UUIDField(unique=True)
    order = models.ForeignKey(Order, null=True, on_delete=models.PROTECT, related_name="events")
    quote = models.ForeignKey(OrderQuote, on_delete=models.PROTECT)
    version = models.PositiveBigIntegerField()
    actor_id = models.CharField(max_length=128)
    action = models.CharField(max_length=32)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["order", "version"], name="orders_event_version"),
            models.CheckConstraint(condition=models.Q(action__in=EVENTS), name="orders_event_action"),
            models.CheckConstraint(condition=models.Q(order__isnull=True, version=0, action="orders.quoted") | models.Q(order__isnull=False, version__gte=1, version__lte=MAX_INTEGER) & ~models.Q(action="orders.quoted"), name="orders_event_subject"),
        ]


class OrderFunding(models.Model):
    """Orders-owned payment requirement; absent means legacy fictional unpaid flow."""
    order = models.OneToOneField(Order, on_delete=models.PROTECT, primary_key=True)
    intent_id = models.UUIDField(unique=True)
    provider_binding_id = models.UUIDField(null=True)
    state = models.CharField(max_length=16, default="PENDING")
    secured_ars = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(state__in=["PENDING", "COVERED", "BLOCKED", "EXCEPTION"], secured_ars__gte=0, secured_ars__lte="999999999999.99"), name="orders_funding_shape")]


class ExternalPaymentTerms(models.Model):
    order = models.OneToOneField(Order, primary_key=True, on_delete=models.PROTECT, related_name="external_payment_terms")
    context = models.JSONField()
    context_sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
