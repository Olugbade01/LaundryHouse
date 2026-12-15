"""
Roles: Owner and Staff (Django groups). Customers have no group.

ROLE_PERMISSIONS is the single list of which role may do what. Groups are
synced from it after every `migrate`, so editing this dict is all that is needed.
"""

from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied

OWNER = "Owner"
STAFF = "Staff"

OWNER_ONLY = [
    "cancel_order",
    "issue_refund",
    "reverse_transaction",
    "change_price",
    "edit_paid_order_items",
    "approve_collection_with_balance",
    "close_order",
    "import_records",
    "give_discount",
    "manage_staff",
]

ROLE_PERMISSIONS = {
    OWNER: OWNER_ONLY + ["approve_guest_link"],
    STAFF: ["approve_guest_link"],
}


def sync_roles(**kwargs):
    """Create the groups and give them exactly the permissions listed above."""
    from django.contrib.auth.models import Group, Permission

    for role, codenames in ROLE_PERMISSIONS.items():
        group, _ = Group.objects.get_or_create(name=role)
        perms = Permission.objects.filter(content_type__app_label="accounts", codename__in=codenames)
        group.permissions.set(perms)


def is_owner(user):
    return user.is_authenticated and user.is_active and (
        user.is_superuser or user.groups.filter(name=OWNER).exists()
    )


def is_shop_staff(user):
    """True for anyone who works in the shop (Staff or Owner)."""
    return user.is_authenticated and user.is_active and (
        user.is_superuser or user.groups.filter(name__in=[OWNER, STAFF]).exists()
    )


def _role_required(check):
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not check(request.user):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


# Decorators for views: @staff_required, @owner_required
staff_required = _role_required(is_shop_staff)
owner_required = _role_required(is_owner)
