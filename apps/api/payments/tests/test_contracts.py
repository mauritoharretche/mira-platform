from decimal import Decimal
from uuid import uuid4

from django.test import SimpleTestCase

from payments.contracts import PaymentValidationError, cents, identifier, money, payload, version


class PaymentContractTests(SimpleTestCase):
    def test_exact_bounded_ars_cents(self):
        self.assertEqual(money("123.40"), Decimal("123.40"))
        self.assertEqual(cents(money("0.00")), "0.00")
        for value in (1.1, 1, True, "1", "1.1", "01.00", "1e2", "NaN", "-1.00", "1000000000000.00"):
            with self.subTest(value=value), self.assertRaises(PaymentValidationError):
                money(value)
        with self.assertRaises(PaymentValidationError):
            money("0.00", positive=True)

    def test_canonical_identifiers_versions_and_closed_payload(self):
        value = str(uuid4())
        self.assertEqual(str(identifier(value)), value)
        for invalid in (None, value.upper(), "invalid"):
            with self.assertRaises(PaymentValidationError):
                identifier(invalid)
        for invalid in (True, 1, "0", "01", "9223372036854775808"):
            with self.assertRaises(PaymentValidationError):
                version(invalid)
        with self.assertRaises(PaymentValidationError):
            payload("attempt", {"intent_id": value, "scenario": "APPROVE", "amount_ars": "1.00"})
        with self.assertRaises(PaymentValidationError):
            payload("refund", {"intent_id": value, "scenario": "APPROVE", "amount_ars": "0.00", "reason": "Fictional"})
