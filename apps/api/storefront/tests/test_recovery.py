from uuid import UUID
from django.db import IntegrityError, transaction
from django.test import TransactionTestCase
from system.tests.test_operational_recovery import build_storefront_recovery, reconcile_storefront
from orders.models import Order, OrderQuote, OrderOperation
from identity.models import GuestSession
from .fixtures import guest
from identity.guests import guest_owner


class StorefrontRecoveryContractTests(TransactionTestCase):
    def test_restore_dataset_has_original_owner_snapshots_rejected_tombstone_and_actual_staff_audit(self):
        build_storefront_recovery(self)
        reconcile_storefront(self)
        other=guest_owner(principal=guest())
        order=Order.objects.first()
        with self.assertRaises(IntegrityError),transaction.atomic():Order.objects.filter(pk=order.pk).update(guest_owner=other)
        with self.assertRaises(IntegrityError),transaction.atomic():OrderQuote.objects.filter(pk=order.quote_id).update(guest_owner=other)
        with self.assertRaises(IntegrityError),transaction.atomic():OrderOperation.objects.all().update(result={})
        session=GuestSession.objects.exclude(owner=other).first()
        with self.assertRaises(IntegrityError),transaction.atomic():GuestSession.objects.filter(pk=session.pk).update(owner=other)
