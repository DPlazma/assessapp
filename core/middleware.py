"""Middleware to make the current request available to audit signal handlers."""


class AuditRequestMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from core.audit import set_current_request

        set_current_request(request)
        try:
            return self.get_response(request)
        finally:
            set_current_request(None)
