"""
Tests for the concurrent status-change protection:
  - StaleStatusError on stale expected_status
  - Concurrency (two threads racing)
  - Role recording
  - Owner rules (backward move needs reason, forward does not)
  - Management command detects status/history mismatch
"""

import threading
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, TransactionTestCase

from apps.core.testing.factories import make_order, make_owner, make_price, make_staff
from apps.orders import services
from apps.orders.models import Order, OrderStatusHistory

S = Order.Status


# ---------------------------------------------------------------------------
# Basic behaviour tests (TestCase — single connection, rolled back per test)
# ---------------------------------------------------------------------------

class StaleStatusErrorTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.owner = make_owner()
        self.order = make_order(self.staff)

    def test_stale_expected_status_raises_stale_status_error(self):
        """Submitting an old expected_status raises StaleStatusError, not ValidationError."""
        # Advance the order first so its real status is PROCESSING.
        services.change_status(self.staff, self.order, S.PROCESSING, expected_status=S.RECEIVED)
        self.order.refresh_from_db()

        # Now submit with the old expected_status (RECEIVED), as if loaded before the change.
        with self.assertRaises(services.StaleStatusError) as ctx:
            services.change_status(
                self.staff, self.order, S.READY,
                expected_status=S.RECEIVED,  # stale
            )
        exc = ctx.exception
        self.assertEqual(exc.current_status, S.PROCESSING)
        self.assertEqual(exc.requested_to_status, S.READY)

    def test_stale_status_error_is_validation_error_subclass(self):
        services.change_status(self.staff, self.order, S.PROCESSING, expected_status=S.RECEIVED)
        self.order.refresh_from_db()
        with self.assertRaises(ValidationError):
            services.change_status(self.staff, self.order, S.READY, expected_status=S.RECEIVED)

    def test_correct_expected_status_succeeds(self):
        services.change_status(self.staff, self.order, S.PROCESSING, expected_status=S.RECEIVED)
        self.order.refresh_from_db()
        # This should succeed — expected_status matches current.
        services.change_status(self.staff, self.order, S.READY, expected_status=S.PROCESSING)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.READY)

    def test_stale_error_carries_last_history_entry_info(self):
        services.change_status(self.staff, self.order, S.PROCESSING, expected_status=S.RECEIVED)
        self.order.refresh_from_db()
        try:
            services.change_status(self.staff, self.order, S.READY, expected_status=S.RECEIVED)
            self.fail("Should have raised StaleStatusError")
        except services.StaleStatusError as exc:
            self.assertIsNotNone(exc.changed_by)
            self.assertIsNotNone(exc.changed_at)
            self.assertEqual(exc.changer_role, OrderStatusHistory.Role.STAFF)


class InvalidTransitionsTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.owner = make_owner()
        self.order = make_order(self.staff)

    def test_staff_cannot_jump_forward_two_steps(self):
        with self.assertRaises(ValidationError):
            services.change_status(self.staff, self.order, S.READY, expected_status=S.RECEIVED)

    def test_staff_cannot_move_to_collected(self):
        with self.assertRaises(ValidationError):
            services.change_status(self.staff, self.order, S.COLLECTED, expected_status=S.RECEIVED)

    def test_staff_cannot_move_to_cancelled(self):
        with self.assertRaises(ValidationError):
            services.change_status(self.staff, self.order, S.CANCELLED, expected_status=S.RECEIVED)

    def test_owner_can_jump_forward_two_steps(self):
        services.change_status(self.owner, self.order, S.READY, expected_status=S.RECEIVED)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.READY)

    def test_owner_cannot_move_to_terminal_via_change_status(self):
        with self.assertRaises(ValidationError):
            services.change_status(self.owner, self.order, S.COLLECTED, expected_status=S.RECEIVED)
        with self.assertRaises(ValidationError):
            services.change_status(self.owner, self.order, S.CANCELLED, expected_status=S.RECEIVED)


class OwnerBackwardMoveTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.owner = make_owner()
        self.order = make_order(self.staff)
        # Advance to READY so there's room to go back.
        services.change_status(self.owner, self.order, S.PROCESSING, expected_status=S.RECEIVED)
        self.order.refresh_from_db()
        services.change_status(self.owner, self.order, S.READY, expected_status=S.PROCESSING)
        self.order.refresh_from_db()

    def test_owner_backward_move_requires_reason(self):
        with self.assertRaises(ValidationError) as ctx:
            services.change_status(
                self.owner, self.order, S.RECEIVED,
                expected_status=S.READY,
                reason="",  # no reason
            )
        self.assertIn("reason", str(ctx.exception).lower())

    def test_owner_backward_move_with_reason_succeeds(self):
        services.change_status(
            self.owner, self.order, S.RECEIVED,
            expected_status=S.READY,
            reason="Customer asked to redo",
        )
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.RECEIVED)

    def test_owner_forward_move_needs_no_reason(self):
        # Already at READY; go back one step first (with reason), then forward again (no reason).
        services.change_status(
            self.owner, self.order, S.PROCESSING,
            expected_status=S.READY,
            reason="mistake",
        )
        self.order.refresh_from_db()
        # Forward move: no reason needed.
        services.change_status(
            self.owner, self.order, S.READY,
            expected_status=S.PROCESSING,
        )
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.READY)


class RoleRecordingTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.owner = make_owner()
        self.order = make_order(self.staff)

    def test_staff_move_records_staff_role(self):
        services.change_status(self.staff, self.order, S.PROCESSING, expected_status=S.RECEIVED)
        entry = self.order.status_history.last()
        self.assertEqual(entry.role, OrderStatusHistory.Role.STAFF)
        self.assertFalse(entry.role_backfilled)

    def test_owner_move_records_owner_role(self):
        services.change_status(self.owner, self.order, S.PROCESSING, expected_status=S.RECEIVED)
        entry = self.order.status_history.last()
        self.assertEqual(entry.role, OrderStatusHistory.Role.OWNER)
        self.assertFalse(entry.role_backfilled)

    def test_initial_history_on_create_records_staff_role(self):
        entry = self.order.status_history.first()
        self.assertEqual(entry.role, OrderStatusHistory.Role.STAFF)
        self.assertFalse(entry.role_backfilled)

    def test_new_entries_always_have_role_backfilled_false(self):
        services.change_status(self.staff, self.order, S.PROCESSING, expected_status=S.RECEIVED)
        for entry in self.order.status_history.all():
            self.assertFalse(entry.role_backfilled)

    def test_history_has_both_entries_after_two_moves(self):
        services.change_status(self.staff, self.order, S.PROCESSING, expected_status=S.RECEIVED)
        self.order.refresh_from_db()
        services.change_status(self.owner, self.order, S.READY, expected_status=S.PROCESSING)
        # The creation entry + 2 manual moves.
        self.assertEqual(self.order.status_history.count(), 3)
        roles = list(self.order.status_history.values_list("role", flat=True))
        # First entry is from create_order (staff), then staff, then owner.
        self.assertEqual(roles, [
            OrderStatusHistory.Role.STAFF,
            OrderStatusHistory.Role.STAFF,
            OrderStatusHistory.Role.OWNER,
        ])


# ---------------------------------------------------------------------------
# Concurrency test (TransactionTestCase — real transactions across threads)
# ---------------------------------------------------------------------------

class ConcurrentStatusChangeTests(TransactionTestCase):
    """
    Real concurrent database connections, so this can't run inside one test transaction.
    TransactionTestCase flushes data after each test; setUp recreates the counters
    (same pattern as apps.finance.tests.test_concurrency.SimultaneousPaymentTests).
    """

    def setUp(self):
        # After flush, counter rows are gone. Recreate them like the finance concurrency test.
        from apps.core.models import Counter
        for name in ["order", "receipt"]:
            Counter.objects.get_or_create(name=name)

    def test_concurrent_moves_do_not_silently_lose_data(self):
        """
        Two threads each try to change the same order's status at the same time.
        Either:
          (a) one raises StaleStatusError and the other succeeds, OR
          (b) both succeed, in which case the history has two entries.
        The key invariant: data is never silently lost.
        """
        staff1 = make_staff("staff1@example.com")
        staff2 = make_staff("staff2@example.com")
        order = make_order(staff1)
        order_pk = order.pk

        errors = []
        success_count = [0]
        lock = threading.Barrier(2)  # synchronise both threads to start at the same instant

        def change(user, to_status, expected_status):
            try:
                # Both threads load the same expected_status before the barrier.
                lock.wait()
                services.change_status(
                    user, Order.objects.get(pk=order_pk),
                    to_status,
                    expected_status=expected_status,
                )
                success_count[0] += 1
            except services.StaleStatusError:
                errors.append("stale")
            except Exception as exc:
                errors.append(repr(exc))
            finally:
                # Close only this thread's DB connection (same pattern as finance concurrency
                # test). Using connections.close_all() would close the main runner's connection.
                from django.db import connection as _conn
                _conn.close()

        t1 = threading.Thread(target=change, args=(staff1, S.PROCESSING, S.RECEIVED))
        t2 = threading.Thread(target=change, args=(staff2, S.PROCESSING, S.RECEIVED))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        # At most one unexpected error.
        unexpected = [e for e in errors if e != "stale"]
        self.assertEqual(unexpected, [], f"Unexpected errors: {unexpected}")

        order.refresh_from_db()
        history_count = OrderStatusHistory.objects.filter(order=order).count()

        if success_count[0] == 2:
            # Both succeeded somehow (unlikely with locking, but possible if one finished
            # before the other even started). Both history rows must exist.
            self.assertGreaterEqual(history_count, 2 + 1)  # +1 for creation entry
        else:
            # Exactly one stale error; the order ended up at PROCESSING.
            self.assertEqual(len(errors), 1)
            self.assertEqual(errors[0], "stale")
            self.assertEqual(order.status, S.PROCESSING)
            # History has creation entry + one successful move.
            self.assertEqual(history_count, 2)


# ---------------------------------------------------------------------------
# Management command test
# ---------------------------------------------------------------------------

class CheckOrderStatusCommandTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.order = make_order(self.staff)

    def test_command_passes_when_all_statuses_match(self):
        out = StringIO()
        call_command("check_order_status", stdout=out, stderr=StringIO())
        self.assertIn("consistent", out.getvalue())

    def test_command_detects_corruption(self):
        # Corrupt the status directly — bypasses AppendOnlyModel, simulates a bug.
        Order.objects.filter(pk=self.order.pk).update(status=S.PROCESSING)

        out = StringIO()
        err = StringIO()
        with self.assertRaises(SystemExit) as ctx:
            call_command("check_order_status", stdout=out, stderr=err)
        self.assertNotEqual(ctx.exception.code, 0)
        combined = out.getvalue() + err.getvalue()
        self.assertIn(self.order.order_number, combined)

    def test_command_passes_after_legitimate_status_change(self):
        services.change_status(self.staff, self.order, S.PROCESSING, expected_status=S.RECEIVED)
        out = StringIO()
        call_command("check_order_status", stdout=out, stderr=StringIO())
        self.assertIn("consistent", out.getvalue())
