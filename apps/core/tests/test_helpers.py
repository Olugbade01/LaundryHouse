from decimal import Decimal
from unittest import mock

from django.db import transaction
from django.template import Context, Template
from django.test import TestCase, SimpleTestCase

from apps.core.money import format_naira, to_money
from apps.core.numbers import (ORDER, RECEIPT, format_order_number, format_receipt_number,
                               next_number)
from apps.core.phones import normalize_phone
from apps.core.ratelimit import is_rate_limited


class MoneyTests(SimpleTestCase):
    def test_format_naira(self):
        self.assertEqual(format_naira(Decimal("12500")), "₦12,500.00")
        self.assertEqual(format_naira("0.5"), "₦0.50")
        self.assertEqual(format_naira(Decimal("-500")), "-₦500.00")

    def test_rounds_half_up_to_kobo(self):
        self.assertEqual(to_money("10.005"), Decimal("10.01"))

    def test_float_is_refused(self):
        with self.assertRaises(TypeError):
            to_money(0.1)

    def test_template_filter(self):
        html = Template("{% load core_tags %}{{ amount|naira }}").render(Context({"amount": Decimal("1234.5")}))
        self.assertEqual(html, "₦1,234.50")


class PhoneTests(SimpleTestCase):
    def test_local_and_international_forms_match(self):
        self.assertEqual(normalize_phone("0803 123 4567"), "+2348031234567")
        self.assertEqual(normalize_phone("+234 803 123 4567"), "+2348031234567")

    def test_invalid_number(self):
        for bad in ["12345", "hello", ""]:
            with self.assertRaises(ValueError):
                normalize_phone(bad)


class CounterTests(TestCase):
    def test_numbers_are_sequential_and_separate(self):
        with transaction.atomic():
            self.assertEqual(next_number(ORDER), 1)
            self.assertEqual(next_number(ORDER), 2)
            self.assertEqual(next_number(RECEIPT), 1)

    def test_rolled_back_save_does_not_skip_a_number(self):
        with self.assertRaises(ZeroDivisionError):
            with transaction.atomic():
                next_number(ORDER)
                1 / 0  # saving the document failed
        with transaction.atomic():
            self.assertEqual(next_number(ORDER), 1)

    def test_refuses_to_run_outside_a_transaction(self):
        with mock.patch("apps.core.numbers.connection") as conn:
            conn.in_atomic_block = False
            with self.assertRaises(RuntimeError):
                next_number(ORDER)

    def test_formats(self):
        self.assertEqual(format_order_number(123), "ALH-000123")
        self.assertEqual(format_receipt_number(123), "ALH-R-000123")


class RateLimitTests(TestCase):
    def test_blocks_after_limit(self):
        results = [is_rate_limited("test-key", limit=2, window_seconds=60) for _ in range(3)]
        self.assertEqual(results, [False, False, True])


class LayoutTests(TestCase):
    def test_home_page_shows_business_name(self):
        response = self.client.get("/")
        # The home page title includes the business name (with an SEO prefix).
        self.assertContains(response, "Adewumi LaundryHouse", html=False)
        self.assertContains(response, "<title>", html=False)
        self.assertContains(response, 'name="viewport"')
