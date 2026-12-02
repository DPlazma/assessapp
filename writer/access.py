"""Access helpers for the EOY report writer."""

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone

from staff.models import ClassAssignment, ClassCover


def _profile(user):
    return getattr(user, "staffprofile", None) if user else None


def can_manage_templates(user):
    """SLT and pathway leads can manage report templates."""
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    profile = _profile(user)
    return bool(profile and (profile.is_slt or profile.is_pathway_lead))


def can_use_writer(user):
    return bool(user and user.is_authenticated and user.is_active)


def can_approve_report(user, report):
    """Pathway lead for the student's pathway, or SLT."""
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    profile = _profile(user)
    if not profile:
        return False
    if profile.is_slt:
        return True
    if profile.is_pathway_lead and profile.lead_pathway:
        return report.student.pathway == profile.lead_pathway
    return False


def can_edit_report(user, report):
    """Authors, teachers of the student's class, pathway lead, or SLT."""
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    if report.status == report.STATUS_APPROVED and not can_approve_report(user, report):
        return False
    profile = _profile(user)
    if profile and profile.is_slt:
        return True
    if profile and profile.is_pathway_lead and profile.lead_pathway:
        if report.student.pathway == profile.lead_pathway:
            return True
    if report.authors.filter(pk=user.pk).exists():
        return True
    if report.created_by_id == user.pk:
        return True
    return _user_teaches_student(user, report.student)


def _user_teaches_student(user, student):
    """True if user has an active class assignment/cover for the student's class."""
    cg = student.class_group
    if not cg:
        return False
    if ClassAssignment.objects.filter(user=user, class_group=cg).exists():
        return True
    today = timezone.now().date()
    return ClassCover.objects.filter(
        user=user,
        class_group=cg,
        start_date__lte=today,
        end_date__gte=today,
    ).exists()


def visible_reports_qs(user, year=None):
    """Reports the user can see in the draft list."""
    from writer.models import StudentReport

    qs = StudentReport.objects.select_related(
        "student", "student__class_group", "template", "academic_year"
    )
    if year:
        qs = qs.filter(academic_year=year)
    if not user or not user.is_authenticated:
        return qs.none()
    if user.is_superuser:
        return qs
    profile = _profile(user)
    if profile and profile.is_slt:
        return qs
    if profile and profile.is_pathway_lead and profile.lead_pathway:
        return qs.filter(student__pathway=profile.lead_pathway)

    today = timezone.now().date()
    class_ids = set(
        ClassAssignment.objects.filter(user=user).values_list("class_group_id", flat=True)
    )
    class_ids |= set(
        ClassCover.objects.filter(
            user=user, start_date__lte=today, end_date__gte=today
        ).values_list("class_group_id", flat=True)
    )
    return qs.filter(
        Q(authors=user)
        | Q(created_by=user)
        | Q(student__class_group_id__in=class_ids)
    ).distinct()


def author_candidates():
    """Active staff users for co-author pickers."""
    User = get_user_model()
    return list(
        User.objects.filter(is_active=True)
        .exclude(username="AnonymousUser")
        .order_by("last_name", "first_name", "username")
    )
