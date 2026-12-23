from .services import unread_count


def unread(request):
    """{{ unread_notifications }} for customers, {{ unread_staff_notifications }} for staff."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"unread_notifications": 0, "unread_staff_notifications": 0}
    from apps.accounts.roles import is_shop_staff
    from .models import Notification
    if is_shop_staff(user):
        staff_kinds = [
            Notification.Kind.STATUS_CHANGE,
            Notification.Kind.ONLINE_ORDER,
            Notification.Kind.DISPUTE,
        ]
        count = Notification.objects.filter(
            user=user, read_at__isnull=True, kind__in=staff_kinds
        ).count()
        return {"unread_notifications": 0, "unread_staff_notifications": count}
    return {"unread_notifications": unread_count(user), "unread_staff_notifications": 0}
