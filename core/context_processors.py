from core.models import AcademicYear


def staff_role(request):
    """Add staff role flags to every template context."""
    user = getattr(request, "user", None)
    if user and user.is_authenticated:
        profile = getattr(user, "staffprofile", None)
        return {
            "is_slt": profile.is_slt if profile else False,
            "is_subject_lead": profile.is_subject_lead if profile else False,
            "is_pathway_lead": profile.is_pathway_lead if profile else False,
            "is_lead": (
                (profile.is_subject_lead or profile.is_pathway_lead) if profile else False
            ),
        }
    return {
        "is_slt": False,
        "is_subject_lead": False,
        "is_pathway_lead": False,
        "is_lead": False,
    }


def active_academic_year(request):
    """Inject the selected academic year into every template.

    Reads ``active_year_id`` from the session.  Falls back to the year
    marked ``is_current=True``, then to the most recent year by start_date.
    All years are also provided for the navbar dropdown.
    """
    all_years = list(AcademicYear.objects.order_by("-start_date"))
    if not all_years:
        return {"active_year": None, "all_academic_years": []}

    active = None
    session_id = request.session.get("active_year_id")
    if session_id:
        active = next((y for y in all_years if y.pk == session_id), None)
    if not active:
        active = next((y for y in all_years if y.is_current), None)
    if not active:
        active = all_years[0]

    return {
        "active_year": active,
        "all_academic_years": all_years,
    }
