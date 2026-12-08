"""Importing old records: owner only, old prices kept, no duplicates, every rule still applies afterwards."""

import logging
import shutil
import tempfile
from datetime import date
from decimal import Decimal

from django.core import mail
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.core.testing.factories import make_owner, make_service, make_staff, make_user
from apps.finance.models import Receipt, Transaction
from apps.finance.services import record_payment
from apps.importer import pdf, services
from apps.importer.models import ImportDocument, ImportRecord
from apps.notifications.models import Notification
from apps.orders.models import Order
from apps.orders.services import close_order, collect_items

S = Order.Status


def make_pdf(lines):
    """A minimal one-page PDF with the given lines of text (for tests only)."""
    text = "BT /F1 11 Tf 50 780 Td 14 TL " + " ".join(
        f"({line.replace('(', '').replace(')', '')}) Tj T*" for line in lines) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(text)} >>\nstream\n{text}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return out


INVOICE = make_pdf([
    "Sparkle Laundry", "Invoice No: INV-0457", "Date: 03/11/2026",
    "Customer: Ada Obi  Phone: 0803 123 4567", "Email: Ada@Example.com",
    "Shirt x 4 @ 400", "Total: N1,600.00", "Amount paid: 600",
])


class PdfReadingTests(TestCase):
    def test_reads_text_and_guesses_fields(self):
        text = pdf.read_text(INVOICE)
        self.assertIn("INV-0457", text)
        guess = pdf.guess_fields(text)
        self.assertEqual(guess["old_reference"], "INV-0457")
        self.assertEqual(guess["customer_phone"], "08031234567")
        self.assertEqual(guess["customer_email"], "ada@example.com")
        self.assertEqual(guess["original_date"], date(2026, 11, 3))  # day first
        self.assertEqual(guess["total_on_invoice"], "1600.00")
        self.assertEqual(guess["paid_before"], "600.00")

    def test_refuses_files_that_are_not_pdfs(self):
        logging.disable(logging.WARNING)  # pypdf warns about the broken file; that's expected here
        self.addCleanup(logging.disable, logging.NOTSET)
        for data in [b"hello", b"MZ\x90\x00 not a pdf", b"%PDF-1.4 broken garbage"]:
            with self.subTest(data=data[:10]):
                with self.assertRaises(pdf.PdfError):
                    pdf.read_text(data)

    def test_nothing_found_means_nothing_guessed(self):
        self.assertEqual(pdf.guess_fields("just some words"), {})


class ImportServiceTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.staff = make_staff()
        self.shirt = make_service("Shirt", "500")  # today's price; the old record says ₦400

    def data(self, **extra):
        return {"old_reference": "INV-0457", "original_date": date(2026, 11, 3), "customer_name": "Ada Obi",
                "customer_phone": "08031234567", "customer_whatsapp": "", "customer_email": "",
                "status": S.READY, "notes": "", "paid_before": Decimal("600"), "total_on_invoice": None, **extra}

    def items(self, collected=0):
        return [{"service_id": self.shirt.pk, "quantity": 4, "unit_price": Decimal("400"),
                 "description": "", "collected": collected}]

    def test_import_keeps_old_prices_and_date_and_records_the_old_payment(self):
        order = services.import_record(self.owner, data=self.data(), items=self.items())
        order = Order.objects.with_balance().get(pk=order.pk)
        self.assertTrue(order.order_number.startswith("ALH-"))
        self.assertEqual((order.channel, order.status), (Order.Channel.IMPORTED, S.READY))
        self.assertEqual(order.items.get().unit_price, Decimal("400.00"))
        self.assertEqual((order.total, order.net_paid, order.balance),
                         (Decimal("1600.00"), Decimal("600.00"), Decimal("1000.00")))
        self.assertEqual(order.created_at.date(), date(2026, 11, 3))
        txn = order.transactions.get()
        self.assertEqual(txn.method, Transaction.Method.IMPORTED)
        self.assertFalse(Receipt.objects.exists())  # no new receipt for money paid before
        self.assertEqual(order.import_record.old_reference, "INV-0457")
        self.assertTrue(AuditLog.objects.filter(action="order.import").exists())
        self.assertTrue(AuditLog.objects.filter(action="payment.import").exists())

    def test_customer_is_not_messaged_about_an_old_order(self):
        services.import_record(self.owner, data=self.data(customer_email="ada@example.com"), items=self.items())
        self.assertFalse(Notification.objects.exists())
        self.assertEqual(mail.outbox, [])

    def test_the_same_old_reference_cannot_be_imported_twice(self):
        services.import_record(self.owner, data=self.data(), items=self.items())
        with self.assertRaisesMessage(ValidationError, "already been imported"):
            services.import_record(self.owner, data=self.data(old_reference="inv-0457"), items=self.items())

    def test_total_check_catches_typing_mistakes(self):
        with self.assertRaisesMessage(ValidationError, "add up to ₦1,600.00"):
            services.import_record(self.owner, data=self.data(total_on_invoice=Decimal("1700")), items=self.items())
        self.assertFalse(Order.objects.exists())

    def test_paid_before_cannot_exceed_the_total(self):
        with self.assertRaises(ValidationError):
            services.import_record(self.owner, data=self.data(paid_before=Decimal("2000")), items=self.items())
        self.assertFalse(Order.objects.exists())  # nothing half-saved

    def test_items_already_collected_before(self):
        order = services.import_record(self.owner, data=self.data(paid_before=Decimal("1600")),
                                       items=self.items(collected=4))
        collection = order.collections.get()
        self.assertEqual(collection.collected_by_name, "Before this system")
        close_order(self.owner, order)  # everything collected and paid: the owner can close it
        order.refresh_from_db()
        self.assertEqual(order.status, S.COLLECTED)

    def test_normal_rules_apply_after_import(self):
        order = services.import_record(self.owner, data=self.data(), items=self.items())
        with self.assertRaisesMessage(ValidationError, "Overpayment"):
            record_payment(self.staff, order, amount=Decimal("1000.01"), method="cash")
        with self.assertRaises(ValidationError):  # money is owed
            collect_items(self.staff, order, quantities={order.items.get().pk: 1}, collected_by_name="Ada")
        receipt = record_payment(self.staff, order, amount=Decimal("1000"), method="cash")
        self.assertEqual(receipt.balance_after, Decimal("0.00"))

    def test_staff_cannot_import_or_use_the_old_payment_method(self):
        with self.assertRaises(PermissionDenied):
            services.import_record(self.staff, data=self.data(), items=self.items())
        order = services.import_record(self.owner, data=self.data(), items=self.items())
        with self.assertRaisesMessage(ValidationError, "how the money was paid"):
            record_payment(self.staff, order, amount=Decimal("100"), method="imported")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="lh-test-media-"))
class ImportPagesTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        from django.conf import settings

        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.owner = make_owner()
        self.shirt = make_service("Shirt", "500")
        self.client.force_login(self.owner)

    def upload(self, data=INVOICE, name="invoice-457.pdf"):
        return self.client.post(reverse("importer:start"),
                                {"file": SimpleUploadedFile(name, data, content_type="application/pdf")})

    def test_upload_prefills_the_form_and_import_creates_the_order(self):
        response = self.upload()
        doc = ImportDocument.objects.get()
        self.assertRedirects(response, reverse("importer:from_document", args=[doc.pk]))
        page = self.client.get(reverse("importer:from_document", args=[doc.pk]))
        self.assertContains(page, 'value="INV-0457"')
        self.assertContains(page, "Text read from the PDF")
        response = self.client.post(reverse("importer:from_document", args=[doc.pk]), {
            "old_reference": "INV-0457", "original_date": "2026-11-03", "customer_name": "Ada Obi",
            "customer_phone": "0803 123 4567", "status": "ready", "total_on_invoice": "1600",
            "paid_before": "600",
            "items-TOTAL_FORMS": "1", "items-INITIAL_FORMS": "0",
            "items-0-service": self.shirt.pk, "items-0-quantity": "4", "items-0-unit_price": "400",
        })
        record = ImportRecord.objects.get()
        self.assertRedirects(response, reverse("dashboard:order_detail", args=[record.order.order_number]))
        self.assertEqual((record.source, record.document), (ImportRecord.Source.PDF, doc))

    def test_bad_upload_is_refused(self):
        response = self.upload(b"not a pdf at all", name="evil.pdf")
        self.assertContains(response, "not a PDF")
        self.assertFalse(ImportDocument.objects.exists())

    def test_same_pdf_twice_shows_a_warning(self):
        self.upload()
        first = ImportDocument.objects.get()
        services.import_record(self.owner, document=first, items=[
            {"service_id": self.shirt.pk, "quantity": 1, "unit_price": Decimal("400"), "description": "",
             "collected": 0}], data={
            "old_reference": "INV-0457", "original_date": date(2026, 11, 3), "customer_name": "Ada",
            "customer_phone": "08031234567", "status": "received", "paid_before": None, "total_on_invoice": None})
        self.upload()
        second = ImportDocument.objects.exclude(pk=first.pk).get()
        page = self.client.get(reverse("importer:from_document", args=[second.pk]))
        self.assertContains(page, "already imported")

    def test_only_the_owner_can_import_or_open_the_pdfs(self):
        self.upload()
        doc = ImportDocument.objects.get()
        self.assertEqual(self.client.get(reverse("importer:document_file", args=[doc.pk])).status_code, 200)
        for user in [make_staff(), make_user()]:
            self.client.force_login(user)
            for url in [reverse("importer:start"), reverse("importer:from_paper"),
                        reverse("importer:from_document", args=[doc.pk]),
                        reverse("importer:document_file", args=[doc.pk])]:
                with self.subTest(user=user.email, url=url):
                    self.assertEqual(self.client.get(url).status_code, 403)

    def test_search_finds_the_old_reference(self):
        services.import_record(self.owner, items=[
            {"service_id": self.shirt.pk, "quantity": 1, "unit_price": Decimal("400"), "description": "",
             "collected": 0}], data={
            "old_reference": "Book 2 p.14", "original_date": date(2026, 1, 5), "customer_name": "Bola",
            "customer_phone": "08055555555", "status": "received", "paid_before": None, "total_on_invoice": None})
        response = self.client.get(reverse("dashboard:order_list"), {"q": "book 2"})
        self.assertEqual(len(response.context["page"].object_list), 1)
