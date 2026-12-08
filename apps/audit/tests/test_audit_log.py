from django.db import DatabaseError, connection, transaction
from django.test import TestCase

from apps.audit.models import AuditLog
from apps.audit.services import record
from apps.core.append_only import AppendOnlyError


class AuditLogAppendOnlyTests(TestCase):
    def setUp(self):
        self.entry = record("test.action", details={"note": "original"})

    def test_record_is_saved(self):
        self.assertEqual(AuditLog.objects.get().details, {"note": "original"})

    def test_cannot_change_an_entry(self):
        self.entry.action = "changed"
        with self.assertRaises(AppendOnlyError):
            self.entry.save()

    def test_cannot_delete_an_entry(self):
        with self.assertRaises(AppendOnlyError):
            self.entry.delete()

    def test_cannot_bulk_update_or_delete(self):
        with self.assertRaises(AppendOnlyError):
            AuditLog.objects.update(action="changed")
        with self.assertRaises(AppendOnlyError):
            AuditLog.objects.all().delete()

    def test_database_trigger_blocks_raw_sql(self):
        for sql in ["UPDATE audit_auditlog SET action = 'changed'", "DELETE FROM audit_auditlog"]:
            with self.subTest(sql=sql), self.assertRaises(DatabaseError):
                with transaction.atomic(), connection.cursor() as cursor:
                    cursor.execute(sql)
        self.assertEqual(AuditLog.objects.get().action, "test.action")
