import threading
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TransactionTestCase

from apps.core.models import Counter
from apps.core.testing.factories import make_order, make_service, make_staff
from apps.finance import services as finance
from apps.finance.models import Transaction


class SimultaneousPaymentTests(TransactionTestCase):
    """
    Real concurrent database connections, so this can't run inside one test transaction.
    (TransactionTestCase empties tables afterwards, so the counters are recreated here.)
    """

    def setUp(self):
        for name in ["order", "receipt"]:
            Counter.objects.get_or_create(name=name)
        self.staff = make_staff()
        self.order = make_order(self.staff, items=[(make_service("Shirt", "500"), 2)])  # ₦1,000

    def test_two_full_payments_at_once_cannot_overpay(self):
        results = []
        start = threading.Barrier(2)

        def pay():
            start.wait()
            try:
                finance.record_payment(self.staff, self.order, amount="1000", method="cash")
                results.append("paid")
            except ValidationError:
                results.append("refused")
            finally:
                connection.close()

        threads = [threading.Thread(target=pay) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), ["paid", "refused"])
        self.assertEqual(sum(t.amount for t in Transaction.objects.all()), Decimal("1000.00"))
