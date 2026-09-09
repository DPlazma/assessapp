"""
Dashboard widget registry.

Each widget is a dict with:
    id          – unique slug
    title       – display name
    icon        – Bootstrap Icons class
    description – short blurb for the gallery
    template    – path to the partial template
    default     – whether it's visible by default
    size        – default size: 'sm' (1 col), 'md' (2 cols), 'lg' (full row)
    min_size    – smallest allowed size
    max_size    – largest allowed size
    fetch       – callable(request, context) → dict of extra template context
    category    – widget category for visual grouping (data/people/activity/targets/actions)

Size order: sm < md < lg.  Users cycle through allowed sizes.

Role groups:
    teacher   – Teacher, TA, HLTA
    lead      – Subject Lead / Pathway Lead
    slt       – Senior Leadership Team (+ Governors)
"""

from django.db.models import Count, Q
from django.utils import timezone

from core.year_utils import get_active_year as _get_active_year

# ── Category colours (used for left-border on cards) ────────────────
CATEGORY_COLOURS = {
    "data": "#0d6efd",      # blue
    "people": "#198754",     # green
    "activity": "#6f42c1",   # purple
    "targets": "#fd7e14",    # orange
    "actions": "#20c997",    # teal
}

# ── Role group helper ──────────────────────────────────────────────

def get_role_group(user):
    """Return the role group: 'slt', 'pathway_lead', 'lead', or 'teacher'."""
    profile = getattr(user, "staffprofile", None)
    if not profile:
        return "teacher"
    if profile.is_slt:
        return "slt"
    if getattr(profile, "is_pathway_lead", False):
        return "pathway_lead"
    if profile.is_subject_lead:
        return "lead"
    return "teacher"


# ── Data-fetching helpers ───────────────────────────────────────────

def _fetch_class_overview(request, ctx):
    """Counts for the stat cards: students, assessments this term, evidence."""
    from assessments.models import AssessmentRecord
    from evidence.models import Evidence
    from core.models import Term

    students = ctx.get("students", [])
    student_ids = [s.pk for s in students] if students else []
    term = Term.get_current()

    assessments_this_term = 0
    evidence_this_term = 0

    if term and student_ids:
        assessments_this_term = AssessmentRecord.objects.filter(
            student_id__in=student_ids,
            assessed_date__gte=term.start_date,
            assessed_date__lte=term.end_date,
        ).count()
        evidence_this_term = Evidence.objects.filter(
            student_links__student_id__in=student_ids,
            captured_date__gte=term.start_date,
            captured_date__lte=term.end_date,
        ).distinct().count()

    return {
        "student_count": len(student_ids),
        "assessments_this_term": assessments_this_term,
        "evidence_this_term": evidence_this_term,
        "current_term": term,
    }


def _fetch_assessment_summary(request, ctx):
    """RAG breakdown across the class (latest record per student+statement)."""
    from assessments.models import AssessmentRecord

    students = ctx.get("students", [])
    student_ids = [s.pk for s in students] if students else []

    counts = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0}
    if student_ids:
        qs = (
            AssessmentRecord.objects.filter(student_id__in=student_ids)
            .values("status")
            .annotate(n=Count("id"))
        )
        for row in qs:
            counts[row["status"]] = row["n"]

    total = sum(counts.values()) or 1
    return {
        "rag_counts": counts,
        "rag_total": total,
        "rag_pcts": {k: round(v / total * 100) for k, v in counts.items()},
    }


def _fetch_recent_activity(request, ctx):
    """Already in main context; just pass through."""
    return {}


def _fetch_ehcp_overview(request, ctx):
    """EHCP target status summary for class students."""
    from evidence.models import EHCPTarget

    students = ctx.get("students", [])
    student_ids = [s.pk for s in students] if students else []

    targets = []
    status_counts = {}
    if student_ids:
        targets = list(
            EHCPTarget.objects.filter(student_id__in=student_ids)
            .select_related("student")
            .order_by("student__last_name", "status")[:20]
        )
        status_counts = dict(
            EHCPTarget.objects.filter(student_id__in=student_ids)
            .values_list("status")
            .annotate(n=Count("id"))
            .order_by()
        )

    return {
        "ehcp_targets": targets,
        "ehcp_status_counts": status_counts,
        "ehcp_total": sum(status_counts.values()) if status_counts else 0,
    }


def _fetch_evidence_stats(request, ctx):
    """Evidence uploaded this term by type."""
    from evidence.models import Evidence
    from core.models import Term

    students = ctx.get("students", [])
    student_ids = [s.pk for s in students] if students else []
    term = Term.get_current()

    by_type = {}
    total = 0
    if term and student_ids:
        rows = (
            Evidence.objects.filter(
                student_links__student_id__in=student_ids,
                captured_date__gte=term.start_date,
                captured_date__lte=term.end_date,
            )
            .distinct()
            .values("evidence_type")
            .annotate(n=Count("id"))
        )
        by_type = {r["evidence_type"]: r["n"] for r in rows}
        total = sum(by_type.values())

    return {"evidence_by_type": by_type, "evidence_total": total}


def _fetch_upcoming_reviews(request, ctx):
    """EHCP targets due for review in the next 30 days."""
    from evidence.models import EHCPTarget

    students = ctx.get("students", [])
    student_ids = [s.pk for s in students] if students else []
    today = timezone.now().date()

    upcoming = []
    if student_ids:
        upcoming = list(
            EHCPTarget.objects.filter(
                student_id__in=student_ids,
                review_date__gte=today,
                review_date__lte=today + timezone.timedelta(days=30),
            )
            .exclude(status__in=["MET", "EXCEEDED"])
            .select_related("student")
            .order_by("review_date")[:10]
        )

    return {"upcoming_reviews": upcoming}


def _fetch_assessment_gaps(request, ctx):
    """Students with fewest assessment records this term."""
    from assessments.models import AssessmentRecord
    from core.models import Term

    students = ctx.get("students", [])
    term = Term.get_current()

    gaps = []
    if students and term:
        student_ids = [s.pk for s in students]
        counts = dict(
            AssessmentRecord.objects.filter(
                student_id__in=student_ids,
                assessed_date__gte=term.start_date,
                assessed_date__lte=term.end_date,
            )
            .values_list("student_id")
            .annotate(n=Count("id"))
            .order_by()
        )
        gaps = sorted(
            [(s, counts.get(s.pk, 0)) for s in students],
            key=lambda x: x[1],
        )[:5]

    return {"assessment_gaps": gaps}


def _fetch_notifications(request, ctx):
    """Latest unread notifications for the user."""
    from notifications.models import Notification

    notifs = list(
        Notification.objects.filter(
            recipient=request.user,
            is_read=False,
            is_dismissed=False,
        ).order_by("-created_at")[:5]
    )
    return {"dashboard_notifications": notifs}


def _fetch_quick_actions(request, ctx):
    """Build role-aware quick action links."""
    role_group = get_role_group(request.user)
    return {"role_group": role_group}


def _fetch_my_class(request, ctx):
    """Role-aware student-list widget.

    - teacher / TA / HLTA / subject_lead → their assigned class (or covered class)
    - pathway_lead                       → all classes in their pathway, grouped
    - SLT                                → all 4 pathways, grouped (collapsible)
    """
    from students.models import ClassGroup, PATHWAY_CHOICES

    user = request.user
    profile = getattr(user, "staffprofile", None)
    role_group = get_role_group(user)
    active_class = ctx.get("active_class")
    active_year = _get_active_year(request)

    pathway_label_map = dict(PATHWAY_CHOICES)

    if active_class:
        return {
            "view_mode": "class",
            "pathway_groups": [],
        }

    if role_group == "slt":
        pathways_to_show = [code for code, _ in PATHWAY_CHOICES]
    elif role_group == "pathway_lead" and profile and profile.lead_pathway:
        pathways_to_show = [profile.lead_pathway]
    else:
        return {"view_mode": "empty", "pathway_groups": []}

    pathway_groups = []
    for code in pathways_to_show:
        classes = ClassGroup.objects.filter(pathway=code)
        if active_year:
            classes = classes.filter(academic_year=active_year)
        classes = classes.order_by("phase", "name")
        class_rows = []
        total_students = 0
        for cg in classes:
            count = cg.active_students().count()
            total_students += count
            class_rows.append({
                "cg": cg,
                "student_count": count,
            })
        if class_rows or role_group == "slt":
            pathway_groups.append({
                "code": code,
                "label": pathway_label_map.get(code, code),
                "classes": class_rows,
                "total_students": total_students,
            })

    return {
        "view_mode": "pathways",
        "pathway_groups": pathway_groups,
    }


def _fetch_covering(request, ctx):
    return {}


def _fetch_school_overview(request, ctx):
    """Whole-school stats for SLT/leads: total students, classes, staff activity."""
    from students.models import Student, ClassGroup
    from assessments.models import AssessmentRecord
    from evidence.models import Evidence
    from core.models import Term
    from django.contrib.auth import get_user_model

    User = get_user_model()
    term = Term.get_current()
    active_year = _get_active_year(request)

    from students.models import ClassMembership
    student_qs = Student.objects.filter(is_active=True)
    class_qs = ClassGroup.objects.all()
    if active_year:
        class_qs = class_qs.filter(academic_year=active_year)
        student_qs = student_qs.filter(
            class_memberships__class_group__academic_year=active_year
        ).distinct()
    total_students = student_qs.count()
    total_classes = class_qs.count()

    assessments_school = 0
    evidence_school = 0
    active_assessors = 0
    if term:
        assessments_school = AssessmentRecord.objects.filter(
            assessed_date__gte=term.start_date,
            assessed_date__lte=term.end_date,
        ).count()
        evidence_school = Evidence.objects.filter(
            captured_date__gte=term.start_date,
            captured_date__lte=term.end_date,
        ).count()
        active_assessors = (
            AssessmentRecord.objects.filter(
                assessed_date__gte=term.start_date,
                assessed_date__lte=term.end_date,
            )
            .values("assessed_by")
            .distinct()
            .count()
        )

    return {
        "total_students": total_students,
        "total_classes": total_classes,
        "assessments_school": assessments_school,
        "evidence_school": evidence_school,
        "active_assessors": active_assessors,
        "current_term": term,
    }


def _fetch_my_subjects(request, ctx):
    """Cross-class data for the subjects a lead is responsible for."""
    from staff.models import SubjectLead
    from assessments.models import AssessmentRecord, AssessmentArea
    from core.models import Term

    user = request.user
    term = Term.get_current()
    lead_subjects = list(
        SubjectLead.objects.filter(user=user)
        .select_related("subject")
        .values_list("subject__id", "subject__name", named=True)
    )

    subjects_data = []
    for row in lead_subjects:
        subj_id, subj_name = row.subject__id, row.subject__name
        # Count areas, students assessed, latest statuses
        area_count = AssessmentArea.objects.filter(subject_id=subj_id).count()

        counts = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0}
        total_records = 0
        if term:
            qs = (
                AssessmentRecord.objects.filter(
                    statement__area__subject_id=subj_id,
                    assessed_date__gte=term.start_date,
                    assessed_date__lte=term.end_date,
                )
                .values("status")
                .annotate(n=Count("id"))
            )
            for r in qs:
                counts[r["status"]] = r["n"]
            total_records = sum(counts.values())

        t = total_records or 1
        subjects_data.append({
            "id": subj_id,
            "name": subj_name,
            "area_count": area_count,
            "counts": counts,
            "total": total_records,
            "pcts": {k: round(v / t * 100) for k, v in counts.items()},
        })

    return {"lead_subjects": subjects_data}


def _fetch_attention(request, ctx):
    """Role-specific attention items with clickable links and contextual numbers.

    Each item shape:
        {icon, colour, text, detail, pct, link}
    `detail` is a short denominator/context string (e.g. "of 24 in class").
    `pct` is an integer 0-100 used to render a small progress bar.
    """
    from django.urls import reverse
    from evidence.models import EHCPTarget
    from staff.models import ClassCover

    user = request.user
    role_group = get_role_group(user)
    today = timezone.now().date()
    items = []

    students = ctx.get("students", [])
    student_ids = [s.pk for s in students] if students else []
    active_class = ctx.get("active_class")

    # ── EHCP reviews due within 14 days ───────────────────────────
    if student_ids:
        active_targets_qs = EHCPTarget.objects.filter(
            student_id__in=student_ids,
        ).exclude(status__in=["MET", "EXCEEDED"])
        total_ehcp = active_targets_qs.count()
        due_qs = active_targets_qs.filter(
            review_date__lte=today + timezone.timedelta(days=14),
            review_date__gte=today - timezone.timedelta(days=30),
        )
        overdue = due_qs.count()
        if overdue:
            sample = due_qs.select_related("student").order_by("review_date").first()
            link = (
                reverse("evidence:ehcp_overview", args=[sample.student_id])
                if sample else "#"
            )
            items.append({
                "icon": "bi-exclamation-triangle-fill",
                "colour": "warning",
                "text": f"{overdue} EHCP review{'s' if overdue != 1 else ''} due soon",
                "detail": (
                    f"of {total_ehcp} active target{'s' if total_ehcp != 1 else ''}"
                    if total_ehcp else None
                ),
                "pct": round(overdue / total_ehcp * 100) if total_ehcp else None,
                "link": link,
            })

    # ── Students with zero assessments this term ──────────────────
    if student_ids:
        from assessments.models import AssessmentRecord
        from core.models import Term
        term = Term.get_current()
        if term:
            assessed_ids = set(
                AssessmentRecord.objects.filter(
                    student_id__in=student_ids,
                    assessed_date__gte=term.start_date,
                    assessed_date__lte=term.end_date,
                ).values_list("student_id", flat=True)
            )
            total = len(student_ids)
            unassessed = total - len(assessed_ids & set(student_ids))
            if unassessed:
                link = (
                    reverse("assessments:class_progress", args=[active_class.pk])
                    if active_class else "#"
                )
                items.append({
                    "icon": "bi-person-exclamation",
                    "colour": "danger",
                    "text": f"{unassessed} student{'s' if unassessed != 1 else ''} not yet assessed this term",
                    "detail": f"of {total} in class",
                    "pct": round(unassessed / total * 100) if total else None,
                    "link": link,
                })

    # ── Currently covering a class (teacher/TA) ───────────────────
    if role_group == "teacher":
        covers_today = ClassCover.objects.filter(
            user=user, start_date__lte=today, end_date__gte=today,
        ).select_related("class_group")
        for cover in covers_today:
            items.append({
                "icon": "bi-arrow-left-right",
                "colour": "info",
                "text": f"Covering {cover.class_group.name} today",
                "detail": None,
                "pct": None,
                "link": reverse("staff:cover_class"),
            })

    # ── SLT: school-wide unassessed students ──────────────────────
    if role_group == "slt":
        from students.models import Student
        from assessments.models import AssessmentRecord
        from core.models import Term
        term = Term.get_current()
        if term:
            all_active = Student.objects.filter(is_active=True).count()
            assessed_all = (
                AssessmentRecord.objects.filter(
                    assessed_date__gte=term.start_date,
                    assessed_date__lte=term.end_date,
                )
                .values("student_id")
                .distinct()
                .count()
            )
            gap = all_active - assessed_all
            if gap > 0:
                items.append({
                    "icon": "bi-people-fill",
                    "colour": "warning",
                    "text": f"{gap} student{'s' if gap != 1 else ''} not assessed this term",
                    "detail": f"of {all_active} school-wide",
                    "pct": round(gap / all_active * 100) if all_active else None,
                    "link": reverse("assessments:school_progress"),
                })

    return {"attention_items": items}


def _fetch_class_progress(request, ctx):
    """Per-area NEDS breakdown for the class, for dashboard widget."""
    from assessments.models import (
        AssessmentArea, AssessmentRecord, FrameworkAssignment,
    )

    active_class = ctx.get("active_class")
    students = ctx.get("students", [])
    student_ids = [s.pk for s in students] if students else []

    if not active_class or not student_ids:
        return {"cp_areas": [], "cp_class": active_class}

    # Frameworks assigned to this class
    fw_ids = set(
        FrameworkAssignment.objects.filter(
            class_group=active_class, framework__is_active=True
        ).values_list("framework_id", flat=True)
    )

    if fw_ids:
        areas = AssessmentArea.objects.filter(
            framework_id__in=fw_ids
        ).select_related("subject").prefetch_related("statements")
    else:
        areas = AssessmentArea.objects.filter(
            framework__is_active=True
        ).select_related("subject").prefetch_related("statements")

    # Latest status per student+statement
    from django.db.models import Max
    latest_qs = (
        AssessmentRecord.objects.filter(student_id__in=student_ids)
        .values("student_id", "statement_id")
        .annotate(latest_id=Max("id"))
    )
    latest_ids = [r["latest_id"] for r in latest_qs]
    status_lookup = {}
    if latest_ids:
        for rec in AssessmentRecord.objects.filter(id__in=latest_ids).values(
            "student_id", "statement_id", "status"
        ):
            status_lookup[(rec["student_id"], rec["statement_id"])] = rec["status"]

    cp_areas = []
    for area in areas:
        stmt_ids = [s.pk for s in area.statements.all()]
        if not stmt_ids:
            continue
        counts = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0}
        total = len(stmt_ids) * len(student_ids)
        for sid in student_ids:
            for stid in stmt_ids:
                st = status_lookup.get((sid, stid), "NYA")
                counts[st] += 1
        t = total or 1
        cp_areas.append({
            "name": area.name,
            "subject": area.subject.name,
            "counts": counts,
            "total": total,
            "pcts": {k: round(v / t * 100) for k, v in counts.items()},
        })

    return {"cp_areas": cp_areas[:8], "cp_class": active_class}


def _fetch_ai_insights(request, ctx):
    """AI assessment insights for each class the user is responsible for."""
    from core.models import AISettings, ClassInsight

    ai = AISettings.load()
    ai_enabled = ai.enabled and ai.provider != "none"

    # Classes the user teaches or is currently covering (deduped, ordered)
    classes = []
    seen = set()
    for cg in list(ctx.get("assigned_classes", [])) + list(ctx.get("covered_classes", [])):
        if cg.pk not in seen:
            seen.add(cg.pk)
            classes.append(cg)

    insight_map = {}
    if classes:
        insight_map = {
            ci.class_group_id: ci
            for ci in ClassInsight.objects.filter(class_group_id__in=seen)
            .select_related("generated_by")
        }

    insight_classes = [
        {"class_group": cg, "insight": insight_map.get(cg.pk)}
        for cg in classes
    ]

    return {
        "ai_enabled": ai_enabled,
        "insight_classes": insight_classes,
    }


# ── Widget Registry ─────────────────────────────────────────────────

SIZE_ORDER = ["sm", "md", "lg"]

WIDGET_REGISTRY = [
    {
        "id": "school_overview",
        "title": "School Overview",
        "icon": "bi-building",
        "description": "Whole-school stats: students, assessments & staff activity.",
        "template": "core/widgets/school_overview.html",
        "default": True,
        "size": "lg",
        "min_size": "md",
        "max_size": "lg",
        "fetch": _fetch_school_overview,
        "category": "data",
        "roles": ["slt"],
    },
    {
        "id": "attention_banner",
        "title": "Attention Needed",
        "icon": "bi-exclamation-circle",
        "description": "Items that need your attention: reviews, gaps, covers.",
        "template": "core/widgets/attention_banner.html",
        "default": True,
        "size": "lg",
        "min_size": "md",
        "max_size": "lg",
        "fetch": _fetch_attention,
        "category": "targets",
        "roles": ["teacher", "lead", "slt"],
    },
    {
        "id": "class_overview",
        "title": "Class Overview",
        "icon": "bi-speedometer2",
        "description": "Key stats: students, assessments & evidence this term.",
        "template": "core/widgets/class_overview.html",
        "default": True,
        "size": "lg",
        "min_size": "md",
        "max_size": "lg",
        "fetch": _fetch_class_overview,
        "category": "data",
        "roles": ["teacher", "lead", "slt"],
    },
    {
        "id": "my_subjects",
        "title": "My Subjects",
        "icon": "bi-journal-bookmark",
        "description": "Cross-class overview for your subjects.",
        "template": "core/widgets/my_subjects.html",
        "default": True,
        "size": "md",
        "min_size": "sm",
        "max_size": "lg",
        "fetch": _fetch_my_subjects,
        "category": "data",
        "roles": ["lead"],
    },
    {
        "id": "my_class",
        "title": "My Class",
        "icon": "bi-people-fill",
        "description": "Your student list with quick links.",
        "template": "core/widgets/my_class.html",
        "default": True,
        "size": "md",
        "min_size": "md",
        "max_size": "lg",
        "fetch": _fetch_my_class,
        "category": "people",
        "roles": ["teacher", "lead", "slt"],
    },
    {
        "id": "assessment_summary",
        "title": "Assessment Summary",
        "icon": "bi-pie-chart-fill",
        "description": "RAG status breakdown across your class.",
        "template": "core/widgets/assessment_summary.html",
        "default": True,
        "size": "sm",
        "min_size": "sm",
        "max_size": "lg",
        "fetch": _fetch_assessment_summary,
        "category": "data",
        "roles": ["teacher", "lead", "slt"],
    },
    {
        "id": "quick_actions",
        "title": "Quick Actions",
        "icon": "bi-lightning-charge",
        "description": "Shortcuts to common tasks.",
        "template": "core/widgets/quick_actions.html",
        "default": True,
        "size": "sm",
        "min_size": "sm",
        "max_size": "sm",
        "fetch": _fetch_quick_actions,
        "category": "actions",
        "roles": ["teacher", "lead", "slt"],
    },
    {
        "id": "class_progress",
        "title": "Class Progress",
        "icon": "bi-bar-chart-line",
        "description": "Assessment progress breakdown for your class by area.",
        "template": "core/widgets/class_progress.html",
        "default": True,
        "size": "lg",
        "min_size": "md",
        "max_size": "lg",
        "fetch": _fetch_class_progress,
        "category": "data",
        "roles": ["teacher", "lead", "slt"],
    },
    {
        "id": "ai_insights",
        "title": "AI Insights",
        "icon": "bi-stars",
        "description": "AI-generated assessment gaps & focus areas for your class.",
        "template": "core/widgets/ai_insights.html",
        "default": True,
        "size": "md",
        "min_size": "sm",
        "max_size": "lg",
        "fetch": _fetch_ai_insights,
        "category": "data",
        "roles": ["teacher", "lead", "slt"],
    },
    {
        "id": "recent_activity",
        "title": "Recent Activity",
        "icon": "bi-clock-history",
        "description": "Your latest assessment recordings.",
        "template": "core/widgets/recent_activity.html",
        "default": True,
        "size": "sm",
        "min_size": "sm",
        "max_size": "md",
        "fetch": _fetch_recent_activity,
        "category": "activity",
        "roles": ["teacher", "lead", "slt"],
    },
    {
        "id": "ehcp_overview",
        "title": "EHCP Targets",
        "icon": "bi-bullseye",
        "description": "EHCP target status summary for your class.",
        "template": "core/widgets/ehcp_overview.html",
        "default": True,
        "size": "sm",
        "min_size": "sm",
        "max_size": "lg",
        "fetch": _fetch_ehcp_overview,
        "category": "targets",
        "roles": ["teacher", "lead", "slt"],
    },
    {
        "id": "evidence_stats",
        "title": "Evidence This Term",
        "icon": "bi-camera-video",
        "description": "Evidence capture stats for the current term.",
        "template": "core/widgets/evidence_stats.html",
        "default": False,
        "size": "sm",
        "min_size": "sm",
        "max_size": "md",
        "fetch": _fetch_evidence_stats,
        "category": "data",
        "roles": ["teacher", "lead", "slt"],
    },
    {
        "id": "covering",
        "title": "Currently Covering",
        "icon": "bi-arrow-left-right",
        "description": "Classes you are currently covering.",
        "template": "core/widgets/covering.html",
        "default": True,
        "size": "sm",
        "min_size": "sm",
        "max_size": "sm",
        "fetch": _fetch_covering,
        "category": "people",
        "roles": ["teacher", "lead"],
    },
    {
        "id": "upcoming_reviews",
        "title": "Upcoming Reviews",
        "icon": "bi-calendar-event",
        "description": "EHCP targets due for review soon.",
        "template": "core/widgets/upcoming_reviews.html",
        "default": False,
        "size": "sm",
        "min_size": "sm",
        "max_size": "md",
        "fetch": _fetch_upcoming_reviews,
        "category": "targets",
        "roles": ["teacher", "lead", "slt"],
    },
    {
        "id": "assessment_gaps",
        "title": "Assessment Gaps",
        "icon": "bi-exclamation-triangle",
        "description": "Students with fewest assessments this term.",
        "template": "core/widgets/assessment_gaps.html",
        "default": False,
        "size": "sm",
        "min_size": "sm",
        "max_size": "md",
        "fetch": _fetch_assessment_gaps,
        "category": "targets",
        "roles": ["teacher", "lead", "slt"],
    },
    {
        "id": "notifications_widget",
        "title": "Notifications",
        "icon": "bi-bell",
        "description": "Your latest unread notifications.",
        "template": "core/widgets/notifications_widget.html",
        "default": False,
        "size": "sm",
        "min_size": "sm",
        "max_size": "sm",
        "fetch": _fetch_notifications,
        "category": "activity",
        "roles": ["teacher", "lead", "slt"],
    },
]

WIDGET_MAP = {w["id"]: w for w in WIDGET_REGISTRY}

DEFAULT_LAYOUT = [
    {"widget_id": w["id"], "visible": w["default"], "size": w["size"]}
    for w in WIDGET_REGISTRY
]


# ── Role-based default layouts ──────────────────────────────────────

# Which widgets are visible by default for each role group.
# Pathway/Subject Leads also teach classes, so they get the full teacher set
# plus their lead-specific extras. SLT gets a stripped-down, school-wide view.
_TEACHER_DEFAULTS = {
    "school_overview": False,
    "attention_banner": True,
    "class_overview": True,
    "my_subjects": False,
    "my_class": True,
    "assessment_summary": True,
    "quick_actions": True,
    "class_progress": True,
    "ai_insights": True,
    "recent_activity": True,
    "ehcp_overview": True,
    "evidence_stats": False,
    "covering": True,
    "upcoming_reviews": True,
    "assessment_gaps": True,
    "notifications_widget": False,
}

_ROLE_DEFAULTS = {
    "teacher": _TEACHER_DEFAULTS,
    # Subject Lead = teacher + My Subjects
    "lead": {**_TEACHER_DEFAULTS, "my_subjects": True},
    # Pathway Lead = teacher (extras already covered: recent_activity, assessment_gaps)
    "pathway_lead": {**_TEACHER_DEFAULTS},
    # SLT = whole-school summary only; no per-class noise
    "slt": {
        "school_overview": False,
        "attention_banner": False,
        "class_overview": False,
        "my_subjects": False,
        "my_class": False,
        "assessment_summary": True,
        "quick_actions": True,
        "class_progress": False,
        "ai_insights": False,
        "recent_activity": False,
        "ehcp_overview": False,
        "evidence_stats": False,
        "covering": False,
        "upcoming_reviews": False,
        "assessment_gaps": True,
        "notifications_widget": False,
    },
}


def get_role_default_layout(role_group):
    """Build the default widget layout for a given role group."""
    defaults = _ROLE_DEFAULTS.get(role_group, _ROLE_DEFAULTS["teacher"])
    layout = []
    for w in WIDGET_REGISTRY:
        visible = defaults.get(w["id"], w["default"])
        layout.append({
            "widget_id": w["id"],
            "visible": visible,
            "size": w["size"],
        })
    return layout


def get_user_layout(user):
    """Return the ordered widget layout for a user, back-filling any new widgets."""
    from .models import DashboardPreference

    role_group = get_role_group(user)
    default_layout = get_role_default_layout(role_group)

    pref, created = DashboardPreference.objects.get_or_create(
        user=user, defaults={"widget_layout": default_layout}
    )

    # If freshly created, return the role-based defaults
    if created:
        return default_layout

    layout = pref.widget_layout or []

    # Back-fill any widgets added since the user last saved
    existing_ids = {item["widget_id"] for item in layout}
    role_defaults = _ROLE_DEFAULTS.get(role_group, _ROLE_DEFAULTS["teacher"])
    for w in WIDGET_REGISTRY:
        if w["id"] not in existing_ids:
            visible = role_defaults.get(w["id"], w["default"])
            layout.append({"widget_id": w["id"], "visible": visible, "size": w["size"]})

    # Remove widgets that no longer exist in registry, back-fill missing size
    clean = []
    for item in layout:
        wid = item["widget_id"]
        if wid not in WIDGET_MAP:
            continue
        if "size" not in item:
            item["size"] = WIDGET_MAP[wid]["size"]
        # Clamp to allowed range
        w_def = WIDGET_MAP[wid]
        min_idx = SIZE_ORDER.index(w_def["min_size"])
        max_idx = SIZE_ORDER.index(w_def["max_size"])
        cur_idx = SIZE_ORDER.index(item["size"]) if item["size"] in SIZE_ORDER else min_idx
        item["size"] = SIZE_ORDER[max(min_idx, min(max_idx, cur_idx))]
        clean.append(item)

    return clean
