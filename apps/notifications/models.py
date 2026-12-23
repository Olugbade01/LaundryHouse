from django.conf import settings
from django.db import models
from django.utils import timezone


class Notification(models.Model):
    """
    One message to a customer about an order. Shown in the portal if the order is on an
    account; also emailed if there is an address. Guests (no account) get the email only.
    """

    class Kind(models.TextChoices):
        RECEIVED = "received", "Order received"
        READY = "ready", "Ready for collection"
        PAYMENT = "payment", "Payment recorded"
        CANCELLED = "cancelled", "Order cancelled"
        REFUND = "refund", "Refund issued"
        ONLINE_ORDER = "online_order", "New online order (staff alert)"
        STATUS_CHANGE = "status_change", "Order status updated (staff alert)"
        COLLECTED = "collected_alert", "Order delivered/collected"
        DISPUTE = "dispute", "Customer dispute raised (staff alert)"

    # Empty for guest orders: there is no account to show it in, only the email.
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                             related_name="notifications")
    order = models.ForeignKey("orders.Order", on_delete=models.PROTECT, related_name="notifications")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    message = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)
    read_at = models.DateTimeField(null=True, blank=True)
    # Email delivery. Sent after the database change is saved; a failure is recorded, never hidden.
    email_to = models.EmailField(blank=True)
    emailed_at = models.DateTimeField(null=True, blank=True)
    email_error = models.CharField(max_length=300, blank=True)
    # WhatsApp is sent by staff from the shop phone (tap to send), then marked here.
    whatsapp_sent_at = models.DateTimeField(null=True, blank=True)
    whatsapp_sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                         on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "read_at"])]

    def __str__(self):
        return f"{self.order}: {self.get_kind_display()}"

    @property
    def whatsapp_link(self):
        """wa.me link with the message ready for staff to send (see services.whatsapp_link)."""
        from .services import whatsapp_link

        return whatsapp_link(self)
