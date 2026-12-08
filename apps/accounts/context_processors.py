from .roles import is_owner, is_shop_staff


def roles(request):
    """{{ is_shop_staff }} and {{ is_owner }} for menus. The server still checks every action."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"is_shop_staff": False, "is_owner": False}
    return {"is_shop_staff": is_shop_staff(user), "is_owner": is_owner(user)}
