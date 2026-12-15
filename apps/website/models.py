from django.conf import settings
from django.db import models
from django.utils import timezone


class SiteProfile(models.Model):
    """
    The shop's public details, edited by the owner on /staff/website/.
    There is only ever one row. Blank fields are simply not shown on the website.
    """

    tagline = models.CharField(max_length=150, blank=True, help_text="One line under the shop name on the home page")
    about = models.TextField(blank=True, help_text="A short paragraph about the shop")
    address = models.TextField(blank=True)
    opening_hours = models.TextField(blank=True, help_text="One line per day or group of days, e.g. Mon–Fri: 8am–6pm")
    phone = models.CharField(max_length=20, blank=True, help_text="Stored as +234...")
    whatsapp = models.CharField(max_length=20, blank=True, help_text="Stored as +234...")
    email = models.EmailField(blank=True)
    map_url = models.URLField(blank=True, help_text="A Google Maps link to the shop (https://...)")
    instagram = models.CharField(max_length=60, blank=True, help_text="Instagram handle without @, e.g. adewumi_laundryhouse")
    show_prices = models.BooleanField(default=False, help_text="Show the services list with prices on the website")
    updated_at = models.DateTimeField(default=timezone.now)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")

    def __str__(self):
        return "Website details"

    @classmethod
    def load(cls):
        profile, _ = cls.objects.get_or_create(pk=1)
        return profile

    @property
    def whatsapp_link(self):
        digits = "".join(c for c in self.whatsapp if c.isdigit())
        return f"https://wa.me/{digits}" if digits else ""

    @property
    def instagram_url(self):
        return f"https://instagram.com/{self.instagram}" if self.instagram else ""

    @property
    def hours_lines(self):
        return [line.strip() for line in self.opening_hours.splitlines() if line.strip()]
