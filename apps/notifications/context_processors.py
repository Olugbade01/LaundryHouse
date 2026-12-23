from .services import unread_count


def unread(request):
    """{{ unread_notifications }} for customers, {{ unread_staff_notifications }} for staff,
    {{ toast_notification }} for the pop-up toast (the latest unread notification object)."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"unread_notifications": 0, "unread_staff_notifications": 0, "toast_notification": None}

    from apps.accounts.roles import is_shop_staff
    from .models import Notification

    if is_shop_staff(user):
        staff_kinds = [
            Notification.Kind.STATUS_CHANGE,
            Notification.Kind.ONLINE_ORDER,
            Notification.Kind.DISPUTE,
        ]
        qs = Notification.objects.filter(
            user=user, read_at__isnull=True, kind__in=staff_kinds
        ).select_related("order").order_by("-created_at")
        count = qs.count()
        toast = qs.first()
        return {
            "unread_notifications": 0,
            "unread_staff_notifications": count,
            "toast_notification": toast,
        }

    qs = Notification.objects.filter(
        user=user, read_at__isnull=True
    ).exclude(kind=Notification.Kind.ONLINE_ORDER).select_related("order").order_by("-created_at")
    count = qs.count()
    toast = qs.first()
    return {
        "unread_notifications": count,
        "unread_staff_notifications": 0,
        "toast_notification": toast,
    }
