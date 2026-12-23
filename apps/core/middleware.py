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
