from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import BaseUserCreationForm, UserChangeForm

from .models import GuestLinkRequest, User


class UserCreateForm(BaseUserCreationForm):
    class Meta:
        model = User
        fields = ["email", "full_name", "phone"]


class UserEditForm(UserChangeForm):
    class Meta:
        model = User
        fields = "__all__"


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    form = UserEditForm
    add_form = UserCreateForm
    ordering = ["email"]
    list_display = ["email", "full_name", "phone", "is_active", "email_verified_at", "role_names"]
    list_filter = ["is_active", "groups"]
    search_fields = ["email", "full_name", "phone"]
    readonly_fields = ["last_login", "date_joined"]
    fieldsets = [
        (None, {"fields": ["email", "password"]}),
        ("Details", {"fields": ["full_name", "phone", "email_verified_at", "phone_verified_at"]}),
        (
            "Role",
            {
                "fields": ["is_active", "groups", "is_staff", "is_superuser"],
                "description": "Put shop workers in the Staff or Owner group.",
            },
        ),
        ("Dates", {"fields": ["last_login", "date_joined"]}),
    ]
    add_fieldsets = [
        (
            None,
            {
                "fields": ["email", "full_name", "phone", "password1", "password2"],
                "description": "Set 'email verified' on the next page so the person can log in.",
            },
        ),
    ]
    filter_horizontal = ["groups"]

    @admin.display(description="Roles")
    def role_names(self, obj):
        return ", ".join(g.name for g in obj.groups.all())

    def has_delete_permission(self, request, obj=None):
        # Users are linked to orders and the audit log. Deactivate instead of deleting.
        return False



@admin.register(GuestLinkRequest)
class GuestLinkRequestAdmin(admin.ModelAdmin):
    """View only. Decisions are made on the staff screens so they are audit-logged."""

    list_display = ["order", "user", "match_type", "status", "customer_confirmed_at", "reviewed_by"]
    list_filter = ["status", "match_type"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
