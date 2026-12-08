from django.conf import settings
from django.contrib.auth import views as auth_views
from django.shortcuts import render

from apps.audit.services import record
from apps.core.ratelimit import client_ip, is_rate_limited

from .models import normalize_email

# Password reset limits: per IP address and per email address, per hour.
RESET_LIMIT_PER_IP = 10
RESET_LIMIT_PER_EMAIL = 3
HOUR = 60 * 60


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    redirect_authenticated_user = True


class PasswordResetView(auth_views.PasswordResetView):
    """
    Built-in reset, plus rate limits. The page shown is the same whether or not
    the email has an account, so it never reveals who is registered.
    """

    template_name = "accounts/password_reset_form.html"
    email_template_name = "accounts/emails/password_reset_body.txt"
    subject_template_name = "accounts/emails/password_reset_subject.txt"
    extra_email_context = {"business_name": settings.BUSINESS_NAME}

    def form_valid(self, form):
        email = normalize_email(form.cleaned_data["email"])
        ip_blocked = is_rate_limited(f"reset-ip:{client_ip(self.request)}", RESET_LIMIT_PER_IP, HOUR)
        email_blocked = is_rate_limited(f"reset-email:{email}", RESET_LIMIT_PER_EMAIL, HOUR)
        if ip_blocked or email_blocked:
            return render(self.request, "too_many_requests.html", status=429)
        return super().form_valid(form)


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = "accounts/password_reset_confirm.html"

    def form_valid(self, form):
        response = super().form_valid(form)
        record("auth.password_reset", actor=form.user, obj=form.user, request=self.request)
        return response
