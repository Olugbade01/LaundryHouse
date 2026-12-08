from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from apps.accounts.roles import is_owner
from apps.audit.services import record

from .models import SiteProfile

FIELDS = ["tagline", "about", "address", "opening_hours", "phone", "whatsapp", "email", "map_url", "show_prices"]


@transaction.atomic
def update_profile(user, request=None, **data):
    """Owner only. Saves the website details and logs what changed."""
    if not is_owner(user):
        raise PermissionDenied("Only the owner can change the website.")
    profile = SiteProfile.objects.select_for_update().get(pk=SiteProfile.load().pk)
    changed = {}
    for field in FIELDS:
        if field in data and getattr(profile, field) != data[field]:
            changed[field] = [str(getattr(profile, field)), str(data[field])]
            setattr(profile, field, data[field])
    if changed:
        profile.updated_at = timezone.now()
        profile.updated_by = user
        profile.save()
        record("website.update", actor=user, obj=profile, details=changed, request=request)
    return profile
