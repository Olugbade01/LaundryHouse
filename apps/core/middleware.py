from django.http import HttpResponse


class HealthCheckMiddleware:
    """
    Answers the host's health check at /healthz before anything else runs, so it never
    touches the database (Neon's free plan would never get to sleep) and isn't refused
    by the HTTPS redirect or the allowed-hosts check.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == "/healthz":
            return HttpResponse("ok", content_type="text/plain")
        return self.get_response(request)


class NoCachePrivateMiddleware:
    """
    Adds Cache-Control: no-store, private to responses for authenticated users.
    Prevents browsers and shared caches from storing private order and account pages.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.user.is_authenticated:
            response["Cache-Control"] = "no-store, private"
        return response

class ServerHeaderMiddleware:
    """
    Removes the Server header from every response.

    Gunicorn sets 'Server: gunicorn' and has no built-in flag to suppress it.
    Removing it here means visitors see no software name at all, which is the
    least information we can expose. The header is not required by HTTP.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.pop("Server", None)
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()",
        )
        return response


class SingleSessionMiddleware:
    """
    Enforces one active session for the owner. On every authenticated request, the
    owner's stored session key is checked against the current session. If they don't
    match, the current session is flushed and the user is redirected to the login page.

    This runs after AuthenticationMiddleware so request.user is populated.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from apps.accounts.roles import is_owner

        if (
            request.user.is_authenticated
            and is_owner(request.user)
            and request.user.active_session_key
            and request.session.session_key
            and request.user.active_session_key != request.session.session_key
        ):
            from django.contrib.auth import logout
            from django.contrib import messages

            logout(request)
            messages.warning(
                request,
                "You have been logged out because your account was opened on another device.",
            )
            from django.shortcuts import redirect
            return redirect("login")

        return self.get_response(request)
