from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.audit.services import record
from apps.core.ratelimit import client_ip, is_rate_limited

from . import services
from .forms import RegisterForm, ResendCodeForm, VerifyEmailForm
from .models import normalize_email

# Request limits, per IP address or per email address, per hour.
RESET_LIMIT_PER_IP = 10
RESET_LIMIT_PER_EMAIL = 3
REGISTER_LIMIT_PER_IP = 10
VERIFY_LIMIT_PER_IP = 20
RESEND_LIMIT_PER_EMAIL = 3
HOUR = 60 * 60
LOGIN_BACKEND = "apps.accounts.backends.VerifiedEmailBackend"


def _too_many(request):
    return render(request, "too_many_requests.html", status=429)


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        # Django's LoginView adds `site`/`site_name` (the Sites framework), which
        # shadow the shop's SiteProfile context processor on this one page.
        # Drop them so the business details (tagline, links) show here too.
        context = super().get_context_data(**kwargs)
        context.pop("site", None)
        context.pop("site_name", None)
        return context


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
        user = form.user
        # Opening the emailed link proves they own the address, so it now counts as verified.
        if user.email_verified_at is None:
            user.email_verified_at = timezone.now()
            user.save(update_fields=["email_verified_at"])
        record("auth.password_reset", actor=user, obj=user, request=self.request)
        return response


def register(request):
    """Customer sign-up. The account can't log in until the emailed code is entered."""
    if request.user.is_authenticated:
        return redirect("home")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if is_rate_limited(f"register-ip:{client_ip(request)}", REGISTER_LIMIT_PER_IP, HOUR):
            return _too_many(request)
        data = form.cleaned_data
        try:
            services.register_customer(full_name=data["full_name"], email=data["email"], phone=data["phone"],
                                       password=data["password1"], request=request)
        except ValidationError as exc:
            form.add_error("email", exc)
        else:
            request.session["verify_email"] = data["email"]
            messages.success(request, f"We've emailed a 6-digit code to {data['email']}.")
            return redirect("verify_email")
    return render(request, "accounts/register.html", {"form": form})


def verify_email(request):
    form = VerifyEmailForm(request.POST or None, initial={"email": request.session.get("verify_email", "")})
    if request.method == "POST" and form.is_valid():
        if is_rate_limited(f"verify-ip:{client_ip(request)}", VERIFY_LIMIT_PER_IP, HOUR):
            return _too_many(request)
        try:
            user = services.verify_email_code(form.cleaned_data["email"], form.cleaned_data["code"],
                                              request=request)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            request.session.pop("verify_email", None)
            login(request, user, backend=LOGIN_BACKEND)
            messages.success(request, "Your email is verified. Welcome!")
            return redirect("portal:start")
    return render(request, "accounts/verify_email.html", {"form": form})


def resend_code(request):
    form = ResendCodeForm(request.POST or None, initial={"email": request.session.get("verify_email", "")})
    if request.method == "POST" and form.is_valid():
        email = normalize_email(form.cleaned_data["email"])
        if (is_rate_limited(f"resend-ip:{client_ip(request)}", RESET_LIMIT_PER_IP, HOUR)
                or is_rate_limited(f"resend-email:{email}", RESEND_LIMIT_PER_EMAIL, HOUR)):
            return _too_many(request)
        services.resend_email_code(email)
        request.session["verify_email"] = email
        # Same message whether or not the account exists.
        messages.info(request, "If that email has an account waiting to be verified, we've sent a new code.")
        return redirect("verify_email")
    return render(request, "accounts/resend_code.html", {"form": form})
