import uuid
from decimal import Decimal

from django.db import models
from django.db.models.functions import Upper, Collate

from .contracts import MeasurementUnit, PriceBasis


class Category(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    name_key = models.CharField(max_length=255, db_collation="C", editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["name_key"], name="catalog_category_name_key_unique"),
            models.CheckConstraint(
                condition=~models.Q(name="") & ~models.Q(name_key=""),
                name="catalog_category_names_nonempty",
            ),
        ]


class Product(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    category = models.ForeignKey(
        Category, null=True, blank=True, on_delete=models.PROTECT, related_name="products"
    )
    is_active = models.BooleanField(default=False, db_default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(Collate(Upper("name"), "C"), name="catalog_product_name_prefix")]
        permissions = [
            ("set_product_category", "Can set product category"),
            ("set_product_active", "Can set product active state"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(is_active=False) | models.Q(category__isnull=False),
                name="catalog_active_product_has_category",
            ),
        ]


class Variant(models.Model):
    is_active = models.BooleanField(default=True, db_default=True)
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="variants")
    label = models.CharField(max_length=255)
    sku = models.CharField(max_length=128, db_collation="C")
    barcode = models.CharField(max_length=255, null=True, blank=True, db_collation="C")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(Collate(Upper("label"), "C"), name="catalog_variant_label_prefix")]
        permissions = [("set_variant_active", "Can set variant active state")]
        constraints = [
            models.UniqueConstraint(fields=["sku"], name="catalog_variant_sku_unique"),
            models.UniqueConstraint(fields=["barcode"], name="catalog_variant_barcode_unique"),
        ]


class VariantPriceRevision(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    variant = models.ForeignKey(Variant, on_delete=models.PROTECT, related_name="price_revisions")
    sequence = models.PositiveBigIntegerField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, db_collation="C")
    price_basis = models.CharField(
        max_length=16, db_collation="C",
        choices=[(basis.value, basis.name) for basis in PriceBasis],
    )
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        permissions = [
            ("set_variant_price", "Can set variant price"),
            ("view_variant_price_history", "Can view variant price history"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["variant", "sequence"], name="catalog_price_variant_sequence_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(sequence__gt=0), name="catalog_price_sequence_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0, amount__lte=Decimal("999999999999.99")),
                name="catalog_price_amount_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(currency="ARS"), name="catalog_price_currency_ars",
            ),
            models.CheckConstraint(
                condition=models.Q(price_basis__in=[PriceBasis.PER_VARIANT.value, PriceBasis.PER_KG.value]),
                name="catalog_price_basis_valid",
            ),
        ]


class VariantMeasurementSpec(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    variant = models.OneToOneField(Variant, on_delete=models.PROTECT, related_name="measurement_spec")
    version = models.PositiveBigIntegerField()
    sale_unit = models.CharField(
        max_length=8, null=True, blank=True, db_collation="C",
        choices=[(unit.value, unit.name) for unit in MeasurementUnit],
    )
    net_content_amount = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    net_content_unit = models.CharField(
        max_length=8, null=True, blank=True, db_collation="C",
        choices=[(unit.value, unit.name) for unit in (MeasurementUnit.G, MeasurementUnit.KG)],
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        permissions = [("set_variant_measurement_spec", "Can set variant measurement specification")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(version__gt=0), name="catalog_measurement_version_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(sale_unit__isnull=True) | models.Q(
                    sale_unit__in=[unit.value for unit in MeasurementUnit]
                ),
                name="catalog_measurement_sale_unit_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(net_content_amount__isnull=True, net_content_unit__isnull=True)
                    | models.Q(
                        net_content_amount__isnull=False, net_content_unit__isnull=False,
                        net_content_amount__gt=0, net_content_amount__lte=Decimal("999999999999.999999"),
                        net_content_unit__in=["G", "KG"],
                    )
                ),
                name="catalog_measurement_net_valid",
            ),
        ]


class PosLookupIdentifier(models.Model):
    """An explicit namespaced lookup, not an assumed international PLU format."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    token = models.CharField(max_length=40, unique=True, db_collation='C')
    variant = models.ForeignKey(Variant, on_delete=models.PROTECT)
    actor_id = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        permissions = [('manage_pos_lookup','Can register explicit POS lookup identifiers')]


class StorefrontPublication(models.Model):
    product = models.OneToOneField(Product, primary_key=True, on_delete=models.PROTECT, related_name="storefront_publication")
    slug = models.SlugField(max_length=180, unique=True)
    title = models.CharField(max_length=180)
    description = models.TextField(max_length=2000)
    published = models.BooleanField(default=False)
    featured = models.BooleanField(default=False)
    version = models.PositiveBigIntegerField(default=1)
    content = models.JSONField(default=dict)
    search_key = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        permissions = [("storefront_" + name, "Can " + name + " isolated storefront metadata") for name in ("edit", "publish", "preview")]
        constraints = [models.CheckConstraint(condition=models.Q(version__gte=1, version__lte=2**63-1) & ~models.Q(title=""), name="catalog_storefront_version_title")]
        indexes = [models.Index(fields=["product"], condition=models.Q(published=True), name="catalog_storefront_public_page")]


class StorefrontPublicationBudget(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    class Meta:
        default_permissions = ()
        constraints = [models.CheckConstraint(condition=models.Q(id=1), name="catalog_storefront_budget_singleton")]


class StorefrontPublicationRevision(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    publication = models.ForeignKey(StorefrontPublication, on_delete=models.PROTECT, related_name="revisions")
    version = models.PositiveBigIntegerField()
    actor_id = models.CharField(max_length=128)
    snapshot = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        default_permissions = ()
        constraints = [models.UniqueConstraint(fields=["publication", "version"], name="catalog_storefront_revision_unique")]
