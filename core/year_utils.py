"""Helpers for academic-year scoping across views."""

from core.models import AcademicYear


def get_active_year(request):
    """Return the AcademicYear selected in the session, or the current one."""
    session_id = request.session.get("active_year_id")
    if session_id:
        ay = AcademicYear.objects.filter(pk=session_id).first()
        if ay:
            return ay
    return (
        AcademicYear.objects.filter(is_current=True).first()
        or AcademicYear.objects.order_by("-start_date").first()
    )


def year_classes_qs(request):
    """Return a ClassGroup queryset filtered to the active academic year."""
    from students.models import ClassGroup

    qs = ClassGroup.objects.order_by("year_group", "name")
    ay = get_active_year(request)
    if ay:
        qs = qs.filter(academic_year=ay)
    return qs
