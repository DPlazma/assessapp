"""Audit trail signal handlers."""

from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from core.audit import AuditAction, get_current_request, log_audit


@receiver(post_save, sender="assessments.AssessmentRecord")
def audit_assessment_created(sender, instance, created, **kwargs):
    if not created:
        return
    log_audit(
        AuditAction.ASSESSMENT_CREATE,
        user=instance.assessed_by,
        object_type="assessment_record",
        object_id=instance.pk,
        object_repr=str(instance.statement)[:255],
        student_id=instance.student_id,
        details={
            "status": instance.status,
            "statement_id": instance.statement_id,
            "assessed_date": str(instance.assessed_date),
        },
    )


@receiver(pre_save, sender="staff.StaffProfile")
def _cache_staff_role(sender, instance, **kwargs):
    if instance.pk:
        from staff.models import StaffProfile

        try:
            old = StaffProfile.objects.get(pk=instance.pk)
            instance._audit_old_role = old.role  # noqa: SLF001
        except StaffProfile.DoesNotExist:
            instance._audit_old_role = None  # noqa: SLF001
    else:
        instance._audit_old_role = None  # noqa: SLF001


@receiver(post_save, sender="staff.StaffProfile")
def audit_role_change(sender, instance, created, **kwargs):
    old_role = getattr(instance, "_audit_old_role", None)
    if created or old_role is None or old_role == instance.role:
        return
    req = get_current_request()
    details = {
        "user_id": instance.user_id,
        "username": instance.user.username,
        "old_role": old_role,
        "new_role": instance.role,
    }
    if req and req.user.is_authenticated:
        details["changed_by"] = req.user.username
    log_audit(
        AuditAction.ROLE_CHANGE,
        object_type="staff_profile",
        object_id=instance.pk,
        object_repr=instance.user.get_full_name() or instance.user.username,
        details=details,
    )


@receiver(user_logged_in)
def audit_login(sender, request, user, **kwargs):
    action = AuditAction.LOGIN
    details = {}
    backend = (request.session.get("_auth_user_backend") or "") if request else ""
    if "SocialAccountBackend" in backend:
        action = AuditAction.SSO_LOGIN
        details["provider"] = "microsoft"
    log_audit(action, user=user, request=request, details=details)


@receiver(user_logged_out)
def audit_logout(sender, request, user, **kwargs):
    log_audit(AuditAction.LOGOUT, user=user, request=request)


def connect_audit_signals():
    """Called from AppConfig.ready — signals register on import."""
    pass
