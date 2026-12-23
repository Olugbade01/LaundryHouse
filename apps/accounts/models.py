from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.core.phones import normalize_phone


def normalize_email(email):
    """Emails are stored lower-case so 'Ade@Mail.com' and 'ade@mail.com' are one account."""
    return (email or "").strip().lower()


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("An email address is required.")
        user = self.model(email=normalize_email(email), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        # The owner creating the site account is trusted, so the email counts as verified.
        extra_fields.setdefault("email_verified_at", timezone.now())
        return self.create_user(email, password, **extra_fields)

    def get_by_natural_key(self, username):
        return self.get(email=normalize_email(username))


class User(AbstractBaseUser, PermissionsMixin):
    """
    One user model for customers, staff and the owner.
    Customers log in with a verified email. The phone is stored, but phone login
    stays switched off until SMS verification exists.
    Roles come from groups (see roles.py); is_staff only controls Django admin access.
    """

    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20, blank=True, help_text="Stored as +234...")
    email_verified_at = models.DateTimeField(null=True, blank=True)
    phone_verified_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    # Tracks the owner's current session so a second login from another device is refused.
    # Only populated for the owner; null for all other users.
    active_session_key = models.CharField(max_length=40, blank=True, default="")
    is_staff = models.BooleanField(
        default=False, help_text="Can open the Django admin site. Give this to the owner only."
    )
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        # Owner-only actions. Groups get these in roles.py.
        permissions = [
            ("cancel_order", "Can cancel orders"),
            ("issue_refund", "Can issue refunds"),
            ("reverse_transaction", "Can reverse transactions"),
            ("change_price", "Can change prices"),
            ("edit_paid_order_items", "Can edit order items after a payment"),
            ("approve_collection_with_balance", "Can approve collection while money is owed"),
            ("approve_guest_link", "Can approve phone-only guest order links"),
            ("close_order", "Can close orders as Delivered/Collected"),
            ("import_records", "Can import old records"),
            ("give_discount", "Can give discounts"),
            ("manage_staff", "Can create and deactivate staff accounts"),
        ]

    def __str__(self):
        return f"{self.full_name} <{self.email}>"

    def clean(self):
        super().clean()
        self.email = normalize_email(self.email)
        if self.phone:
            try:
                self.phone = normalize_phone(self.phone)
            except ValueError as exc:
                raise ValidationError({"phone": str(exc)}) from exc

    def save(self, *args, **kwargs):
        self.email = normalize_email(self.email)
        super().save(*args, **kwargs)

    @property
    def is_email_verified(self):
        return self.email_verified_at is not None

    def get_full_name(self):
        return self.full_name

    def get_short_name(self):
        return self.full_name.split(" ")[0] if self.full_name else self.email


class VerificationCode(models.Model):
    """
    A one-time code sent to confirm an email or for a WhatsApp login OTP.
    Only a hash is stored. A new code replaces any earlier unused one for the same user and channel.
    """

    EMAIL = "email"
    WHATSAPP = "whatsapp"
    CHANNELS = [(EMAIL, "Email"), (WHATSAPP, "WhatsApp")]
    MAX_ATTEMPTS = 5

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="verification_codes")
    channel = models.CharField(max_length=10, choices=CHANNELS, default=EMAIL)
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["-created_at", "-id"]

    def is_usable(self):
        return self.used_at is None and self.attempts < self.MAX_ATTEMPTS and timezone.now() < self.expires_at


class GuestLinkRequest(models.Model):
    """
    A customer asking to add a guest order to their account. Never automatic:
    the customer confirms first. Email matches link straight away on confirmation;
    phone-only matches wait for staff approval (phones aren't verified until SMS exists).
    Every decision is also written to the audit log.
    """

    class Match(models.TextChoices):
        EMAIL = "email", "Email"
        PHONE = "phone", "Phone"

    class Status(models.TextChoices):
        AWAITING_STAFF = "awaiting_staff", "Waiting for staff"
        LINKED = "linked", "Linked"
        REJECTED = "rejected", "Rejected"

    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="link_requests")
    order = models.ForeignKey("orders.Order", on_delete=models.PROTECT, related_name="link_requests")
    match_type = models.CharField(max_length=10, choices=Match.choices)
    status = models.CharField(max_length=20, choices=Status.choices)
    customer_confirmed_at = models.DateTimeField(default=timezone.now)
    reviewed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["customer_confirmed_at", "id"]
        constraints = [
            # One request per customer per order, ever (a rejected one can't be repeated online).
            models.UniqueConstraint(fields=["user", "order"], name="one_link_request_per_order"),
        ]

    def __str__(self):
        return f"{self.user} -> {self.order} ({self.get_status_display()})"
