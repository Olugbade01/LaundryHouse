from apps.core.ratelimit import client_ip

from .models import AuditLog


def record(action, *, actor=None, obj=None, details=None, request=None):
    """
    Write one audit entry, e.g. record("order.cancel", obj=order, request=request).
    If no actor is given, the logged-in user from the request is used.
    """
    if actor is None and request is not None and request.user.is_authenticated:
        actor = request.user
    return AuditLog.objects.create(
        actor=actor,
        action=action,
        object_type=obj._meta.label if obj is not None else "",
        object_id=str(obj.pk) if obj is not None else "",
        details=details or {},
        ip_address=(client_ip(request) or None) if request is not None else None,
    )
