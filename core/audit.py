"""Audit trail helpers — log security-sensitive actions."""

import threading
from typing import Any, Optional

from django.contrib.auth.models import AnonymousUser

_local = threading.local()


class AuditAction:
    ASSESSMENT_CREATE = "assessment.create"
    EVIDENCE_VIEW = "evidence.view"
    EVIDENCE_DELETE = "evidence.delete"
    EHCP_VIEW = "ehcp.view"
    EHCP_EXPORT = "ehcp.export"
    EHCP_DELETE = "ehcp.delete"
    ROLE_CHANGE = "staff.role_change"
    SSO_LOGIN = "auth.sso_login"
    LOGIN = "auth.login"
    LOGOUT = "auth.logout"


def set_current_request(request) -> None:
    """Store the current request for signal handlers."""
    _local.request = request


def get_current_request():
    return getattr(_local, "request", None)


def _client_ip(request) -> Optional[str]:
    if not request:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def log_audit(
    action: str,
    *,
    user=None,
    object_type: str = "",
    object_id: str = "",
    object_repr: str = "",
    student_id: Optional[int] = None,
    details: Optional[dict[str, Any]] = None,
    request=None,
) -> None:
    """Write an audit log entry. Failures are swallowed so logging never breaks the app."""
    from core.models import AuditLog

    req = request or get_current_request()
    if user is None and req is not None:
        user = getattr(req, "user", None)
    if isinstance(user, AnonymousUser):
        user = None

    try:
        AuditLog.objects.create(
            user=user,
            action=action,
            object_type=object_type[:50],
            object_id=str(object_id)[:50] if object_id else "",
            object_repr=object_repr[:255],
            student_id=student_id,
            details=details or {},
            ip_address=_client_ip(req),
            user_agent=(req.META.get("HTTP_USER_AGENT", "")[:255] if req else ""),
        )
    except Exception:
        import logging

        logging.getLogger("django.security").exception(
            "Failed to write audit log for action %s", action
        )
