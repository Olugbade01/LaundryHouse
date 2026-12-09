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
