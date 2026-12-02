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


def role_can_access_widget(role_group, widget):
    """Whether this role may see the widget (gallery + dashboard).

    Pathway leads inherit widgets that list ``teacher`` (they also teach).
    """
    roles = widget.get("roles")
    if not roles:
        return True
    if role_group in roles:
        return True
    if role_group == "pathway_lead" and "teacher" in roles:
        return True
    return False


STATUS_RANK = {"NYA": 0, "EME": 1, "DEV": 2, "SEC": 3}
STATUS_SHORT = {"NYA": "N", "EME": "E", "DEV": "D", "SEC": "S"}


def _lead_scope_filters(user):
    """Return (student_q, statement_q) Q objects for lead/SLT mark widgets.

    ``statement_q`` is None when not subject-scoped.
    """
    from django.db.models import Q

    role = get_role_group(user)
    profile = getattr(user, "staffprofile", None)
    student_q = Q(is_active=True)
    statement_q = None

    if role == "pathway_lead" and profile and profile.lead_pathway:
        student_q &= Q(pathway=profile.lead_pathway)
    elif role == "lead":
        from staff.models import SubjectLead

        subject_ids = list(
            SubjectLead.objects.filter(user=user).values_list("subject_id", flat=True)
        )
        if subject_ids:
            statement_q = Q(statement__area__subject_id__in=subject_ids)
        else:
            # No subjects assigned — fall back to their class students only
            from staff.models import ClassAssignment

            class_ids = list(
                ClassAssignment.objects.filter(user=user).values_list(
                    "class_group_id", flat=True
                )
            )
            student_q &= Q(class_group_id__in=class_ids) if class_ids else Q(pk__in=[])
    elif role != "slt":
        student_q = Q(pk__in=[])

    return student_q, statement_q


def _gap_full_analysis_url(user):
    """School Progress URL with remit filters pre-selected for the Full analysis link."""
    from urllib.parse import urlencode
    from django.urls import reverse

    role = get_role_group(user)
    profile = getattr(user, "staffprofile", None)
    params = [("gap_mode", "status")]

    if role == "pathway_lead" and profile and profile.lead_pathway:
        params.append(("pathway", profile.lead_pathway))
    elif role == "lead":
        from staff.models import SubjectLead

        for sid in SubjectLead.objects.filter(user=user).values_list(
            "subject_id", flat=True
        ):
            params.append(("subject", sid))

    base = reverse("assessments:school_progress")
    return f"{base}?{urlencode(params)}#school-gap-analysis"


def collect_mark_changes(
    user,
    *,
    days=14,
    limit=80,
    assessor_id=None,
    subject_id=None,
    regressions_only=False,
    with_prev=True,
    count_total=True,
):
    """Return mark-change entries for a lead/SLT user.

    Each entry: record, prev_status, is_change, is_regression, who, when, subject.
    ``with_prev=False`` skips previous-status lookup (faster for the widget).
    """
    from django.db.models import Q

    from assessments.models import AssessmentRecord
    from students.models import Student

    role = get_role_group(user)
    if role not in {"slt", "pathway_lead", "lead"}:
        return [], 0

    student_q, statement_q = _lead_scope_filters(user)
    student_ids = list(Student.objects.filter(student_q).values_list("pk", flat=True))
    if not student_ids:
        return [], 0

    cutoff = timezone.now() - timezone.timedelta(days=days)
    qs = (
        AssessmentRecord.objects.filter(
            student_id__in=student_ids,
            created_at__gte=cutoff,
        )
        .select_related(
            "student",
            "student__class_group",
            "assessed_by",
            "statement__area__subject",
        )
        .order_by("-created_at", "-pk")
    )
    if statement_q is not None:
        qs = qs.filter(statement_q)
    if assessor_id:
        qs = qs.filter(assessed_by_id=assessor_id)
    if subject_id:
        qs = qs.filter(statement__area__subject_id=subject_id)

    # Cap the scan before building prev maps — never pull unbounded history
    scan_limit = min(max(limit * 3, limit), 300) if regressions_only else limit
    records = list(qs[:scan_limit])
    if not records:
        return [], 0

    prev_map = {}
    if with_prev or regressions_only:
        pair_q = Q()
        for student_id, statement_id in {(r.student_id, r.statement_id) for r in records}:
            pair_q |= Q(student_id=student_id, statement_id=statement_id)
        from assessments.models import previous_status_map

        prev_map = previous_status_map(pair_q)
    entries = []
    for r in records:
        prev = prev_map.get(r.pk)
        is_regression = bool(
            prev and STATUS_RANK.get(r.status, 0) < STATUS_RANK.get(prev, 0)
        )
        if regressions_only and not is_regression:
            continue
        entries.append({
            "record": r,
            "prev_status": prev,
            "is_change": bool(prev and prev != r.status),
            "is_regression": is_regression,
            "who": (
                r.assessed_by.get_full_name() or r.assessed_by.username
                if r.assessed_by
                else "Unknown"
            ),
            "assessor_id": r.assessed_by_id,
            "when": r.created_at,
            "subject": (
                r.statement.area.subject.name
                if r.statement and r.statement.area
                else "—"
            ),
            "subject_id": (
                r.statement.area.subject_id
                if r.statement and r.statement.area
                else None
            ),
        })
        if len(entries) >= limit:
            break

    if not count_total:
        total = len(entries)
    elif regressions_only:
        total = len(entries)
    else:
        total = qs.count()
    return entries, total


def group_mark_changes_by_assessor(entries, *, per_person=None):
    """Group entries by assessor, most recently active first."""
    groups = {}
    order = []
    for entry in entries:
        key = entry.get("assessor_id") or 0
        if key not in groups:
            groups[key] = {
                "assessor_id": key,
                "who": entry["who"],
                "user": entry["record"].assessed_by,
                "entries": [],
                "latest": entry["when"],
                "count": 0,
                "regression_count": 0,
            }
            order.append(key)
        g = groups[key]
        g["count"] += 1
        if entry["is_regression"]:
            g["regression_count"] += 1
        if per_person is None or len(g["entries"]) < per_person:
            g["entries"].append(entry)
        if entry["when"] and (not g["latest"] or entry["when"] > g["latest"]):
            g["latest"] = entry["when"]

    rows = [groups[k] for k in order]
    for g in rows:
        g["more_count"] = max(0, g["count"] - len(g["entries"]))
    rows.sort(key=lambda g: g["latest"] or timezone.now(), reverse=True)
    return rows


def group_mark_changes_by_day(entries):
    """Group entries into day rows for the full list page."""
    today = timezone.localdate()
    days = {}
    for entry in entries:
        r = entry["record"]
        day = timezone.localtime(r.created_at).date() if r.created_at else r.assessed_date
        days.setdefault(day, []).append(entry)

    day_rows = []
    for day in sorted(days.keys(), reverse=True):
        if day == today:
            label = "Today"
        elif day == today - timezone.timedelta(days=1):
            label = "Yesterday"
        else:
            label = f"{day.strftime('%A')} {day.day} {day.strftime('%b')}"
        day_rows.append({
            "date": day,
            "label": label,
            "is_today": day == today,
            "entries": days[day],
            "count": len(days[day]),
        })
    return day_rows


def mark_change_filter_options(user, *, days=14):
    """Cheap distinct assessor / subject options for the filter bar."""
    from assessments.models import AssessmentRecord
    from students.models import Student

    student_q, statement_q = _lead_scope_filters(user)
    student_ids = list(
        Student.objects.filter(student_q).values_list("pk", flat=True)[:5000]
    )
    if not student_ids:
        return [], []

    cutoff = timezone.now() - timezone.timedelta(days=days)
    qs = AssessmentRecord.objects.filter(
        student_id__in=student_ids,
        created_at__gte=cutoff,
    )
    if statement_q is not None:
        qs = qs.filter(statement_q)

    assessors = list(
        qs.exclude(assessed_by__isnull=True)
        .values(
            "assessed_by_id",
            "assessed_by__first_name",
            "assessed_by__last_name",
            "assessed_by__username",
        )
        .distinct()
        .order_by("assessed_by__last_name", "assessed_by__first_name")
    )
    subjects = list(
        qs.values("statement__area__subject_id", "statement__area__subject__name")
        .distinct()
        .order_by("statement__area__subject__name")[:40]
    )
    assessor_opts = [
        {
            "id": a["assessed_by_id"],
            "name": (
                f"{a['assessed_by__first_name']} {a['assessed_by__last_name']}".strip()
                or a["assessed_by__username"]
            ),
        }
        for a in assessors
    ]
    subject_opts = [
        {
            "id": s["statement__area__subject_id"],
            "name": s["statement__area__subject__name"],
        }
        for s in subjects
        if s["statement__area__subject_id"]
    ]
    return assessor_opts, subject_opts


def mark_change_staff_summaries(user, *, days=7, subject_id=None):
    """Every assessor who recorded in the period, with totals — not entry-capped."""
    from django.db.models import Count, Max

    from assessments.models import AssessmentRecord
    from students.models import Student

    role = get_role_group(user)
    if role not in {"slt", "pathway_lead", "lead"}:
        return []

    student_q, statement_q = _lead_scope_filters(user)
    student_ids = list(Student.objects.filter(student_q).values_list("pk", flat=True))
    if not student_ids:
        return []

    cutoff = timezone.now() - timezone.timedelta(days=days)
    qs = AssessmentRecord.objects.filter(
        student_id__in=student_ids,
        created_at__gte=cutoff,
        assessed_by__isnull=False,
    )
    if statement_q is not None:
        qs = qs.filter(statement_q)
    if subject_id:
        qs = qs.filter(statement__area__subject_id=subject_id)

    rows = (
        qs.values(
            "assessed_by_id",
            "assessed_by__first_name",
            "assessed_by__last_name",
            "assessed_by__username",
        )
        .annotate(count=Count("id"), latest=Max("created_at"))
        .order_by("-latest")
    )
    summaries = []
    for r in rows:
        name = (
            f"{r['assessed_by__first_name']} {r['assessed_by__last_name']}".strip()
            or r["assessed_by__username"]
            or "Unknown"
        )
        summaries.append({
            "assessor_id": r["assessed_by_id"],
            "who": name,
            "count": r["count"],
            "latest": r["latest"],
        })
    return summaries


def _fetch_mark_changes(request, ctx):
    """Glanceable staff list: who recorded recently (no per-person expand)."""
    summaries = mark_change_staff_summaries(request.user, days=7)
    limit = 12
    return {
        "mark_change_groups": summaries[:limit],
        "mark_changes_has_more": len(summaries) > limit,
        "mark_changes_staff_total": len(summaries),
    }


def _fetch_regressions(request, ctx):
    """Students whose latest mark is lower than the previous one."""
    from django.db.models import Q

    from assessments.models import AssessmentRecord
    from students.models import Student

    role = get_role_group(request.user)
    if role not in {"slt", "pathway_lead", "lead"}:
        return {"regressions": [], "regressions_total": 0}

    student_q, statement_q = _lead_scope_filters(request.user)
    student_ids = list(Student.objects.filter(student_q).values_list("pk", flat=True))
    if not student_ids:
        return {"regressions": [], "regressions_total": 0}

    cutoff = timezone.now() - timezone.timedelta(days=30)
    qs = (
        AssessmentRecord.objects.filter(
            student_id__in=student_ids,
            created_at__gte=cutoff,
        )
        .select_related(
            "student",
            "student__class_group",
            "assessed_by",
            "statement__area__subject",
        )
        .order_by("-created_at", "-pk")
    )
    if statement_q is not None:
        qs = qs.filter(statement_q)

    records = list(qs[:200])
    if not records:
        return {"regressions": [], "regressions_total": 0}

    pair_q = Q()
    for student_id, statement_id in {(r.student_id, r.statement_id) for r in records}:
        pair_q |= Q(student_id=student_id, statement_id=statement_id)
    from assessments.models import previous_status_map

    prev_map = previous_status_map(pair_q)

    regressions = []
    seen_students = set()
    for r in records:
        prev = prev_map.get(r.pk)
        if not prev or STATUS_RANK.get(r.status, 0) >= STATUS_RANK.get(prev, 0):
            continue
        if r.student_id in seen_students:
            continue
        seen_students.add(r.student_id)
        regressions.append({
            "record": r,
            "prev_status": prev,
            "who": (
                r.assessed_by.get_full_name() or r.assessed_by.username
                if r.assessed_by
                else "—"
            ),
            "subject": r.statement.area.subject.name if r.statement and r.statement.area else "—",
            "statement": (
                r.statement.statement_text if r.statement else "—"
            ),
            "when": r.created_at,
        })
        if len(regressions) >= 15:
            break

    return {
        "regressions": regressions,
        "regressions_total": len(regressions),
    }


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
    """Drillable gap analysis for class teachers, leads, and SLT.

    Root donut = latest-mark status mix in scope.
    Drill: status → subject → stuck statements → students.
    """
    from collections import defaultdict
    from django.urls import reverse
    from students.models import Student
    from assessments.models import AssessmentRecord

    role = get_role_group(request.user)
    active_class = ctx.get("active_class")
    statement_q = None
    analysis_url = reverse("assessments:school_progress") + "?gap_mode=status#school-gap-analysis"
    scope_label = "Your remit"

    if role in ("slt", "lead", "pathway_lead"):
        student_q, statement_q = _lead_scope_filters(request.user)
        students = list(
            Student.objects.filter(student_q)
            .order_by("last_name", "first_name")[:400]
        )
        analysis_url = _gap_full_analysis_url(request.user)
        if role == "slt":
            scope_label = "Whole school"
        elif role == "pathway_lead":
            scope_label = "Your pathway"
        else:
            scope_label = "Your subjects"
    elif active_class:
        students = list(ctx.get("students") or [])
        scope_label = active_class.name
        analysis_url = reverse("assessments:class_analysis", args=[active_class.pk])
    else:
        return {
            "gap_analysis": {
                "enabled": False,
                "scope_label": "",
                "analysis_url": "",
                "overall": {"NYA": 0, "EME": 0, "DEV": 0, "SEC": 0, "total": 0},
                "drill": {"enabled": False, "statuses": {}},
                "top_statements": [],
            }
        }

    student_ids = [s.pk for s in students]
    student_by_id = {s.pk: s for s in students}
    empty = {
        "gap_analysis": {
            "enabled": False,
            "scope_label": scope_label,
            "analysis_url": analysis_url,
            "overall": {"NYA": 0, "EME": 0, "DEV": 0, "SEC": 0, "total": 0},
            "drill": {"enabled": False, "statuses": {}},
            "top_statements": [],
        }
    }
    if not student_ids:
        return empty

    rec_qs = (
        AssessmentRecord.objects.filter(student_id__in=student_ids)
        .order_by("-assessed_date", "-id")
        .values(
            "student_id",
            "statement_id",
            "status",
            "statement__statement_text",
            "statement__area__subject_id",
            "statement__area__subject__name",
        )
    )
    if statement_q is not None:
        rec_qs = rec_qs.filter(statement_q)

    # Latest mark per student+statement
    latest = {}
    stmt_meta = {}
    for r in rec_qs.iterator(chunk_size=2500):
        key = (r["student_id"], r["statement_id"])
        if key in latest:
            continue
        latest[key] = r["status"]
        sid = r["statement_id"]
        if sid not in stmt_meta:
            stmt_meta[sid] = {
                "id": sid,
                "text": r["statement__statement_text"],
                "subject_id": r["statement__area__subject_id"],
                "subject": r["statement__area__subject__name"],
            }

    if not latest:
        return empty

    overall = {"NYA": 0, "EME": 0, "DEV": 0, "SEC": 0}
    # status → subject_id → stmt_id → [student_id]
    tree = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    # How many students in scope have any latest mark on each statement
    stmt_assessed = defaultdict(int)
    for (stu_id, stmt_id), status in latest.items():
        if status not in overall:
            continue
        overall[status] += 1
        stmt_assessed[stmt_id] += 1
        meta = stmt_meta.get(stmt_id)
        if not meta:
            continue
        tree[status][meta["subject_id"]][stmt_id].append(stu_id)

    overall["total"] = sum(overall.values())
    cohort_size = len(student_ids)
    STATUS_DRILL = [
        ("NYA", "Not Assessed", "#6c757d"),
        ("EME", "Emerging", "#dc3545"),
        ("DEV", "Developing", "#fd7e14"),
        ("SEC", "Secure", "#198754"),
    ]

    def _student_rows(stu_ids, subject_id):
        rows = []
        for sid in sorted(
            set(stu_ids),
            key=lambda i: (
                student_by_id[i].last_name if i in student_by_id else "",
                student_by_id[i].first_name if i in student_by_id else "",
            ),
        ):
            stu = student_by_id.get(sid)
            if not stu:
                continue
            assess_url = ""
            if subject_id:
                assess_url = reverse(
                    "assessments:assess_student", args=[sid, subject_id]
                )
            rows.append({
                "id": sid,
                "name": stu.full_name,
                "url": reverse("students:progress", args=[sid]),
                "assess_url": assess_url,
            })
        return rows

    drill_statuses = {}
    top_statements = []  # across EME then DEV, for the peek list

    for code, label, colour in STATUS_DRILL:
        subjects_map = tree.get(code) or {}
        if not subjects_map:
            continue
        groups = []
        for subject_id, stmts_map in subjects_map.items():
            first_meta = stmt_meta[next(iter(stmts_map))]
            statements_out = []
            subject_student_ids = set()
            for stmt_id, stu_ids in stmts_map.items():
                meta = stmt_meta[stmt_id]
                subject_student_ids.update(stu_ids)
                statements_out.append({
                    "id": stmt_id,
                    "text": meta["text"],
                    "count": len(set(stu_ids)),
                    # Students in this status vs students assessed on this statement
                    "total": stmt_assessed.get(stmt_id, len(set(stu_ids))),
                    "cohort": cohort_size,
                    "students": _student_rows(stu_ids, subject_id),
                })
            statements_out.sort(key=lambda s: (-s["count"], s["text"]))
            # Cap depth for widget performance/clarity
            statements_out = statements_out[:10]
            mark_count = sum(len(v) for v in stmts_map.values())
            groups.append({
                "id": subject_id,
                "name": first_meta["subject"],
                "count": mark_count,
                "student_count": len(subject_student_ids),
                "statements": statements_out,
            })
            if code in ("EME", "DEV", "NYA"):
                for st in statements_out:
                    top_statements.append({
                        "id": st["id"],
                        "text": st["text"],
                        "count": st["count"],
                        "subject": first_meta["subject"],
                        "status": label,
                        "status_code": code,
                        "color": colour,
                    })
        groups.sort(key=lambda g: -g["count"])
        drill_statuses[label] = {
            "code": code,
            "color": colour,
            "groups": groups,
        }

    top_statements.sort(key=lambda s: (-s["count"], s["text"]))
    top_statements = top_statements[:8]

    return {
        "gap_analysis": {
            "enabled": True,
            "scope_label": scope_label,
            "analysis_url": analysis_url,
            "overall": overall,
            "cohort_size": cohort_size,
            "drill": {
                "enabled": True,
                "group_label": "Subject",
                "statuses": drill_statuses,
            },
            "top_statements": top_statements,
        }
    }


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
    from students.models import ClassGroup, get_pathway_choices

    user = request.user
    profile = getattr(user, "staffprofile", None)
    role_group = get_role_group(user)
    active_class = ctx.get("active_class")
    active_year = _get_active_year(request)

    pathway_choices = get_pathway_choices(enabled_only=False)
    pathway_label_map = dict(pathway_choices)

    if active_class:
        return {
            "view_mode": "class",
            "pathway_groups": [],
        }

    if role_group == "slt":
        pathways_to_show = [code for code, _ in pathway_choices]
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
        "roles": ["teacher", "lead", "pathway_lead", "slt"],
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
        "title": "Gap Analysis",
        "icon": "bi-pie-chart",
        "description": "Drillable mark gaps by status, subject, and statement.",
        "template": "core/widgets/assessment_gaps.html",
        "default": True,
        "size": "md",
        "min_size": "sm",
        "max_size": "lg",
        "fetch": _fetch_assessment_gaps,
        "category": "targets",
        "roles": ["teacher", "lead", "pathway_lead", "slt"],
    },
    {
        "id": "mark_changes",
        "title": "Latest Mark Changes",
        "icon": "bi-pencil-square",
        "description": "Recent assessment marks across your remit, with who recorded them.",
        "template": "core/widgets/mark_changes.html",
        "default": True,
        "size": "md",
        "min_size": "sm",
        "max_size": "lg",
        "fetch": _fetch_mark_changes,
        "category": "activity",
        "roles": ["slt", "pathway_lead", "lead"],
    },
    {
        "id": "regressions",
        "title": "Regressions",
        "icon": "bi-graph-down-arrow",
        "description": "Students whose latest mark is lower than the previous one.",
        "template": "core/widgets/regressions.html",
        "default": True,
        "size": "sm",
        "min_size": "sm",
        "max_size": "md",
        "fetch": _fetch_regressions,
        "category": "targets",
        "roles": ["slt", "pathway_lead", "lead"],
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
    "mark_changes": False,
    "regressions": False,
    "notifications_widget": False,
}

_ROLE_DEFAULTS = {
    "teacher": _TEACHER_DEFAULTS,
    # Subject Lead = teacher + My Subjects + lead oversight widgets
    "lead": {
        **_TEACHER_DEFAULTS,
        "my_subjects": True,
        "mark_changes": True,
        "regressions": True,
    },
    # Pathway Lead = teacher + pathway oversight widgets
    "pathway_lead": {
        **_TEACHER_DEFAULTS,
        "mark_changes": True,
        "regressions": True,
    },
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
        "covering": True,
        "upcoming_reviews": False,
        "assessment_gaps": True,
        "mark_changes": True,
        "regressions": True,
        "notifications_widget": False,
    },
}


def get_role_default_layout(role_group):
    """Build the default widget layout for a given role group."""
    defaults = _ROLE_DEFAULTS.get(role_group, _ROLE_DEFAULTS["teacher"])
    layout = []
    for w in WIDGET_REGISTRY:
        if not role_can_access_widget(role_group, w):
            continue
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
            if not role_can_access_widget(role_group, w):
                continue
            visible = role_defaults.get(w["id"], w["default"])
            layout.append({"widget_id": w["id"], "visible": visible, "size": w["size"]})

    # Remove widgets that no longer exist / aren't allowed for this role
    clean = []
    for item in layout:
        wid = item["widget_id"]
        if wid not in WIDGET_MAP:
            continue
        if not role_can_access_widget(role_group, WIDGET_MAP[wid]):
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
