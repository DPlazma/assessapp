import csv
import io
import json

from django.db import models
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.contrib import messages
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.decorators import slt_or_subject_lead_required
from core.year_utils import get_active_year, year_classes_qs
from students.models import Student, Subject, ClassGroup
from staff.models import ClassAssignment, ClassCover, SubjectLead
from core.models import Term, AcademicYear
from .models import (
    AssessmentFramework,
    AssessmentArea,
    SubArea,
    AssessmentStatement,
    AssessmentRecord,
    AssessmentSnapshot,
    FrameworkAssignment,
    PersonalisedFramework,
    FrameworkGuideSection,
    FrameworkAttachment,
)

MAPP_FRAMEWORK_NAME = "MAPP (Mapping and Assessing Personal Progress)"
STATUS_VALUE = {"NYA": 0, "EME": 1, "DEV": 2, "SEC": 3}


def _can_assess_student(user, student, subject=None):
    """Check if user can record assessments for this student.

    Args:
        subject: Optional Subject instance. When provided, also checks
                 whether the user is a subject lead for that subject
                 (subject leads can assess any student in their subject).
    """
    if not hasattr(user, "staffprofile"):
        return False
    profile = user.staffprofile
    if profile.is_slt:
        return True
    # Subject leads can assess any student in their subject(s)
    if subject and profile.is_subject_lead:
        if SubjectLead.objects.filter(user=user, subject=subject).exists():
            return True
    today = timezone.now().date()
    # Check designated classes
    assigned = ClassAssignment.objects.filter(
        user=user, class_group=student.class_group
    ).exists()
    if assigned:
        return True
    # Check active covers
    covered = ClassCover.objects.filter(
        user=user,
        class_group=student.class_group,
        start_date__lte=today,
        end_date__gte=today,
    ).exists()
    return covered


@login_required
def my_subjects(request):
    """Subject lead landing page — shows their subjects grouped by pathway and class."""
    profile = getattr(request.user, "staffprofile", None)
    if not profile or not profile.is_subject_lead:
        return redirect("core:dashboard")

    from students.models import get_pathway_choices

    pathway_label = dict(get_pathway_choices(enabled_only=False))

    lead_subjects = Subject.objects.filter(
        leads__user=request.user, is_active=True
    ).order_by("order", "name")

    subject_data = []
    for subj in lead_subjects:
        students = list(
            Student.objects.filter(
                is_active=True,
                pathway__in=subj.applicable_pathways,
                phase__in=subj.applicable_phases,
            )
            .select_related("class_group")
            .order_by("pathway", "class_group__name", "last_name", "first_name")
        )

        # Group: pathway → class → [students]
        pathway_groups = []
        pathway_buckets = {}
        for s in students:
            pw_code = s.pathway or ""
            pw_bucket = pathway_buckets.get(pw_code)
            if pw_bucket is None:
                pw_bucket = {
                    "code": pw_code,
                    "label": pathway_label.get(pw_code, pw_code or "Unassigned"),
                    "classes": [],
                    "_class_index": {},
                    "count": 0,
                }
                pathway_buckets[pw_code] = pw_bucket
                pathway_groups.append(pw_bucket)

            cg = s.class_group
            cg_key = cg.pk if cg else None
            cls_bucket = pw_bucket["_class_index"].get(cg_key)
            if cls_bucket is None:
                cls_bucket = {
                    "class_group": cg,
                    "name": cg.name if cg else "No class",
                    "students": [],
                }
                pw_bucket["_class_index"][cg_key] = cls_bucket
                pw_bucket["classes"].append(cls_bucket)
            cls_bucket["students"].append(s)
            pw_bucket["count"] += 1

        # Strip the internal index before sending to the template
        for pw in pathway_groups:
            pw.pop("_class_index", None)

        subject_data.append({
            "subject": subj,
            "total": len(students),
            "pathway_groups": pathway_groups,
        })

    context = {"subject_data": subject_data}
    return render(request, "assessments/my_subjects.html", context)


@login_required
def student_subjects(request, student_id):
    """Student hub — overview of frameworks, EHCP, MAPP, and subjects."""
    student = get_object_or_404(Student, pk=student_id)

    # ── Assigned frameworks (direct + via class group) ──
    from evidence.models import MAPPConfig
    direct_assignments = FrameworkAssignment.objects.filter(
        student=student,
    ).select_related("framework")
    class_assignments = FrameworkAssignment.objects.none()
    if student.class_group:
        class_assignments = FrameworkAssignment.objects.filter(
            class_group=student.class_group,
        ).select_related("framework")

    assigned_frameworks = []
    seen_fw_ids = set()
    for a in list(direct_assignments) + list(class_assignments):
        if a.framework_id not in seen_fw_ids and a.framework.is_active:
            seen_fw_ids.add(a.framework_id)
            # Check if personalised
            pf = PersonalisedFramework.objects.filter(
                student=student, framework=a.framework
            ).first()
            assigned_frameworks.append({
                "framework": a.framework,
                "via": "direct" if a.student_id else "class",
                "personalised_count": pf.statements.count() if pf else None,
            })

    # ── Subjects from assigned frameworks' assessment areas ──
    # Include inactive subjects when their framework is assigned (e.g. EYFS).
    subjects = Subject.objects.filter(
        assessment_areas__framework_id__in=seen_fw_ids,
    ).distinct().order_by("order", "name")

    # Check per-subject so subject leads see the right buttons
    can_assess_any = False
    subject_permissions = {}
    for subj in subjects:
        perm = _can_assess_student(request.user, student, subj)
        subject_permissions[subj.pk] = perm
        if perm:
            can_assess_any = True

    # ── EHCP targets summary ──
    from evidence.models import EHCPTarget
    ehcp_targets = EHCPTarget.objects.filter(student=student).order_by("-created_at")[:5]
    ehcp_total = EHCPTarget.objects.filter(student=student).count()

    # ── MAPP summary (only if enabled for this school + framework assigned) ──
    mapp_config = None
    mapp_priorities = []
    has_mapp = False
    from core.models import SchoolSettings
    _mapp_cfg = MAPPConfig.get_active() if SchoolSettings.load().uses_mapp else None
    if _mapp_cfg:
        # Check if the MAPP framework is actually assigned to this student
        from assessments.views import MAPP_FRAMEWORK_NAME
        mapp_fw_ids = set(
            AssessmentFramework.objects.filter(
                name=MAPP_FRAMEWORK_NAME, is_active=True
            ).values_list("pk", flat=True)
        )
        if mapp_fw_ids & seen_fw_ids:
            has_mapp = True
            mapp_config = _mapp_cfg
            from evidence.models import MAPPLearningPriority
            mapp_priorities = MAPPLearningPriority.objects.filter(
                student=student
            ).order_by("-created_at")[:3]

    # ── Interventions count ──
    from evidence.models import InterventionEnrolment
    intervention_count = InterventionEnrolment.objects.filter(
        student=student, status="ACTIVE"
    ).count()

    context = {
        "student": student,
        "subjects": subjects,
        "can_assess": can_assess_any,
        "subject_permissions": subject_permissions,
        "assigned_frameworks": assigned_frameworks,
        "ehcp_targets": ehcp_targets,
        "ehcp_total": ehcp_total,
        "has_ehcp": ehcp_total > 0,
        "has_mapp": has_mapp,
        "mapp_config": mapp_config,
        "mapp_priorities": mapp_priorities,
        "has_interventions": intervention_count > 0,
        "intervention_count": intervention_count,
    }
    return render(request, "assessments/student_subjects.html", context)


@login_required
def assess_student(request, student_id, subject_id):
    """Show statements for a student+subject, respecting framework assignments
    and per-student personalisation."""
    student = get_object_or_404(Student, pk=student_id)
    subject = get_object_or_404(Subject, pk=subject_id)
    can_assess = _can_assess_student(request.user, student, subject)

    # ── Determine which frameworks are assigned to this student ──
    # Direct student assignments
    direct_fw_ids = set(
        FrameworkAssignment.objects.filter(
            student=student, framework__is_active=True
        ).values_list("framework_id", flat=True)
    )
    # Via class group
    class_fw_ids = set()
    if student.class_group:
        class_fw_ids = set(
            FrameworkAssignment.objects.filter(
                class_group=student.class_group, framework__is_active=True
            ).values_list("framework_id", flat=True)
        )
    assigned_fw_ids = direct_fw_ids | class_fw_ids

    # If the student has framework assignments, filter areas to those frameworks.
    # Otherwise fall back to showing everything (backward-compatible).
    if assigned_fw_ids:
        areas = AssessmentArea.objects.filter(
            subject=subject, framework_id__in=assigned_fw_ids
        ).select_related("framework").prefetch_related("statements", "sub_areas__statements")
        frameworks = AssessmentFramework.objects.filter(
            pk__in=assigned_fw_ids, areas__subject=subject
        ).distinct()
    else:
        areas = AssessmentArea.objects.filter(subject=subject).select_related(
            "framework"
        ).prefetch_related(
            "statements", "sub_areas__statements"
        )
        frameworks = AssessmentFramework.objects.filter(
            is_active=True, areas__subject=subject
        ).distinct()

    # Optional framework filter from query string
    framework_id = request.GET.get("framework")
    if framework_id:
        areas = areas.filter(framework_id=framework_id)

    # ── Per-student personalisation (scoped per framework) ──
    # Selecting EYFS statements must not hide English/Maths statements.
    pf_qs = PersonalisedFramework.objects.filter(student=student)
    if framework_id:
        pf_qs = pf_qs.filter(framework_id=framework_id)
    personalised_by_fw = {}
    for pf in pf_qs.prefetch_related("statements"):
        stmt_ids = set(pf.statements.values_list("pk", flat=True))
        if stmt_ids:
            personalised_by_fw[pf.framework_id] = stmt_ids

    def _stmt_visible(area, statement):
        selected = personalised_by_fw.get(area.framework_id)
        if selected is None:
            return True
        return statement.pk in selected

    # Get latest assessment for each visible statement
    areas = list(areas)  # evaluate once for stats + template reuse
    assessment_map = {}
    for area in areas:
        for statement in area.statements.all():
            if not _stmt_visible(area, statement):
                continue
            latest = (
                AssessmentRecord.objects.filter(student=student, statement=statement)
                .order_by("-assessed_date", "-created_at")
                .first()
            )
            assessment_map[statement.pk] = latest

    # ── Compute NEDS counters per area and sub-area ──
    for area in areas:
        area.status_choices = area.framework.get_status_choices()
        counts = {'NYA': 0, 'EME': 0, 'DEV': 0, 'SEC': 0, 'total': 0}
        for stmt in area.statements.all():
            if not _stmt_visible(area, stmt):
                continue
            counts['total'] += 1
            rec = assessment_map.get(stmt.pk)
            st = rec.status if rec else 'NYA'
            counts[st] += 1
        area.neds_counts = counts
        area.neds_n = counts['NYA']
        area.neds_e = counts['EME']
        area.neds_d = counts['DEV']
        area.neds_s = counts['SEC']
        area.neds_total = counts['total']
        for sub in area.sub_areas.all():
            sc = {'NYA': 0, 'EME': 0, 'DEV': 0, 'SEC': 0, 'total': 0}
            for stmt in sub.statements.all():
                if not _stmt_visible(area, stmt):
                    continue
                sc['total'] += 1
                rec = assessment_map.get(stmt.pk)
                st = rec.status if rec else 'NYA'
                sc[st] += 1
            sub.neds_counts = sc
            sub.neds_n = sc['NYA']
            sub.neds_e = sc['EME']
            sub.neds_d = sc['DEV']
            sub.neds_s = sc['SEC']
            sub.neds_total = sc['total']

    # AI options context
    from evidence.models import EHCPOutcome
    cohort_options = [
        ("eyfs", "EYFS / Early Years"),
        ("sensory", "Sensory learners"),
        ("nonverbal", "Non-verbal / pre-verbal"),
        ("pmld", "PMLD"),
        ("preformal", "Pre-formal curriculum"),
        ("semiformal", "Semi-formal curriculum"),
        ("formal", "Formal curriculum"),
        ("asc", "Autism / ASC"),
        ("physical", "Physical / motor"),
    ]

    context = {
        "student": student,
        "subject": subject,
        "areas": areas,
        "assessment_map": assessment_map,
        "can_assess": can_assess,
        "frameworks": frameworks,
        "selected_framework": framework_id,
        # Default; per-area overrides via area.status_choices in the template
        "status_choices": AssessmentRecord.STATUS_CHOICES,
        "ai_available": _ai_available(),
        "cohort_options": cohort_options,
        "ehcp_outcomes": EHCPOutcome.objects.all(),
    }
    return render(request, "assessments/assess_student.html", context)


def _ai_available():
    from core.models import AISettings
    ai = AISettings.load()
    return ai.enabled and ai.provider != "none"


@login_required
@require_POST
def ai_next_steps(request, student_id, subject_id):
    """POST endpoint: AI suggests next teaching steps with structured options.

    Expects JSON body with:
      - cohorts: list of cohort tags  (e.g. ["sensory", "nonverbal"])
      - mode: "targets" | "steps_only" | "strategies"
      - outcome_id: optional EHCP outcome PK
    Returns JSON {suggestions: [...], mode: str} or {error: str}.
    """
    from core.ai import ai_chat

    student = get_object_or_404(Student, pk=student_id)
    subject = get_object_or_404(Subject, pk=subject_id)

    try:
        body = json.loads(request.body)
    except (ValueError, TypeError):
        body = {}

    cohorts = body.get("cohorts", [])
    mode = body.get("mode", "targets")

    # ── Build assessment data context ──
    areas = AssessmentArea.objects.filter(subject=subject).prefetch_related("statements")
    lines = []
    framework_names = set()
    for area in areas:
        framework_names.add(area.framework.name)
        area_statuses = []
        for stmt in area.statements.all():
            latest = (
                AssessmentRecord.objects.filter(student=student, statement=stmt)
                .order_by("-assessed_date", "-created_at")
                .first()
            )
            status = latest.get_status_display() if latest else "Not Yet Assessed"
            area_statuses.append(f"  - {stmt.statement_text}: {status}")
        if area_statuses:
            lines.append(f"{area.name}:")
            lines.extend(area_statuses)

    data_text = "\n".join(lines)
    fw_text = ", ".join(sorted(framework_names)) if framework_names else "General"

    # ── Build cohort context ──
    cohort_labels = {
        "eyfs": "EYFS / Early Years learner",
        "sensory": "sensory-focused learner who benefits from multi-sensory approaches",
        "nonverbal": "non-verbal or pre-verbal communicator (uses AAC, symbols, signing)",
        "pmld": "learner with profound and multiple learning difficulties (PMLD)",
        "preformal": "learner on a pre-formal curriculum (engagement-level)",
        "semiformal": "learner on a semi-formal curriculum",
        "formal": "learner on a formal / modified National Curriculum pathway",
        "asc": "autistic learner who benefits from structured, predictable approaches",
        "physical": "learner with physical or motor difficulties",
    }
    cohort_text = ""
    if cohorts:
        descs = [cohort_labels.get(c, c) for c in cohorts if c in cohort_labels]
        if descs:
            cohort_text = (
                f"\nLearner profile: This is a {', and a '.join(descs)}. "
                "Tailor all suggestions to be appropriate and accessible for this profile.\n"
            )

    # ── Build mode-specific prompt ──
    if mode == "targets":
        task_text = (
            "Generate 3-5 EHCP-style targets with small steps.\n"
            "For each target provide:\n"
            "- A clear, measurable target title (suitable as an EHCP target)\n"
            "- A brief rationale (1 sentence explaining why this target)\n"
            "- 3-5 small steps (lettered A, B, C…) that break the target into "
            "granular, observable milestones a teaching assistant can work on\n\n"
            "Prioritise areas that are Emerging or Not Yet Assessed, especially "
            "where surrounding areas are already Secure or Developing."
        )
    elif mode == "steps_only":
        task_text = (
            "Generate 4-6 practical small-step teaching activities.\n"
            "For each provide:\n"
            "- A short activity title\n"
            "- 3-5 small steps (lettered A, B, C…) describing a progression "
            "from initial exposure through to independent demonstration\n\n"
            "Focus on Emerging or Not Yet Assessed statements. "
            "Steps should be concrete classroom actions, not abstract goals."
        )
    else:  # strategies
        task_text = (
            "Suggest 4-6 specific teaching strategies or approaches.\n"
            "For each provide:\n"
            "- A strategy title\n"
            "- A brief description of how to implement it in the classroom\n\n"
            "Focus on areas that need development. Be practical and specific."
        )

    prompt = (
        f"Student: {student.full_name}\n"
        f"Pathway: {student.get_pathway_display()}, Phase {student.phase}\n"
        f"Subject: {subject.name}\n"
        f"Assessment framework(s): {fw_text}\n"
        f"{cohort_text}\n"
        f"Current assessment status:\n{data_text}\n\n"
        f"{task_text}\n\n"
        "IMPORTANT: Respond ONLY with valid JSON — no markdown, no code fences.\n"
        "Use this exact structure:\n"
        '[{"title": "...", "rationale": "...", "small_steps": [{"letter": "A", "description": "..."}]}]\n'
        "If mode is strategies, omit small_steps and just provide title and rationale."
    )

    system = (
        "You are a UK special educational needs (SEN) teaching specialist. "
        "You advise on next steps, targets, and small steps for individual students "
        f"within the {fw_text} framework(s). "
        "Always respond with valid JSON only — no prose, no markdown fencing."
    )

    reply, err = ai_chat(prompt, system=system, max_tokens=2000, timeout=60)
    if err:
        return JsonResponse({"error": err})

    # Parse the JSON response
    reply = reply.strip()
    # Strip markdown code fences if the model wraps them
    if reply.startswith("```"):
        reply = reply.split("\n", 1)[-1]
    if reply.endswith("```"):
        reply = reply.rsplit("```", 1)[0]
    reply = reply.strip()

    try:
        suggestions = json.loads(reply)
    except json.JSONDecodeError:
        return JsonResponse({"error": "AI returned invalid format. Please try again."})

    if not isinstance(suggestions, list):
        suggestions = [suggestions]

    return JsonResponse({"suggestions": suggestions, "mode": mode})


@login_required
@require_POST
def ai_save_suggestions(request, student_id, subject_id):
    """Save AI-generated targets + small steps as real EHCP targets."""
    from evidence.models import EHCPTarget, SmallStep, EHCPOutcome
    from django.utils import timezone

    student = get_object_or_404(Student, pk=student_id)
    subject = get_object_or_404(Subject, pk=subject_id)

    try:
        body = json.loads(request.body)
    except (ValueError, TypeError):
        return JsonResponse({"ok": False, "msg": "Invalid request."})

    targets_data = body.get("targets", [])
    outcome_id = body.get("outcome_id")

    outcome = None
    if outcome_id:
        outcome = EHCPOutcome.objects.filter(pk=outcome_id).first()

    created_targets = 0
    created_steps = 0
    today = timezone.now().date()

    for t in targets_data:
        title = (t.get("title") or "").strip()
        if not title:
            continue

        target = EHCPTarget.objects.create(
            student=student,
            outcome=outcome,
            title=title,
            description=f"AI-suggested target for {subject.name}",
            status="NOT_STARTED",
            set_date=today,
            created_by=request.user,
        )

        # Link to relevant assessment areas
        areas = AssessmentArea.objects.filter(subject=subject)
        if areas.exists():
            target.linked_areas.set(areas)

        created_targets += 1

        for step_data in t.get("small_steps", []):
            letter = (step_data.get("letter") or "").strip()
            desc = (step_data.get("description") or "").strip()
            if letter and desc:
                SmallStep.objects.create(
                    target=target,
                    letter=letter,
                    description=desc,
                    order=ord(letter[0]) - 64 if letter else 0,
                )
                created_steps += 1

    msg = f"{created_targets} target(s) and {created_steps} small step(s) saved."
    return JsonResponse({"ok": True, "msg": msg})


@login_required
@require_POST
def record_assessment(request, student_id, statement_id):
    """HTMX endpoint: record/update an assessment for a student+statement."""
    student = get_object_or_404(Student, pk=student_id)
    statement = get_object_or_404(
        AssessmentStatement.objects.select_related("area__framework", "area__subject"),
        pk=statement_id,
    )
    subject = statement.area.subject

    if not _can_assess_student(request.user, student, subject):
        return HttpResponse("Not authorised to assess this student", status=403)

    status = request.POST.get("status", "NYA")
    if status not in dict(AssessmentRecord.STATUS_CHOICES):
        status = "NYA"

    # Status clicks never overwrite comments — only save_assessment_comment does.
    # Ignore obsolete system autofill text so it doesn't keep propagating.
    _SYSTEM_NOTES = {"Updated from cohort report.", "Imported from historic spreadsheet."}
    latest = (
        AssessmentRecord.objects.filter(student=student, statement=statement)
        .order_by("-assessed_date", "-created_at")
        .first()
    )
    notes = (latest.notes or "").strip() if latest else ""
    if notes in _SYSTEM_NOTES:
        notes = ""

    record, _created = AssessmentRecord.upsert_status(
        student=student,
        statement=statement,
        status=status,
        user=request.user,
        notes=notes,
    )

    context = {
        "record": record,
        "statement": statement,
        "student": student,
        "status_choices": statement.area.framework.get_status_choices(),
        "can_assess": True,
        "show_notes": bool(notes),
    }
    return render(request, "assessments/partials/status_badge.html", context)


@login_required
@require_POST
def save_assessment_comment(request, student_id, statement_id):
    """HTMX: save/update the comment on the latest assessment mark."""
    student = get_object_or_404(Student, pk=student_id)
    statement = get_object_or_404(
        AssessmentStatement.objects.select_related("area__framework", "area__subject"),
        pk=statement_id,
    )
    subject = statement.area.subject

    if not _can_assess_student(request.user, student, subject):
        return HttpResponse("Not authorised to assess this student", status=403)

    notes = (request.POST.get("notes") or "").strip()
    latest = (
        AssessmentRecord.objects.filter(student=student, statement=statement)
        .order_by("-assessed_date", "-created_at")
        .first()
    )
    if latest:
        latest.notes = notes
        latest.save(update_fields=["notes"])
        record = latest
    else:
        # Comment without a mark yet — store against NYA so context isn't lost
        record = AssessmentRecord.objects.create(
            student=student,
            statement=statement,
            status="NYA",
            assessed_by=request.user,
            assessed_date=timezone.now().date(),
            notes=notes,
        )

    context = {
        "record": record,
        "statement": statement,
        "student": student,
        "status_choices": statement.area.framework.get_status_choices(),
        "can_assess": True,
        "show_notes": True,
    }
    return render(request, "assessments/partials/status_badge.html", context)


@login_required
def bulk_assess(request, class_id, statement_id):
    """Bulk assessment: mark multiple students against one statement."""
    class_group = get_object_or_404(ClassGroup, pk=class_id)
    statement = get_object_or_404(
        AssessmentStatement.objects.select_related("area__framework", "area__subject", "sub_area"),
        pk=statement_id,
    )
    area = statement.area
    students = class_group.students.filter(is_active=True).order_by(
        "last_name", "first_name"
    )

    can_assess = _can_assess_student(request.user, students.first(), area.subject) if students.exists() else False

    # Build ordered list of all statements in this area for navigation
    all_statements = list(
        AssessmentStatement.objects.filter(area=area)
        .select_related("sub_area")
        .order_by("sub_area__order", "sub_area__name", "order", "pk")
    )
    current_idx = next(
        (i for i, s in enumerate(all_statements) if s.pk == statement.pk), 0
    )
    prev_statement = all_statements[current_idx - 1] if current_idx > 0 else None
    next_statement = (
        all_statements[current_idx + 1]
        if current_idx < len(all_statements) - 1
        else None
    )

    # Get current status for each student
    student_statuses = {}
    for student in students:
        latest = (
            AssessmentRecord.objects.filter(student=student, statement=statement)
            .order_by("-assessed_date", "-created_at")
            .first()
        )
        student_statuses[student.pk] = latest

    if request.method == "POST" and can_assess:
        today = timezone.now().date()
        for student in students:
            new_status = request.POST.get(f"status_{student.pk}")
            if new_status and new_status in dict(AssessmentRecord.STATUS_CHOICES):
                AssessmentRecord.upsert_status(
                    student=student,
                    statement=statement,
                    status=new_status,
                    user=request.user,
                    assessed_date=today,
                )
        messages.success(request, "Bulk assessment saved.")
        # After save, auto-advance to next statement if available
        if next_statement:
            return redirect(
                "assessments:bulk_assess",
                class_id=class_id,
                statement_id=next_statement.pk,
            )
        return redirect("assessments:bulk_assess", class_id=class_id, statement_id=statement_id)

    context = {
        "class_group": class_group,
        "statement": statement,
        "area": area,
        "students": students,
        "student_statuses": student_statuses,
        "can_assess": can_assess,
        "status_choices": area.framework.get_status_choices(),
        "all_statements": all_statements,
        "current_idx": current_idx,
        "total_statements": len(all_statements),
        "prev_statement": prev_statement,
        "next_statement": next_statement,
    }
    return render(request, "assessments/bulk_assess.html", context)


@login_required
@slt_or_subject_lead_required
def manage_statements(request):
    """List all frameworks and areas — subject leads can manage statements."""
    frameworks = AssessmentFramework.objects.filter(is_active=True).prefetch_related(
        "areas__subject"
    )
    context = {"frameworks": frameworks}
    return render(request, "assessments/manage_statements.html", context)


def _framework_mode_from_post(request):
    mode = (request.POST.get("assessment_mode") or "").strip()
    allowed = {c[0] for c in AssessmentFramework.ASSESSMENT_MODE_CHOICES}
    return mode if mode in allowed else AssessmentFramework.MODE_LADDER


@login_required
@slt_or_subject_lead_required
def create_framework(request):
    """Create a new assessment framework."""
    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        description = request.POST.get("description", "").strip()
        if name:
            framework, created = AssessmentFramework.objects.get_or_create(
                name=name,
                defaults={
                    "description": description,
                    "assessment_mode": _framework_mode_from_post(request),
                    "label_nya": request.POST.get("label_nya", "").strip(),
                    "label_eme": request.POST.get("label_eme", "").strip(),
                    "label_dev": request.POST.get("label_dev", "").strip(),
                    "label_sec": request.POST.get("label_sec", "").strip(),
                },
            )
            if created:
                messages.success(request, f'Framework "{name}" created.')
                return redirect("assessments:framework_detail", framework_id=framework.pk)
            else:
                messages.warning(request, f'Framework "{name}" already exists.')
                return redirect("assessments:framework_detail", framework_id=framework.pk)
        messages.error(request, "Framework name is required.")

    return render(request, "assessments/framework_form.html", {
        "editing": False,
        "default_labels": AssessmentFramework.DEFAULT_STATUS_LABELS,
        "tick_labels": AssessmentFramework.DEFAULT_TICK_LABELS,
        "mode_choices": AssessmentFramework.ASSESSMENT_MODE_CHOICES,
    })


@login_required
@slt_or_subject_lead_required
def edit_framework(request, framework_id):
    """Edit an existing assessment framework."""
    framework = get_object_or_404(AssessmentFramework, pk=framework_id)

    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        description = request.POST.get("description", "").strip()
        if name:
            framework.name = name
            framework.description = description
            framework.assessment_mode = _framework_mode_from_post(request)
            framework.label_nya = request.POST.get("label_nya", "").strip()
            framework.label_eme = request.POST.get("label_eme", "").strip()
            framework.label_dev = request.POST.get("label_dev", "").strip()
            framework.label_sec = request.POST.get("label_sec", "").strip()
            framework.save()
            messages.success(request, f'Framework "{name}" updated.')
            return redirect("assessments:framework_detail", framework_id=framework.pk)
        messages.error(request, "Framework name is required.")

    return render(request, "assessments/framework_form.html", {
        "editing": True,
        "framework": framework,
        "default_labels": AssessmentFramework.DEFAULT_STATUS_LABELS,
        "tick_labels": AssessmentFramework.DEFAULT_TICK_LABELS,
        "mode_choices": AssessmentFramework.ASSESSMENT_MODE_CHOICES,
    })


@login_required
@slt_or_subject_lead_required
@require_POST
def delete_framework(request, framework_id):
    """Delete a framework and all its areas/statements."""
    framework = get_object_or_404(AssessmentFramework, pk=framework_id)
    name = framework.name
    framework.delete()
    messages.success(request, f'Framework "{name}" deleted.')
    return redirect("assessments:framework_hub")


@login_required
@slt_or_subject_lead_required
def create_area(request, framework_id):
    """Create a new assessment area within a framework."""
    framework = get_object_or_404(AssessmentFramework, pk=framework_id)
    subjects = Subject.objects.filter(is_active=True)

    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        subject_id = request.POST.get("subject")
        new_subject_name = request.POST.get("new_subject_name", "").strip()
        year_group = request.POST.get("year_group", "").strip()
        phase = request.POST.get("phase", "").strip()

        # Resolve subject: existing or create new
        subject = None
        if new_subject_name:
            subject, _ = Subject.objects.get_or_create(
                name=new_subject_name,
                defaults={"applicable_pathways": ["PREP"], "applicable_phases": [1, 2]},
            )
        elif subject_id:
            subject = Subject.objects.filter(pk=subject_id).first()

        if name and subject:
            max_order = framework.areas.aggregate(
                max_order=models.Max("order")
            )["max_order"] or 0
            AssessmentArea.objects.create(
                framework=framework,
                subject=subject,
                name=name,
                year_group=int(year_group) if year_group else None,
                phase=int(phase) if phase else None,
                order=max_order + 1,
            )
            messages.success(request, f'Area "{name}" created.')
            return redirect("assessments:framework_detail", framework_id=framework.pk)
        if not name:
            messages.error(request, "Area name is required.")
        if not subject:
            messages.error(request, "Please select or create a subject.")

    return render(request, "assessments/area_form.html", {
        "editing": False,
        "framework": framework,
        "subjects": subjects,
    })


@login_required
@slt_or_subject_lead_required
def edit_area(request, area_id):
    """Edit an existing assessment area."""
    area = get_object_or_404(AssessmentArea, pk=area_id)
    subjects = Subject.objects.filter(is_active=True)

    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        subject_id = request.POST.get("subject")
        new_subject_name = request.POST.get("new_subject_name", "").strip()
        year_group = request.POST.get("year_group", "").strip()
        phase = request.POST.get("phase", "").strip()

        subject = None
        if new_subject_name:
            subject, _ = Subject.objects.get_or_create(
                name=new_subject_name,
                defaults={"applicable_pathways": ["PREP"], "applicable_phases": [1, 2]},
            )
        elif subject_id:
            subject = Subject.objects.filter(pk=subject_id).first()

        if name and subject:
            area.name = name
            area.subject = subject
            area.year_group = int(year_group) if year_group else None
            area.phase = int(phase) if phase else None
            area.save()
            messages.success(request, f'Area "{name}" updated.')
            return redirect("assessments:framework_detail", framework_id=area.framework_id)
        if not name:
            messages.error(request, "Area name is required.")
        if not subject:
            messages.error(request, "Please select or create a subject.")

    return render(request, "assessments/area_form.html", {
        "editing": True,
        "area": area,
        "framework": area.framework,
        "subjects": subjects,
    })


@login_required
@slt_or_subject_lead_required
@require_POST
def delete_area(request, area_id):
    """Delete an area and all its statements."""
    area = get_object_or_404(AssessmentArea, pk=area_id)
    fw_id = area.framework_id
    name = area.name
    area.delete()
    messages.success(request, f'Area "{name}" deleted.')
    return redirect("assessments:framework_detail", framework_id=fw_id)


@login_required
@slt_or_subject_lead_required
def manage_sub_areas(request, area_id):
    """Add/edit/delete levels (sub-areas) within an assessment area."""
    area = get_object_or_404(AssessmentArea, pk=area_id)

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "add":
            name = request.POST.get("name", "").strip()
            if name:
                max_order = area.sub_areas.aggregate(
                    max_order=models.Max("order")
                )["max_order"] or 0
                SubArea.objects.create(area=area, name=name, order=max_order + 1)
                messages.success(request, f'Level "{name}" added.')

        elif action == "delete":
            sub_id = request.POST.get("sub_area_id")
            if sub_id:
                area.sub_areas.filter(pk=sub_id).delete()
                messages.success(request, "Level deleted.")

        elif action == "update":
            sub_id = request.POST.get("sub_area_id")
            name = request.POST.get("name", "").strip()
            if sub_id and name:
                area.sub_areas.filter(pk=sub_id).update(name=name)
                messages.success(request, "Level updated.")

        elif action == "reorder":
            sub_id = request.POST.get("sub_area_id")
            direction = request.POST.get("direction")
            sub = area.sub_areas.filter(pk=sub_id).first()
            if sub and direction in ("up", "down"):
                siblings = list(area.sub_areas.order_by("order", "pk"))
                idx = next((i for i, s in enumerate(siblings) if s.pk == sub.pk), None)
                swap = (idx - 1) if direction == "up" else (idx + 1)
                if idx is not None and 0 <= swap < len(siblings):
                    siblings[idx], siblings[swap] = siblings[swap], siblings[idx]
                    for i, s in enumerate(siblings, start=1):
                        if s.order != i:
                            SubArea.objects.filter(pk=s.pk).update(order=i)

        return redirect("assessments:manage_sub_areas", area_id=area_id)

    sub_areas = area.sub_areas.all()
    context = {"area": area, "sub_areas": sub_areas}
    return render(request, "assessments/manage_sub_areas.html", context)


def _parse_pasted_statements(raw):
    """Split pasted text into statement lines (one per non-empty line).

    Strips common list prefixes such as ``1.``, ``1)``, ``-``, ``*``, ``•``.
    """
    import re

    lines = []
    for line in (raw or "").splitlines():
        text = line.strip()
        if not text:
            continue
        text = re.sub(r"^(?:[-*•]+|\d+[.)])\s+", "", text).strip()
        if text:
            lines.append(text)
    return lines


@login_required
@slt_or_subject_lead_required
def edit_area_statements(request, area_id):
    """Add/edit/reorder statements for an assessment area."""
    area = get_object_or_404(AssessmentArea, pk=area_id)
    sub_areas = area.sub_areas.all()
    bulk_preview = None

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "add":
            text = request.POST.get("statement_text", "").strip()
            sub_area_id = request.POST.get("sub_area_id")
            sub_area = None
            if sub_area_id:
                sub_area = SubArea.objects.filter(pk=sub_area_id, area=area).first()
            if text:
                qs = (
                    area.statements.filter(sub_area=sub_area)
                    if sub_area
                    else area.statements.filter(sub_area__isnull=True)
                )
                max_order = qs.aggregate(max_order=models.Max("order"))["max_order"] or 0
                AssessmentStatement.objects.create(
                    area=area, sub_area=sub_area, statement_text=text, order=max_order + 1
                )
                messages.success(request, "Statement added.")
            return redirect("assessments:edit_area_statements", area_id=area_id)

        elif action == "bulk_preview":
            raw = request.POST.get("bulk_text", "")
            sub_area_id = (request.POST.get("sub_area_id") or "").strip()
            sub_area = None
            if sub_area_id:
                sub_area = SubArea.objects.filter(pk=sub_area_id, area=area).first()
            lines = _parse_pasted_statements(raw)
            if not lines:
                messages.warning(request, "No statements found — paste one statement per line.")
                return redirect("assessments:edit_area_statements", area_id=area_id)
            bulk_preview = {
                "sub_area_key": str(sub_area.pk) if sub_area else "",
                "sub_area": sub_area,
                "lines": lines,
            }
            # Fall through to render with preview (no redirect)

        elif action == "bulk_confirm":
            sub_area_id = (request.POST.get("sub_area_id") or "").strip()
            sub_area = None
            if sub_area_id:
                sub_area = SubArea.objects.filter(pk=sub_area_id, area=area).first()
            lines = [
                t.strip()
                for t in request.POST.getlist("statement_texts")
                if t and t.strip()
            ]
            if not lines:
                messages.warning(request, "Nothing to add — all lines were empty.")
                return redirect("assessments:edit_area_statements", area_id=area_id)
            qs = (
                area.statements.filter(sub_area=sub_area)
                if sub_area
                else area.statements.filter(sub_area__isnull=True)
            )
            max_order = qs.aggregate(max_order=models.Max("order"))["max_order"] or 0
            created = [
                AssessmentStatement(
                    area=area,
                    sub_area=sub_area,
                    statement_text=text,
                    order=max_order + i,
                )
                for i, text in enumerate(lines, start=1)
            ]
            AssessmentStatement.objects.bulk_create(created)
            label = sub_area.name if sub_area else area.name
            messages.success(
                request,
                f"Added {len(created)} statement{'s' if len(created) != 1 else ''} to {label}.",
            )
            return redirect("assessments:edit_area_statements", area_id=area_id)

        elif action == "delete":
            stmt_id = request.POST.get("statement_id")
            if stmt_id:
                area.statements.filter(pk=stmt_id).delete()
                messages.success(request, "Statement deleted.")
            return redirect("assessments:edit_area_statements", area_id=area_id)

        elif action == "update":
            stmt_id = request.POST.get("statement_id")
            text = request.POST.get("statement_text", "").strip()
            if stmt_id and text:
                area.statements.filter(pk=stmt_id).update(statement_text=text)
                messages.success(request, "Statement updated.")
            return redirect("assessments:edit_area_statements", area_id=area_id)

        elif action == "move":
            stmt_id = request.POST.get("statement_id")
            target_sub_area_id = request.POST.get("target_sub_area_id", "").strip()
            if stmt_id:
                stmt = area.statements.filter(pk=stmt_id).first()
                if stmt:
                    if target_sub_area_id:
                        target_sub = SubArea.objects.filter(
                            pk=target_sub_area_id, area=area
                        ).first()
                        if target_sub:
                            stmt.sub_area = target_sub
                            stmt.save(update_fields=["sub_area"])
                            messages.success(
                                request, f"Statement moved to {target_sub.name}."
                            )
                    else:
                        stmt.sub_area = None
                        stmt.save(update_fields=["sub_area"])
                        messages.success(request, "Statement moved to ungrouped.")
            return redirect("assessments:edit_area_statements", area_id=area_id)

        elif action == "reorder":
            stmt_id = request.POST.get("statement_id")
            direction = request.POST.get("direction")
            stmt = area.statements.filter(pk=stmt_id).first()
            if stmt and direction in ("up", "down"):
                siblings = list(
                    area.statements.filter(sub_area=stmt.sub_area).order_by("order", "pk")
                )
                idx = next((i for i, s in enumerate(siblings) if s.pk == stmt.pk), None)
                swap = (idx - 1) if direction == "up" else (idx + 1)
                if idx is not None and 0 <= swap < len(siblings):
                    siblings[idx], siblings[swap] = siblings[swap], siblings[idx]
                    for i, s in enumerate(siblings, start=1):
                        if s.order != i:
                            AssessmentStatement.objects.filter(pk=s.pk).update(order=i)
            return redirect("assessments:edit_area_statements", area_id=area_id)

        elif action == "reorder_list":
            # Full ordered id list for one group (drag-and-drop / in-place arrows).
            raw_ids = request.POST.getlist("statement_ids")
            try:
                ordered_ids = [int(pk) for pk in raw_ids if str(pk).strip()]
            except (TypeError, ValueError):
                ordered_ids = []
            if ordered_ids:
                stmts = list(
                    area.statements.filter(pk__in=ordered_ids).select_related("sub_area")
                )
                by_id = {s.pk: s for s in stmts}
                # Only reorder when every id belongs to this area and one group.
                if len(by_id) == len(ordered_ids):
                    sub_areas = {by_id[pk].sub_area_id for pk in ordered_ids}
                    if len(sub_areas) == 1:
                        for i, pk in enumerate(ordered_ids, start=1):
                            stmt = by_id[pk]
                            if stmt.order != i:
                                AssessmentStatement.objects.filter(pk=pk).update(order=i)
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse({"ok": True})
            return redirect("assessments:edit_area_statements", area_id=area_id)

        else:
            return redirect("assessments:edit_area_statements", area_id=area_id)

    statements = area.statements.all()
    grouped_statements = []
    if sub_areas.exists():
        for sa in sub_areas:
            grouped_statements.append({
                "sub_area": sa,
                "sub_area_key": str(sa.pk),
                "statements": statements.filter(sub_area=sa),
            })
        ungrouped = statements.filter(sub_area__isnull=True)
        show_ungrouped = (
            ungrouped.exists()
            or (bulk_preview is not None and bulk_preview["sub_area_key"] == "")
        )
        if show_ungrouped:
            grouped_statements.insert(0, {
                "sub_area": None,
                "sub_area_key": "",
                "statements": ungrouped,
            })
    else:
        grouped_statements.append({
            "sub_area": None,
            "sub_area_key": "",
            "statements": statements,
        })

    context = {
        "area": area,
        "statements": statements,
        "sub_areas": sub_areas,
        "grouped_statements": grouped_statements,
        "bulk_preview": bulk_preview,
    }
    return render(request, "assessments/edit_area_statements.html", context)


@login_required
@slt_or_subject_lead_required
def import_statements_view(request):
    """Upload a CSV to bulk-import assessment statements."""
    if request.method == "POST":
        csv_file = request.FILES.get("csv_file")
        if not csv_file:
            messages.error(request, "Please select a CSV file.")
            return redirect("assessments:import_statements")

        if not csv_file.name.endswith(".csv"):
            messages.error(request, "File must be a CSV.")
            return redirect("assessments:import_statements")

        raw = csv_file.read()
        decoded = None
        for encoding in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                decoded = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if decoded is None:
            messages.error(
                request,
                "Could not read the file. Please re-save it as CSV UTF-8 and try again.",
            )
            return redirect("assessments:import_statements")

        reader = csv.DictReader(io.StringIO(decoded))

        # Accept headers regardless of case/spacing, plus a few common aliases.
        def _norm_key(k):
            return (k or "").strip().lower().replace(" ", "_").replace("-", "_")

        column_aliases = {
            "framework": ("framework", "framework_name"),
            "subject": ("subject", "subject_name"),
            "area": ("area", "area_name"),
            "level": ("level", "sub_area", "subarea", "level_name", "strand", "step", "sub_level"),
            "statement": ("statement", "statement_text", "descriptor", "objective"),
            "year_group": ("year_group", "year", "yeargroup"),
            "phase": ("phase",),
        }

        def _cell(row_norm, field):
            for alias in column_aliases[field]:
                value = row_norm.get(alias)
                if value:
                    return value.strip()
            return ""

        created = 0
        errors = []
        for i, row in enumerate(reader, start=2):
            try:
                row_norm = {_norm_key(k): (v or "") for k, v in row.items()}
                framework_name = _cell(row_norm, "framework")
                subject_name = _cell(row_norm, "subject")
                area_name = _cell(row_norm, "area")
                level_name = _cell(row_norm, "level")
                statement_text = _cell(row_norm, "statement")
                year_group = _cell(row_norm, "year_group")
                phase = _cell(row_norm, "phase")

                if not all([framework_name, subject_name, area_name, statement_text]):
                    errors.append(f"Row {i}: Missing required fields.")
                    continue

                framework, _ = AssessmentFramework.objects.get_or_create(
                    name=framework_name
                )
                subject, _ = Subject.objects.get_or_create(name=subject_name)
                area, _ = AssessmentArea.objects.get_or_create(
                    framework=framework,
                    subject=subject,
                    name=area_name,
                    defaults={
                        "year_group": int(year_group) if year_group else None,
                        "phase": int(phase) if phase else None,
                    },
                )
                sub_area = None
                if level_name:
                    sub_area, _ = SubArea.objects.get_or_create(
                        area=area, name=level_name,
                    )
                AssessmentStatement.objects.get_or_create(
                    area=area,
                    sub_area=sub_area,
                    statement_text=statement_text,
                    defaults={"order": created},
                )
                created += 1

            except Exception as e:
                errors.append(f"Row {i}: {e}")

        if created:
            messages.success(request, f"Successfully imported {created} statements.")
        if errors:
            messages.warning(request, f"{len(errors)} rows had errors: {'; '.join(errors[:5])}")

        return redirect("assessments:import_statements")

    context = {
        "expected_columns": "framework, subject, area, level (optional), statement, year_group (optional), phase (optional)"
    }
    return render(request, "assessments/import_statements.html", context)


@login_required
@slt_or_subject_lead_required
def create_snapshot(request):
    """Create a termly snapshot of current assessment status."""
    if request.method == "POST":
        current_term = Term.get_current()
        if not current_term:
            messages.error(request, "No current term configured.")
            return redirect("core:dashboard")

        students = Student.objects.filter(is_active=True)
        areas = AssessmentArea.objects.all()
        created = 0

        for student in students:
            for area in areas:
                statements = area.statements.all()
                total = statements.count()
                if total == 0:
                    continue

                counts = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0}
                for statement in statements:
                    latest = (
                        AssessmentRecord.objects.filter(
                            student=student, statement=statement
                        )
                        .order_by("-assessed_date", "-created_at")
                        .first()
                    )
                    if latest:
                        counts[latest.status] = counts.get(latest.status, 0) + 1
                    else:
                        counts["NYA"] += 1

                AssessmentSnapshot.objects.update_or_create(
                    student=student,
                    area=area,
                    term=current_term,
                    defaults={
                        "total_statements": total,
                        "secure_count": counts["SEC"],
                        "developing_count": counts["DEV"],
                        "emerging_count": counts["EME"],
                        "not_assessed_count": counts["NYA"],
                        "snapshot_date": timezone.now().date(),
                    },
                )
                created += 1

        messages.success(request, f"Snapshot created: {created} area records captured.")
        return redirect("core:dashboard")

    return render(request, "assessments/create_snapshot.html")


# ── Frameworks Hub ──────────────────────────────────────────────────

@login_required
def framework_hub(request):
    """Central frameworks landing page — browse, search, create."""
    from evidence.models import MAPPConfig
    from core.models import SchoolSettings

    # Ensure MAPP appears as a framework only when the school enables it
    mapp_config = MAPPConfig.get_active() if SchoolSettings.load().uses_mapp else None
    if mapp_config:
        AssessmentFramework.objects.get_or_create(
            name=MAPP_FRAMEWORK_NAME,
            defaults={
                "description": (
                    "EHCP progress tool (MAPP) — learning priorities on a CSD-style scale "
                    f"({mapp_config.name}, {mapp_config.scale_min}–{mapp_config.scale_max}). "
                    "Not a statement mark scheme; use ladder/tick frameworks for that."
                ),
            },
        )

    q = request.GET.get("q", "").strip()
    frameworks = AssessmentFramework.objects.filter(is_active=True).prefetch_related(
        "areas__statements", "assignments__class_group", "assignments__student",
    )
    if q:
        frameworks = frameworks.filter(name__icontains=q)

    # Annotate with counts
    framework_data = []
    for fw in frameworks:
        is_mapp = fw.name == MAPP_FRAMEWORK_NAME
        areas = fw.areas.all()
        stmt_count = sum(a.statements.count() for a in areas)
        subjects = sorted({a.subject.name for a in areas})
        class_assignments = fw.assignments.filter(class_group__isnull=False).select_related("class_group")
        student_assignments = fw.assignments.filter(student__isnull=False).select_related("student")

        item = {
            "framework": fw,
            "area_count": len(areas),
            "statement_count": stmt_count,
            "subjects": subjects,
            "class_count": class_assignments.count(),
            "student_count": student_assignments.count(),
            "is_mapp": is_mapp,
        }
        if is_mapp and mapp_config:
            dims = list(mapp_config.dimension_configs.values_list("name", flat=True))
            item["mapp_dimensions"] = dims
            item["mapp_scale"] = f"{mapp_config.scale_min}–{mapp_config.scale_max}"

        framework_data.append(item)

    context = {
        "framework_data": framework_data,
        "q": q,
    }
    return render(request, "assessments/framework_hub.html", context)


@login_required
def framework_detail(request, framework_id):
    """Framework detail / builder page — areas, statements, and assignments."""
    from evidence.models import MAPPConfig

    framework = get_object_or_404(
        AssessmentFramework.objects.prefetch_related(
            "areas__subject", "areas__statements",
        ),
        pk=framework_id,
    )
    is_mapp = framework.name == MAPP_FRAMEWORK_NAME
    areas = framework.areas.all()
    class_assignments = (
        FrameworkAssignment.objects.filter(
            framework=framework, class_group__isnull=False
        ).select_related("class_group", "assigned_by")
    )
    student_assignments = (
        FrameworkAssignment.objects.filter(
            framework=framework, student__isnull=False
        ).select_related("student", "assigned_by")
    )
    class_groups = year_classes_qs(request)
    students = Student.objects.filter(is_active=True).order_by(
        "class_group__name", "last_name", "first_name"
    )
    subjects = Subject.objects.filter(is_active=True)

    # IDs already assigned so they can be excluded from checkboxes
    assigned_class_ids = set(class_assignments.values_list("class_group_id", flat=True))
    assigned_student_ids = set(student_assignments.values_list("student_id", flat=True))

    context = {
        "framework": framework,
        "areas": areas,
        "class_assignments": class_assignments,
        "student_assignments": student_assignments,
        "class_groups": class_groups,
        "students": students,
        "subjects": subjects,
        "assigned_class_ids": assigned_class_ids,
        "assigned_student_ids": assigned_student_ids,
        "is_mapp": is_mapp,
    }

    if is_mapp:
        mapp_config = MAPPConfig.get_active()
        if mapp_config:
            context["mapp_config"] = mapp_config
            context["mapp_dimensions"] = mapp_config.dimension_configs.all()

    return render(request, "assessments/framework_detail.html", context)


def _can_edit_framework_guide(user):
    profile = getattr(user, "staffprofile", None)
    return bool(profile and (profile.is_slt or profile.is_subject_lead))


@login_required
def framework_guide(request, framework_id):
    """Teacher-facing guide: understanding, key activities, attachments."""
    framework = get_object_or_404(
        AssessmentFramework.objects.prefetch_related(
            "guide_sections", "guide_attachments"
        ),
        pk=framework_id,
        is_active=True,
    )
    sections = list(framework.guide_sections.all())
    attachments = list(framework.guide_attachments.all())
    return render(
        request,
        "assessments/framework_guide.html",
        {
            "framework": framework,
            "sections": sections,
            "attachments": attachments,
            "can_edit_guide": _can_edit_framework_guide(request.user),
        },
    )


@login_required
@slt_or_subject_lead_required
def framework_guide_edit(request, framework_id):
    """SLT / subject lead editor for guide sections and attachments."""
    framework = get_object_or_404(AssessmentFramework, pk=framework_id)

    if request.method == "POST":
        action = request.POST.get("action", "").strip()

        if action == "add_section":
            title = request.POST.get("title", "").strip()
            body = request.POST.get("body", "").strip()
            if not title:
                messages.error(request, "Section title is required.")
            else:
                next_order = (
                    framework.guide_sections.aggregate(
                        m=models.Max("order")
                    )["m"]
                    or 0
                ) + 1
                FrameworkGuideSection.objects.create(
                    framework=framework,
                    title=title,
                    body=body,
                    order=next_order,
                )
                messages.success(request, "Section added.")

        elif action == "update_section":
            section = get_object_or_404(
                FrameworkGuideSection, pk=request.POST.get("section_id"),
                framework=framework,
            )
            title = request.POST.get("title", "").strip()
            body = request.POST.get("body", "").strip()
            if not title:
                messages.error(request, "Section title is required.")
            else:
                section.title = title
                section.body = body
                section.save(update_fields=["title", "body"])
                messages.success(request, "Section updated.")

        elif action == "delete_section":
            section = get_object_or_404(
                FrameworkGuideSection, pk=request.POST.get("section_id"),
                framework=framework,
            )
            section.delete()
            messages.success(request, "Section deleted.")

        elif action == "move_section":
            section = get_object_or_404(
                FrameworkGuideSection, pk=request.POST.get("section_id"),
                framework=framework,
            )
            direction = request.POST.get("direction")
            siblings = list(framework.guide_sections.order_by("order", "pk"))
            try:
                idx = next(i for i, s in enumerate(siblings) if s.pk == section.pk)
            except StopIteration:
                idx = -1
            swap_with = None
            if direction == "up" and idx > 0:
                swap_with = siblings[idx - 1]
            elif direction == "down" and 0 <= idx < len(siblings) - 1:
                swap_with = siblings[idx + 1]
            if swap_with:
                section.order, swap_with.order = swap_with.order, section.order
                # Ensure distinct orders if they were equal
                if section.order == swap_with.order:
                    section.order = idx - 1 if direction == "up" else idx + 1
                    swap_with.order = idx
                section.save(update_fields=["order"])
                swap_with.save(update_fields=["order"])
                messages.success(request, "Section order updated.")

        elif action == "seed_defaults":
            if not framework.guide_sections.exists():
                defaults = [
                    ("Understanding", ""),
                    ("Key activities", ""),
                    ("Assessment notes", ""),
                ]
                for i, (title, body) in enumerate(defaults, start=1):
                    FrameworkGuideSection.objects.create(
                        framework=framework,
                        title=title,
                        body=body,
                        order=i,
                    )
                messages.success(request, "Starter sections added — fill them in below.")
            else:
                messages.info(request, "This guide already has sections.")

        elif action == "add_attachment":
            title = request.POST.get("title", "").strip()
            upload = request.FILES.get("file")
            if not upload:
                messages.error(request, "Choose a file to upload.")
            else:
                if not title:
                    title = upload.name
                next_order = (
                    framework.guide_attachments.aggregate(
                        m=models.Max("order")
                    )["m"]
                    or 0
                ) + 1
                FrameworkAttachment.objects.create(
                    framework=framework,
                    title=title,
                    file=upload,
                    original_filename=upload.name,
                    uploaded_by=request.user,
                    order=next_order,
                )
                messages.success(request, "Attachment uploaded.")

        elif action == "delete_attachment":
            att = get_object_or_404(
                FrameworkAttachment, pk=request.POST.get("attachment_id"),
                framework=framework,
            )
            if att.file:
                att.file.delete(save=False)
            att.delete()
            messages.success(request, "Attachment removed.")

        else:
            messages.error(request, "Unknown action.")

        return redirect("assessments:framework_guide_edit", framework_id=framework.pk)

    sections = list(framework.guide_sections.all())
    attachments = list(framework.guide_attachments.all())
    return render(
        request,
        "assessments/framework_guide_edit.html",
        {
            "framework": framework,
            "sections": sections,
            "attachments": attachments,
        },
    )


@login_required
@slt_or_subject_lead_required
def mapp_configure(request):
    """In-app page to configure the active MAPP config and its dimensions."""
    from evidence.models import MAPPConfig, MAPPDimensionConfig

    mapp_config = MAPPConfig.get_active()
    if not mapp_config:
        messages.error(request, "No active MAPP configuration found.")
        return redirect("assessments:framework_hub")

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "update_config":
            name = request.POST.get("name", "").strip()
            scale_min = request.POST.get("scale_min")
            scale_max = request.POST.get("scale_max")
            if name and scale_min and scale_max:
                mapp_config.name = name
                mapp_config.scale_min = int(scale_min)
                mapp_config.scale_max = int(scale_max)
                mapp_config.save()
                messages.success(request, "MAPP configuration updated.")
            else:
                messages.error(request, "All fields are required.")

        elif action == "add_dimension":
            code = request.POST.get("code", "").strip().upper()
            dim_name = request.POST.get("dim_name", "").strip()
            order = request.POST.get("order", "0")
            if code and dim_name:
                if mapp_config.dimension_configs.filter(code=code).exists():
                    messages.error(request, f"Dimension code '{code}' already exists.")
                else:
                    MAPPDimensionConfig.objects.create(
                        config=mapp_config, code=code, name=dim_name,
                        order=int(order) if order.isdigit() else 0,
                    )
                    messages.success(request, f"Dimension '{code}' added.")
            else:
                messages.error(request, "Code and name are required.")

        elif action == "update_dimension":
            dim_id = request.POST.get("dimension_id")
            dim = MAPPDimensionConfig.objects.filter(pk=dim_id, config=mapp_config).first()
            if dim:
                code = request.POST.get("code", "").strip().upper()
                dim_name = request.POST.get("dim_name", "").strip()
                order = request.POST.get("order", "0")
                if code and dim_name:
                    dim.code = code
                    dim.name = dim_name
                    dim.order = int(order) if order.isdigit() else 0
                    dim.save()
                    messages.success(request, f"Dimension '{code}' updated.")

        elif action == "delete_dimension":
            dim_id = request.POST.get("dimension_id")
            dim = MAPPDimensionConfig.objects.filter(pk=dim_id, config=mapp_config).first()
            if dim:
                dim.delete()
                messages.success(request, "Dimension removed.")

        return redirect("assessments:mapp_configure")

    dimensions = mapp_config.dimension_configs.order_by("order")
    # Find the MAPP framework record for the breadcrumb link
    mapp_framework = AssessmentFramework.objects.filter(name=MAPP_FRAMEWORK_NAME).first()

    return render(request, "assessments/mapp_configure.html", {
        "mapp_config": mapp_config,
        "dimensions": dimensions,
        "mapp_framework": mapp_framework,
    })


@login_required
@slt_or_subject_lead_required
@require_POST
def framework_assign(request, framework_id):
    """Assign a framework to class groups and/or students."""
    framework = get_object_or_404(AssessmentFramework, pk=framework_id)

    class_ids = request.POST.getlist("class_ids")
    student_ids = request.POST.getlist("student_ids")
    created = 0

    for cid in class_ids:
        cg = ClassGroup.objects.filter(pk=cid).first()
        if cg:
            _, was_created = FrameworkAssignment.objects.get_or_create(
                framework=framework, class_group=cg,
                defaults={"assigned_by": request.user},
            )
            if was_created:
                created += 1

    for sid in student_ids:
        st = Student.objects.filter(pk=sid, is_active=True).first()
        if st:
            _, was_created = FrameworkAssignment.objects.get_or_create(
                framework=framework, student=st,
                defaults={"assigned_by": request.user},
            )
            if was_created:
                created += 1

    if created:
        messages.success(request, f"Framework assigned ({created} new assignment{'s' if created != 1 else ''}).")
    else:
        messages.info(request, "No new assignments — already assigned.")
    return redirect("assessments:framework_detail", framework_id=framework_id)


@login_required
@slt_or_subject_lead_required
@require_POST
def framework_unassign(request, assignment_id):
    """Remove a single framework assignment."""
    assignment = get_object_or_404(FrameworkAssignment, pk=assignment_id)
    fw_id = assignment.framework_id
    assignment.delete()
    messages.success(request, "Assignment removed.")
    return redirect("assessments:framework_detail", framework_id=fw_id)


@login_required
@slt_or_subject_lead_required
def personalise_framework(request, framework_id, student_id):
    """Select which statements from a framework are relevant for a student."""
    framework = get_object_or_404(
        AssessmentFramework.objects.prefetch_related("areas__subject", "areas__statements"),
        pk=framework_id,
    )
    student = get_object_or_404(Student, pk=student_id)
    areas = framework.areas.all()

    # Do not create an empty personalisation on GET — that previously left
    # zero-statement rows that confused other screens.
    pf = PersonalisedFramework.objects.filter(
        student=student, framework=framework,
    ).first()
    selected_ids = set(pf.statements.values_list("pk", flat=True)) if pf else set()

    if request.method == "POST":
        chosen_ids = set(map(int, request.POST.getlist("statement_ids")))
        # Validate that all chosen IDs belong to this framework
        valid_ids = set(
            AssessmentStatement.objects.filter(
                area__framework=framework, pk__in=chosen_ids
            ).values_list("pk", flat=True)
        )
        pf, _ = PersonalisedFramework.objects.get_or_create(
            student=student, framework=framework,
        )
        pf.statements.set(valid_ids)
        messages.success(
            request,
            f"Personalisation saved — {len(valid_ids)} statement{'s' if len(valid_ids) != 1 else ''} selected for {student.full_name}.",
        )
        return redirect(
            "assessments:personalise_framework",
            framework_id=framework_id,
            student_id=student_id,
        )

    # Count total statements for the summary
    total_statements = sum(a.statements.count() for a in areas)

    return render(request, "assessments/personalise_framework.html", {
        "framework": framework,
        "student": student,
        "areas": areas,
        "selected_ids": selected_ids,
        "total_statements": total_statements,
    })


# ── Class Progress ──────────────────────────────────────────────────


def _cp_date_range(request):
    """Parse date-range filters for class progress. Returns (date_from, date_to, period_label)."""
    from datetime import date as dt_date

    raw_from = request.GET.get("date_from", "").strip()
    raw_to = request.GET.get("date_to", "").strip()

    if raw_from or raw_to:
        df = dt_date.fromisoformat(raw_from) if raw_from else None
        dt = dt_date.fromisoformat(raw_to) if raw_to else None
        label = ""
        if df and dt:
            label = f"{df:%d-%m-%Y} – {dt:%d-%m-%Y}"
        elif df:
            label = f"From {df:%d-%m-%Y}"
        elif dt:
            label = f"Up to {dt:%d-%m-%Y}"
        return df, dt, label

    term_id = request.GET.get("term", "").strip()
    if term_id:
        try:
            term = Term.objects.select_related("academic_year").get(pk=int(term_id))
            return term.start_date, term.end_date, str(term)
        except (Term.DoesNotExist, ValueError):
            pass

    ay_id = request.GET.get("academic_year", "").strip()
    if ay_id:
        try:
            ay = AcademicYear.objects.get(pk=int(ay_id))
            return ay.start_date, ay.end_date, ay.name
        except (AcademicYear.DoesNotExist, ValueError):
            pass

    # Default: all time (no date filtering)
    return None, None, "All time"


def _sub_area_sort_key(sub_area):
    """Sort sub-areas sensibly when ``order`` is duplicated (e.g. all 0)."""
    import re

    name = sub_area.name or ""
    m = re.match(r"Year\s+(\d+)", name, re.I)
    if m:
        return (0, int(m.group(1)), name)
    m = re.match(r"Years\s+(\d+)", name, re.I)
    if m:
        return (0, int(m.group(1)), name)
    m = re.match(r"^(\d+)\.", name)
    if m:
        return (1, int(m.group(1)), name)
    return (2, sub_area.order, name, sub_area.pk)


def _cp_build_data(request, class_group, date_from=None, date_to=None,
                   students_override=None, fw_ids_override=None):
    """Core data builder for class progress — used by the page and exports.

    Returns dict with keys: students, area_data, subjects, selected_subject,
    selected_area, chart_data, pathway_choices, phase_choices.

    ``students_override`` (a queryset of active students) and
    ``fw_ids_override`` (a set of framework ids) let custom student groups
    reuse this builder without a backing ClassGroup.
    """
    from django.db.models import OuterRef, Subquery

    if students_override is not None:
        students_qs = students_override
    else:
        students_qs = class_group.students.filter(is_active=True)

    # Pathway filter
    pathways = request.GET.getlist("pathway")
    if pathways:
        students_qs = students_qs.filter(pathway__in=pathways)

    # Phase filter
    phases = request.GET.getlist("phase")
    if phases:
        students_qs = students_qs.filter(phase__in=[int(p) for p in phases])

    students = list(students_qs.order_by("last_name", "first_name"))
    student_ids = [s.pk for s in students]

    # Frameworks assigned to this class (or supplied for a custom group)
    if fw_ids_override is not None:
        assigned_fw_ids = set(fw_ids_override)
    else:
        assigned_fw_ids = set(
            FrameworkAssignment.objects.filter(
                class_group=class_group, framework__is_active=True
            ).values_list("framework_id", flat=True)
        )

    if assigned_fw_ids:
        areas = AssessmentArea.objects.filter(
            framework_id__in=assigned_fw_ids
        ).select_related("subject", "framework").prefetch_related("statements")
    else:
        areas = AssessmentArea.objects.filter(
            framework__is_active=True
        ).select_related("subject", "framework").prefetch_related("statements")

    # Subject filter
    subject_id = request.GET.get("subject")
    subjects = Subject.objects.filter(
        pk__in=areas.values_list("subject_id", flat=True).distinct()
    ).order_by("name")
    if subject_id:
        areas = areas.filter(subject_id=subject_id)

    # Area filter
    selected_area = request.GET.get("area")
    all_areas_for_picker = list(areas)
    if selected_area:
        areas = areas.filter(pk=selected_area)

    # Build latest-status lookup within the date window
    rec_qs = AssessmentRecord.objects.filter(student_id__in=student_ids)
    if date_from:
        rec_qs = rec_qs.filter(assessed_date__gte=date_from)
    if date_to:
        rec_qs = rec_qs.filter(assessed_date__lte=date_to)

    # Infer per-student working level by sub-area (not order — many frameworks use order=0).
    from collections import Counter

    _subject_counts = {}
    _area_counts = {}
    for row in rec_qs.filter(
        statement__sub_area__isnull=False,
        status__in=("EME", "DEV", "SEC"),
    ).values("student_id", "statement__area__subject_id", "statement__area_id", "statement__sub_area_id"):
        sk = (row["student_id"], row["statement__area__subject_id"])
        ak = (row["student_id"], row["statement__area_id"])
        sa = row["statement__sub_area_id"]
        _subject_counts.setdefault(sk, Counter())[sa] += 1
        _area_counts.setdefault(ak, Counter())[sa] += 1

    student_subject_floor = {
        key: cnt.most_common(1)[0][0] for key, cnt in _subject_counts.items()
    }
    student_area_floor = {
        key: cnt.most_common(1)[0][0] for key, cnt in _area_counts.items()
    }

    area_level_labels = {
        sa.pk: sa.name
        for sa in SubArea.objects.filter(area__in=areas)
    }

    statement_meta = {
        sid: (subject_id, area_id, sub_area_id)
        for sid, subject_id, area_id, sub_area_id in AssessmentStatement.objects.filter(
            area__in=areas
        ).values_list("pk", "area__subject_id", "area_id", "sub_area_id")
    }

    def _statement_visible_for_student(student_id, statement_id):
        """For non-level-grouped areas, only show statements at the student's working level."""
        subject_id, _area_id, sub_area_id = statement_meta.get(
            statement_id, (None, None, None)
        )
        if sub_area_id is None:
            return True
        floor_sub_area = student_subject_floor.get((student_id, subject_id))
        if floor_sub_area is None:
            return True
        return sub_area_id == floor_sub_area

    def _build_row_payload(student, level_rows=None, counts=None, total=0, level_label=None,
                           extra_levels=None, collapse_id=""):
        """Build a student row. Level-based areas use ``level_rows``; others use ``counts``."""
        if level_rows is not None:
            combined = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0}
            for lr in level_rows:
                for k in combined:
                    combined[k] += lr["counts"][k]
            total = sum(combined.values())
            return {
                "student": student,
                "level_rows": level_rows,
                "level_label": None,
                "counts": combined,
                "total": total,
                "pct_secure": round(combined["SEC"] / total * 100) if total else 0,
                "pct_developing": round(combined["DEV"] / total * 100) if total else 0,
                "pct_emerging": round(combined["EME"] / total * 100) if total else 0,
                "pct_nya": round(combined["NYA"] / total * 100) if total else 0,
                "extra_levels": [],
                "collapse_id": collapse_id,
            }
        return {
            "student": student,
            "level_rows": [],
            "level_label": level_label,
            "counts": counts,
            "total": total,
            "pct_secure": round(counts["SEC"] / total * 100) if total else 0,
            "pct_developing": round(counts["DEV"] / total * 100) if total else 0,
            "pct_emerging": round(counts["EME"] / total * 100) if total else 0,
            "pct_nya": round(counts["NYA"] / total * 100) if total else 0,
            "extra_levels": extra_levels or [],
            "collapse_id": collapse_id,
        }

    latest_records = (
        rec_qs.values("student_id", "statement_id")
        .annotate(latest_id=models.Max("id"))
    )
    latest_ids = [r["latest_id"] for r in latest_records]
    status_lookup = {}
    if latest_ids:
        for rec in AssessmentRecord.objects.filter(id__in=latest_ids).values(
            "student_id", "statement_id", "status"
        ):
            status_lookup[(rec["student_id"], rec["statement_id"])] = rec["status"]

    # Build per-student, per-area summary
    area_data = []
    for area in areas:
        stmt_ids = [s.pk for s in area.statements.all()]
        if not stmt_ids:
            continue
        has_levels = SubArea.objects.filter(area=area).exists()
        sub_areas = sorted(
            SubArea.objects.filter(area=area),
            key=_sub_area_sort_key,
        )
        level_stmt_ids = {}
        for sid in stmt_ids:
            _subject_id, area_id, sub_area_id = statement_meta.get(sid, (None, None, None))
            if area_id != area.pk or sub_area_id is None:
                continue
            level_stmt_ids.setdefault(sub_area_id, []).append(sid)

        student_rows = []
        area_totals = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0, "total": 0}
        for student in students:
            if has_levels:
                per_level_rows = []
                for sub_area in sub_areas:
                    sids = level_stmt_ids.get(sub_area.pk, [])
                    if not sids:
                        continue
                    level_counts = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0}
                    for sid in sids:
                        st = status_lookup.get((student.pk, sid))
                        if st is None:
                            continue
                        level_counts[st] += 1

                    level_total = (
                        level_counts["SEC"] + level_counts["DEV"]
                        + level_counts["EME"] + level_counts["NYA"]
                    )

                    if level_total > 0:
                        per_level_rows.append({
                            "sub_area_id": sub_area.pk,
                            "level_label": area_level_labels.get(sub_area.pk, sub_area.name),
                            "counts": level_counts,
                            "total": level_total,
                            "pct_secure": round(level_counts["SEC"] / level_total * 100) if level_total else 0,
                            "pct_developing": round(level_counts["DEV"] / level_total * 100) if level_total else 0,
                            "pct_emerging": round(level_counts["EME"] / level_total * 100) if level_total else 0,
                            "pct_nya": 0,
                            "collapse_id": f"area-{area.pk}-student-{student.pk}-level-{sub_area.pk}",
                        })

                if per_level_rows:
                    row_payload = _build_row_payload(
                        student=student,
                        level_rows=per_level_rows,
                        collapse_id=f"area-{area.pk}-student-{student.pk}-levels",
                    )
                    student_rows.append(row_payload)

                    for lr in per_level_rows:
                        for k in lr["counts"]:
                            area_totals[k] += lr["counts"][k]
                        area_totals["total"] += lr["total"]
                else:
                    counts = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0}
                    student_rows.append(
                        _build_row_payload(
                            student=student,
                            level_label=None,
                            counts=counts,
                            total=0,
                        )
                    )
            else:
                counts = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0}
                visible_stmt_ids = [
                    sid for sid in stmt_ids
                    if _statement_visible_for_student(student.pk, sid)
                ]
                total = 0
                for sid in visible_stmt_ids:
                    st = status_lookup.get((student.pk, sid))
                    if st is None:
                        continue
                    counts[st] += 1
                    total += 1

                student_rows.append(
                    _build_row_payload(
                        student=student,
                        level_label=None,
                        counts=counts,
                        total=total,
                    )
                )
                for k in counts:
                    area_totals[k] += counts[k]
                area_totals["total"] += total

        at = area_totals["total"] or 1
        area_data.append({
            "area": area,
            "student_rows": student_rows,
            "totals": area_totals,
            "pcts": {k: round(v / at * 100) for k, v in area_totals.items() if k != "total"},
        })

    # Chart data
    chart_qs = AssessmentRecord.objects.filter(
        student_id__in=student_ids
    ).order_by("assessed_date")
    if date_from:
        chart_qs = chart_qs.filter(assessed_date__gte=date_from)
    if date_to:
        chart_qs = chart_qs.filter(assessed_date__lte=date_to)
    if subject_id:
        chart_qs = chart_qs.filter(statement__area__subject_id=subject_id)
    elif assigned_fw_ids:
        chart_qs = chart_qs.filter(statement__area__framework_id__in=assigned_fw_ids)
    if selected_area:
        chart_qs = chart_qs.filter(statement__area_id=selected_area)

    student_name_map = {s.pk: s.full_name for s in students}
    chart_raw = {}
    for rec in chart_qs.values("student_id", "assessed_date", "status"):
        name = student_name_map.get(rec["student_id"])
        if not name:
            continue
        d = rec["assessed_date"].isoformat()
        chart_raw.setdefault(name, {}).setdefault(d, []).append(
            STATUS_VALUE.get(rec["status"], 0)
        )
    chart_data = {}
    for name, date_map in chart_raw.items():
        sorted_dates = sorted(date_map.keys())
        cum_total = 0
        cum_count = 0
        cum_counts = {"sec": 0, "dev": 0, "eme": 0, "nya": 0}
        val_to_key = {3: "sec", 2: "dev", 1: "eme", 0: "nya"}
        points = []
        for d in sorted_dates:
            day_count = len(date_map[d])
            for v in date_map[d]:
                cum_total += v
                cum_count += 1
                cum_counts[val_to_key[v]] += 1
            points.append({
                "date": d,
                "avg": round(cum_total / cum_count, 2) if cum_count else 0,
                "count": cum_count,
                "day": day_count,
                "sec": cum_counts["sec"],
                "dev": cum_counts["dev"],
                "eme": cum_counts["eme"],
                "nya": cum_counts["nya"],
            })
        chart_data[name] = points

    return {
        "students": students,
        "area_data": area_data,
        "all_areas": all_areas_for_picker,
        "subjects": subjects,
        "selected_subject": subject_id,
        "selected_area": selected_area,
        "chart_data": chart_data,
        "chart_data_json": json.dumps(chart_data),
        "pathway_choices": Student.PATHWAY_CHOICES,
        "phase_choices": Student.PHASE_CHOICES,
        "selected_pathways": pathways,
        "selected_phases": phases,
    }


def _cp_chart_context(request, class_group, data, fw_ids_override=None):
    """Build the chart-partial context (subject/area/level breakdowns + trend) for a class.

    Mirrors students.views.student_progress so the partial templates/students/_progress_charts.html
    can render for an entire class with one line per student on the trend chart.

    ``fw_ids_override`` lets custom student groups supply their own framework
    ids instead of deriving them from a ClassGroup.
    """
    students = data["students"]
    student_ids = [s.pk for s in students]

    if fw_ids_override is not None:
        assigned_fw_ids = set(fw_ids_override)
    else:
        assigned_fw_ids = set(
            FrameworkAssignment.objects.filter(
                class_group=class_group, framework__is_active=True
            ).values_list("framework_id", flat=True)
        )

    # Subjects available for this class
    if assigned_fw_ids:
        subjects = list(
            Subject.objects.filter(
                pk__in=AssessmentArea.objects.filter(
                    framework_id__in=assigned_fw_ids
                ).values_list("subject_id", flat=True).distinct()
            ).order_by("name")
        )
    else:
        subjects = list(data["subjects"])

    # Resolve focus
    focus_subject = None
    focus_area = None
    subj_id = request.GET.get("subject")
    if subj_id:
        try:
            focus_subject = Subject.objects.get(pk=int(subj_id))
        except (Subject.DoesNotExist, ValueError):
            focus_subject = None
    area_id = request.GET.get("area")
    if area_id and focus_subject:
        try:
            focus_area = AssessmentArea.objects.get(pk=int(area_id), subject=focus_subject)
        except (AssessmentArea.DoesNotExist, ValueError):
            focus_area = None

    # Infer per-student, per-subject working level for class charts/tables.
    floor_qs = AssessmentRecord.objects.filter(student_id__in=student_ids)
    student_subject_floor = {
        (row["student_id"], row["statement__area__subject_id"]): row["max_order"]
        for row in (
            floor_qs.filter(
                statement__sub_area__isnull=False,
                status__in=("EME", "DEV", "SEC"),
            )
            .values("student_id", "statement__area__subject_id")
            .annotate(max_order=models.Max("statement__sub_area__order"))
        )
        if row["max_order"] is not None
    }

    statement_meta = {
        sid: (subject_id, sub_order)
        for sid, subject_id, sub_order in AssessmentStatement.objects.filter(
            area__framework_id__in=assigned_fw_ids if assigned_fw_ids else AssessmentArea.objects.filter(framework__is_active=True).values_list("framework_id", flat=True)
        ).values_list("pk", "area__subject_id", "sub_area__order")
    }

    def _statement_visible_for_student(student_id, statement_id):
        subject_id, sub_order = statement_meta.get(statement_id, (None, None))
        floor = student_subject_floor.get((student_id, subject_id))
        if floor is None:
            return True
        # Topics with no level (e.g. Maths Topic 0) stay visible alongside the
        # student's current working level — don't hide them just because floor exists.
        if sub_order is None:
            return True
        return sub_order == floor

    def _latest_map(statement_ids):
        ids = list(statement_ids)
        if not student_ids or not ids:
            return {}
        latest = {}
        for r in (
            AssessmentRecord.objects
            .filter(student_id__in=student_ids, statement_id__in=ids)
            .order_by("-assessed_date", "-id")
            .values("student_id", "statement_id", "status")
        ):
            k = (r["student_id"], r["statement_id"])
            if k not in latest:
                latest[k] = r["status"]
        return latest

    def _counts_for(statement_ids):
        ids = list(statement_ids)
        latest = _latest_map(ids)
        counts = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0}
        total = 0
        for sid in ids:
            for stu_id in student_ids:
                if not _statement_visible_for_student(stu_id, sid):
                    continue
                status = latest.get((stu_id, sid))
                if status is None:
                    continue
                counts[status] += 1
                total += 1
        return counts, total

    def _area_qs(subject):
        qs = AssessmentArea.objects.filter(subject=subject)
        if assigned_fw_ids:
            qs = qs.filter(framework_id__in=assigned_fw_ids)
        return qs.order_by("name")

    # Per-subject summary
    subject_summaries = []
    for subj in subjects:
        stmt_qs = AssessmentStatement.objects.filter(area__subject=subj)
        if assigned_fw_ids:
            stmt_qs = stmt_qs.filter(area__framework_id__in=assigned_fw_ids)
        counts, total = _counts_for(stmt_qs.values_list("pk", flat=True))
        if total == 0:
            continue
        subject_summaries.append({
            "subject": subj, "total": total,
            "secure": counts["SEC"], "developing": counts["DEV"],
            "emerging": counts["EME"], "not_yet": counts["NYA"],
        })

    # Area breakdown
    area_breakdown = []
    if focus_subject:
        for area in _area_qs(focus_subject):
            counts, total = _counts_for(area.statements.values_list("pk", flat=True))
            if total == 0:
                continue
            area_breakdown.append({
                "area": area, "total": total,
                "secure": counts["SEC"], "developing": counts["DEV"],
                "emerging": counts["EME"], "not_yet": counts["NYA"],
            })

    # Level breakdown (focus area)
    level_breakdown = []
    if focus_area:
        sub_areas = list(SubArea.objects.filter(area=focus_area).order_by("name"))
        groups = [(sa.name, list(sa.statements.values_list("pk", flat=True))) for sa in sub_areas]
        unsorted_ids = list(
            focus_area.statements.filter(sub_area__isnull=True).values_list("pk", flat=True)
        )
        if unsorted_ids:
            groups.append(("(no level)", unsorted_ids))
        for name, ids in groups:
            counts, total = _counts_for(ids)
            if total == 0:
                continue
            level_breakdown.append({
                "name": name, "total": total,
                "secure": counts["SEC"], "developing": counts["DEV"],
                "emerging": counts["EME"], "not_yet": counts["NYA"],
            })

    # Topic + level breakdown (focus subject, no focus area)
    topic_level_breakdown = []
    if focus_subject and not focus_area:
        for area in _area_qs(focus_subject):
            sub_areas = list(SubArea.objects.filter(area=area).order_by("name"))
            for sa in sub_areas:
                counts, total = _counts_for(sa.statements.values_list("pk", flat=True))
                if total == 0:
                    continue
                topic_level_breakdown.append({
                    "name": f"{area.name} — {sa.name}",
                    "total": total,
                    "secure": counts["SEC"], "developing": counts["DEV"],
                    "emerging": counts["EME"], "not_yet": counts["NYA"],
                })

    # Overall totals, focus-aware
    if focus_area:
        src = level_breakdown
    elif focus_subject:
        src = area_breakdown
    else:
        src = subject_summaries
    overall_total = sum(x["total"] for x in src)
    overall_secure = sum(x["secure"] for x in src)
    overall_developing = sum(x["developing"] for x in src)
    overall_emerging = sum(x["emerging"] for x in src)
    overall_nya = sum(x["not_yet"] for x in src)

    # Trend — one series per student (% Secure by term)
    snap_qs = AssessmentSnapshot.objects.filter(student_id__in=student_ids)
    if focus_area:
        snap_qs = snap_qs.filter(area=focus_area)
    elif focus_subject:
        snap_qs = snap_qs.filter(area__subject=focus_subject)
    snap_qs = snap_qs.select_related("term__academic_year", "student").order_by(
        "term__academic_year__start_date", "term__start_date"
    )
    term_order = []
    trend_map = {}
    for snap in snap_qs:
        term_label = str(snap.term)
        if term_label not in term_order:
            term_order.append(term_label)
        name = snap.student.full_name
        bucket = trend_map.setdefault(name, {})
        agg = bucket.setdefault(term_label, {"sec": 0, "total": 0})
        agg["sec"] += snap.secure_count
        agg["total"] += snap.total_statements
    trend_data = {
        name: [
            round((bucket[t]["sec"] / bucket[t]["total"]) * 100, 1)
            if t in bucket and bucket[t]["total"] else None
            for t in term_order
        ]
        for name, bucket in trend_map.items()
    }

    # ── Gap drill-down for the Overall doughnut (class progress) ──
    # Root looks identical; click a status → subjects/topics → students.
    from collections import defaultdict
    from django.urls import reverse

    STATUS_DRILL = [
        ("NYA", "Not Assessed", "#6c757d"),
        ("EME", "Emerging", "#dc3545"),
        ("DEV", "Developing", "#fd7e14"),
        ("SEC", "Secure", "#198754"),
    ]
    student_by_id = {s.pk: s for s in students}

    def _student_rows_for_status(statement_ids, status_code):
        ids = list(statement_ids)
        latest = _latest_map(ids)
        stmt_info = {}
        stmt_order = {}
        for row in AssessmentStatement.objects.filter(pk__in=ids).values(
            "pk", "statement_text", "area__name", "area__order", "order"
        ):
            stmt_info[row["pk"]] = {
                "text": row["statement_text"],
                "topic": row["area__name"] or "",
            }
            stmt_order[row["pk"]] = (row["area__order"] or 0, row["order"] or 0)

        by_student = defaultdict(list)
        for sid in ids:
            info = stmt_info.get(sid)
            if not info:
                continue
            for stu_id in student_ids:
                if not _statement_visible_for_student(stu_id, sid):
                    continue
                if latest.get((stu_id, sid)) == status_code:
                    by_student[stu_id].append({
                        "id": sid,
                        "text": info["text"],
                        "topic": info["topic"],
                    })

        rows = []
        for stu_id, stmts in sorted(
            by_student.items(),
            key=lambda x: (
                -len(x[1]),
                student_by_id.get(x[0]).last_name if student_by_id.get(x[0]) else "",
            ),
        ):
            stu = student_by_id.get(stu_id)
            if not stu:
                continue
            stmts.sort(key=lambda s: (*stmt_order.get(s["id"], (0, 0)), s["text"]))
            rows.append({
                "id": stu_id,
                "name": stu.full_name,
                "count": len(stmts),
                "url": reverse("students:progress", args=[stu_id]),
                "statements": stmts,
            })
        return rows

    if focus_area:
        drill_mode = "students_direct"
        group_label = "Student"
        drill_groups = None
        focus_stmt_ids = list(focus_area.statements.values_list("pk", flat=True))
    elif focus_subject:
        drill_mode = "groups"
        group_label = "Topic"
        drill_groups = [
            (a["area"].pk, a["area"].name, list(a["area"].statements.values_list("pk", flat=True)))
            for a in area_breakdown
        ]
        focus_stmt_ids = None
    else:
        drill_mode = "groups"
        group_label = "Subject"
        drill_groups = []
        for s in subject_summaries:
            stmt_qs = AssessmentStatement.objects.filter(area__subject=s["subject"])
            if assigned_fw_ids:
                stmt_qs = stmt_qs.filter(area__framework_id__in=assigned_fw_ids)
            drill_groups.append((
                s["subject"].pk,
                s["subject"].name,
                list(stmt_qs.values_list("pk", flat=True)),
            ))
        focus_stmt_ids = None

    gap_drill = {
        "enabled": True,
        "mode": drill_mode,
        "group_label": group_label,
        "statuses": {},
    }
    for code, label, colour in STATUS_DRILL:
        if drill_mode == "students_direct":
            students_rows = _student_rows_for_status(focus_stmt_ids, code)
            if not students_rows:
                continue
            gap_drill["statuses"][label] = {
                "code": code,
                "color": colour,
                "groups": [],
                "students": students_rows,
            }
        else:
            groups_out = []
            for gid, gname, stmt_ids in drill_groups:
                students_rows = _student_rows_for_status(stmt_ids, code)
                mark_count = sum(r["count"] for r in students_rows)
                if mark_count <= 0:
                    continue
                groups_out.append({
                    "id": gid,
                    "name": gname,
                    "count": mark_count,
                    "students": students_rows,
                })
            groups_out.sort(key=lambda g: -g["count"])
            if not groups_out:
                continue
            gap_drill["statuses"][label] = {
                "code": code,
                "color": colour,
                "groups": groups_out,
                "students": [],
            }

    # JSON shapes for the partial
    def _to_chart(items, key):
        return [{
            "name": getattr(it[key], "name", str(it[key])),
            "id": getattr(it[key], "pk", None),
            "secure": it["secure"], "developing": it["developing"],
            "emerging": it["emerging"], "not_yet": it["not_yet"], "total": it["total"],
        } for it in items]

    def _to_chart_named(items):
        return [{
            "name": it["name"],
            "secure": it["secure"], "developing": it["developing"],
            "emerging": it["emerging"], "not_yet": it["not_yet"], "total": it["total"],
        } for it in items]

    return {
        # Override the subjects queryset from _cp_build_data with the focus-friendly list
        "subjects": subjects,
        "subject_summaries": subject_summaries,
        "subject_permissions": {},
        "focus_subject": focus_subject,
        "focus_area": focus_area,
        "area_breakdown": area_breakdown,
        "level_breakdown": level_breakdown,
        "topic_level_breakdown": topic_level_breakdown,
        "subject_chart_data": _to_chart(subject_summaries, "subject"),
        "area_chart_data": _to_chart(area_breakdown, "area") if area_breakdown else [],
        "level_chart_data": _to_chart_named(level_breakdown),
        "topic_level_chart_data": _to_chart_named(topic_level_breakdown),
        "trend_terms": term_order,
        "trend_data": trend_data,
        "overall_total": overall_total,
        "overall_secure": overall_secure,
        "overall_developing": overall_developing,
        "overall_emerging": overall_emerging,
        "overall_nya": overall_nya,
        "gap_drill": gap_drill,
    }


@login_required
def class_progress(request, class_id):
    """Show assessment progress for all students in a class, broken down by subject/area."""
    class_group = get_object_or_404(ClassGroup, pk=class_id)
    date_from, date_to, period_label = _cp_date_range(request)
    data = _cp_build_data(request, class_group, date_from, date_to)

    assigned_fw_ids = set(
        FrameworkAssignment.objects.filter(
            class_group=class_group, framework__is_active=True
        ).values_list("framework_id", flat=True)
    )
    comparable_subject_ids = set(
        AssessmentArea.objects.filter(framework_id__in=assigned_fw_ids)
        .values_list("subject_id", flat=True)
        .distinct()
    )
    selected_subject = request.GET.get("subject")
    if selected_subject:
        try:
            selected_subject_id = int(selected_subject)
        except ValueError:
            selected_subject_id = None
        else:
            if selected_subject_id in comparable_subject_ids:
                comparable_subject_ids = {selected_subject_id}

    comparable_classes = ClassGroup.objects.none()
    if comparable_subject_ids:
        comparable_classes = (
            ClassGroup.objects.filter(
                framework_assignments__framework__is_active=True,
                framework_assignments__framework__areas__subject_id__in=comparable_subject_ids,
            )
            .exclude(pk=class_group.pk)
            .distinct()
            .order_by("year_group", "name")
        )
    comparable_class_ids = list(comparable_classes.values_list("pk", flat=True))

    # View toggle
    view_mode = request.GET.get("view", "both")  # "chart", "table", "both"

    # Comparison mode — load a second class or a second period
    compare = request.GET.get("compare")  # term PK to compare against
    compare_class = request.GET.get("compare_class")
    compare_data = None
    compare_label = ""
    compare_mode = ""
    compare_note = ""
    compare_cohort_label = ""
    current_cohort_label = ""
    compare_origin_summary = ""
    if compare_class:
        try:
            cmp_class = ClassGroup.objects.get(
                pk=int(compare_class), pk__in=comparable_class_ids
            )
            compare_data = _cp_build_data(request, cmp_class, date_from, date_to)
            compare_label = cmp_class.name
            compare_mode = "class"
            compare_cohort_label = (
                f"{len(compare_data['students'])} students"
                + (
                    f" · {cmp_class.academic_year.name}"
                    if cmp_class.academic_year_id
                    else ""
                )
            )
            current_cohort_label = f"{len(data['students'])} students"
        except (ClassGroup.DoesNotExist, ValueError):
            pass
    elif compare:
        try:
            from students.models import ClassMembership, Student as StudentModel

            cmp_term = Term.objects.select_related("academic_year").get(pk=int(compare))
            # Hold THIS class's current roster constant — show their marks in
            # the compared term (they may have been in other classes then).
            roster_ids = [s.pk for s in data["students"]]
            compare_data = _cp_build_data(
                request,
                class_group,
                cmp_term.start_date,
                cmp_term.end_date,
                students_override=StudentModel.objects.filter(pk__in=roster_ids),
            )
            marked_ids = set(
                AssessmentRecord.objects.filter(
                    student_id__in=roster_ids,
                    assessed_date__gte=cmp_term.start_date,
                    assessed_date__lte=cmp_term.end_date,
                ).values_list("student_id", flat=True)
            )
            prior_class_by_student = {}
            if cmp_term.academic_year_id:
                for m in (
                    ClassMembership.objects.filter(
                        student_id__in=roster_ids,
                        class_group__academic_year_id=cmp_term.academic_year_id,
                    )
                    .select_related("class_group")
                    .order_by("pk")
                ):
                    prior_class_by_student.setdefault(
                        m.student_id, m.class_group.name
                    )

            from collections import Counter

            for ad in compare_data["area_data"]:
                for row in ad["student_rows"]:
                    sid = row["student"].pk
                    row["has_marks"] = sid in marked_ids
                    row["prior_class"] = prior_class_by_student.get(sid) or ""

            origin_counts = Counter(
                (prior_class_by_student.get(sid) or "Unknown") for sid in roster_ids
            )
            compare_origin_summary = ", ".join(
                f"{name} ({n})" for name, n in origin_counts.most_common()
            )
            no_mark_count = sum(1 for sid in roster_ids if sid not in marked_ids)

            compare_label = f"Same students · {cmp_term}"
            compare_mode = "term"
            compare_note = (
                f"Same {len(roster_ids)} students as {class_group.name} now — "
                f"their marks during {cmp_term}"
                + (
                    f" ({cmp_term.academic_year.name})"
                    if cmp_term.academic_year_id
                    else ""
                )
                + ". Prior class shown where known."
                + (
                    f" {no_mark_count} with no marks in that term (greyed out)."
                    if no_mark_count
                    else ""
                )
            )
            compare_cohort_label = (
                f"{len(roster_ids)} students"
                + (f" · from: {compare_origin_summary}" if compare_origin_summary else "")
            )
            current_cohort_label = (
                f"{len(data['students'])} students"
                + (
                    f" · {class_group.academic_year.name}"
                    if class_group.academic_year_id
                    else ""
                )
            )
        except (Term.DoesNotExist, ValueError):
            pass

    chart_ctx = _cp_chart_context(request, class_group, data)

    context = {
        "class_group": class_group,
        "view_mode": view_mode,
        "period_label": period_label,
        "date_from": request.GET.get("date_from", ""),
        "date_to": request.GET.get("date_to", ""),
        "academic_years": AcademicYear.objects.all(),
        "terms": Term.objects.select_related("academic_year").all(),
        "selected_academic_year": request.GET.get("academic_year", ""),
        "selected_term": request.GET.get("term", ""),
        "compare": compare,
        "compare_class": compare_class,
        "compare_data": compare_data,
        "compare_label": compare_label,
        "compare_mode": compare_mode,
        "compare_note": compare_note,
        "compare_cohort_label": compare_cohort_label,
        "current_cohort_label": current_cohort_label,
        "compare_origin_summary": compare_origin_summary,
        "comparable_classes": comparable_classes,
        **data,
        **chart_ctx,
    }

    if request.GET.get("partial") == "1" or request.headers.get("HX-Request"):
        return render(request, "students/_progress_charts.html", context)
    return render(request, "assessments/class_progress.html", context)


def _analysis_stuck_statements(
    class_group, students, *, status_codes, subject_id=None, area_id=None
):
    """Statements where at least one student currently sits in ``status_codes``."""
    from django.urls import reverse

    if not students or not status_codes:
        return []

    student_ids = [s.pk for s in students]
    fw_ids = set(
        FrameworkAssignment.objects.filter(
            class_group=class_group, framework__is_active=True
        ).values_list("framework_id", flat=True)
    )
    stmt_qs = AssessmentStatement.objects.filter(
        area__framework_id__in=fw_ids if fw_ids else AssessmentArea.objects.filter(
            framework__is_active=True
        ).values_list("framework_id", flat=True)
    ).select_related("area__subject", "sub_area")
    if subject_id:
        stmt_qs = stmt_qs.filter(area__subject_id=subject_id)
    if area_id:
        stmt_qs = stmt_qs.filter(area_id=area_id)

    statements = list(stmt_qs.order_by("area__subject__name", "area__order", "order"))
    if not statements:
        return []

    stmt_ids = [s.pk for s in statements]
    latest = {}
    for r in (
        AssessmentRecord.objects.filter(
            student_id__in=student_ids, statement_id__in=stmt_ids
        )
        .order_by("-assessed_date", "-id")
        .values("student_id", "statement_id", "status")
    ):
        key = (r["student_id"], r["statement_id"])
        if key not in latest:
            latest[key] = r["status"]

    rows = []
    status_set = set(status_codes)
    for stmt in statements:
        matched = []
        for stu in students:
            if latest.get((stu.pk, stmt.pk)) in status_set:
                matched.append(stu)
        if not matched:
            continue
        rows.append({
            "id": stmt.pk,
            "text": stmt.statement_text,
            "subject": stmt.area.subject.name,
            "subject_id": stmt.area.subject_id,
            "topic": stmt.area.name,
            "area_id": stmt.area_id,
            "area_order": stmt.area.order,
            "level": stmt.sub_area.name if stmt.sub_area else "",
            "stmt_order": stmt.order,
            "count": len(matched),
            "students": [
                {
                    "id": s.pk,
                    "name": s.full_name,
                    "url": reverse("students:progress", args=[s.pk]),
                    "assess_url": reverse(
                        "assessments:assess_student",
                        args=[s.pk, stmt.area.subject_id],
                    ),
                }
                for s in matched
            ],
        })
    rows.sort(
        key=lambda r: (
            r["subject"],
            r["area_order"],
            r["topic"],
            -r["count"],
            r["stmt_order"],
            r["text"],
        )
    )
    return rows


def _group_stuck_statements(rows):
    """Nest stuck rows as subject → topics → statements."""
    from collections import OrderedDict

    subjects = OrderedDict()
    for row in rows:
        subj = subjects.setdefault(row["subject"], OrderedDict())
        topic = subj.setdefault(row["topic"], [])
        topic.append(row)
    grouped = []
    for subj_name, topics_map in subjects.items():
        topics = [
            {
                "name": topic_name,
                "statements": stmts,
                "count": sum(s["count"] for s in stmts),
            }
            for topic_name, stmts in topics_map.items()
        ]
        grouped.append({
            "name": subj_name,
            "topics": topics,
            "count": sum(t["count"] for t in topics),
            "statement_count": sum(len(t["statements"]) for t in topics),
        })
    return grouped


@login_required
def class_analysis(request, class_id):
    """Dedicated class analysis: status drill-down and stuck-statement views."""
    from core.models import AISettings, ClassInsight

    class_group = get_object_or_404(ClassGroup, pk=class_id)
    date_from, date_to, period_label = _cp_date_range(request)
    data = _cp_build_data(request, class_group, date_from, date_to)
    chart_ctx = _cp_chart_context(request, class_group, data)

    mode = request.GET.get("mode", "statements")
    if mode not in {"status", "statements"}:
        mode = "statements"

    status_param = (request.GET.get("status") or "EME").upper()
    allowed = {"NYA", "EME", "DEV", "SEC"}
    status_codes = [s for s in status_param.split(",") if s in allowed] or ["EME"]

    subject_id = None
    raw_subject = request.GET.get("subject", "").strip()
    if raw_subject.isdigit():
        subject_id = int(raw_subject)
    area_id = None
    raw_area = request.GET.get("area", "").strip()
    if raw_area.isdigit():
        area_id = int(raw_area)

    # All subjects for heat chips / client filters; area filter still applies server-side
    stuck_all = _analysis_stuck_statements(
        class_group,
        data["students"],
        status_codes=status_codes,
        subject_id=None,
        area_id=None,
    )
    if area_id:
        stuck = [r for r in stuck_all if r["area_id"] == area_id]
    else:
        stuck = stuck_all
    # Heat chips always reflect all subjects for this status (ignore area narrowing)
    stuck_for_heat = stuck_all

    class_size = len(data["students"])
    for r in stuck:
        r["share_pct"] = (
            int(round(100 * r["count"] / class_size)) if class_size else 0
        )

    stuck_grouped = _group_stuck_statements(stuck)

    # Subject heat chips (always across all subjects for this status)
    from collections import OrderedDict

    heat_map = OrderedDict()
    for r in stuck_for_heat:
        h = heat_map.setdefault(
            r["subject_id"],
            {
                "id": r["subject_id"],
                "name": r["subject"],
                "statement_count": 0,
                "student_ids": set(),
            },
        )
        h["statement_count"] += 1
        h["student_ids"].update(s["id"] for s in r["students"])
    max_heat = max((h["statement_count"] for h in heat_map.values()), default=1)
    subject_heat = []
    for h in sorted(heat_map.values(), key=lambda x: (-x["statement_count"], x["name"])):
        intensity = h["statement_count"] / max_heat
        subject_heat.append({
            "id": h["id"],
            "name": h["name"],
            "statement_count": h["statement_count"],
            "student_count": len(h["student_ids"]),
            # Keep chips readable: floor opacity at ~0.35
            "intensity": round(0.35 + 0.65 * intensity, 2),
        })

    # Chart: same rows, tallest first, short axis labels + full tooltip text
    STATUS_BAR_COLOUR = {
        "NYA": "#6c757d",
        "EME": "#dc3545",
        "DEV": "#fd7e14",
        "SEC": "#198754",
    }
    bar_colour = STATUS_BAR_COLOUR.get(status_codes[0], "#0d6efd")
    chart_rows = sorted(stuck, key=lambda r: (-r["count"], r["subject"], r["text"]))
    initial_subject_name = ""
    if subject_id:
        for h in subject_heat:
            if h["id"] == subject_id:
                initial_subject_name = h["name"]
                break
    stuck_chart_data = {
        "colour": bar_colour,
        "status_label": ", ".join(
            dict(AssessmentRecord.STATUS_CHOICES).get(c, c) for c in status_codes
        ),
        "default_limit": 40,
        "initial_subject": initial_subject_name,
        "items": [
            {
                "id": r["id"],
                "label": (r["text"][:42] + "…") if len(r["text"]) > 42 else r["text"],
                "text": r["text"],
                "count": r["count"],
                "subject": r["subject"],
                "subject_id": r["subject_id"],
                "topic": r["topic"],
                "level": r.get("level") or "",
            }
            for r in chart_rows
        ],
    }

    status_labels = dict(AssessmentRecord.STATUS_CHOICES)
    student_touch = len({s["id"] for row in stuck for s in row["students"]})
    stuck_summary = {
        "status_codes": status_codes,
        "status_label": ", ".join(status_labels.get(c, c) for c in status_codes),
        "statement_count": len(stuck),
        "student_touch_count": student_touch,
        "class_size": class_size,
        "pct_of_class": (
            int(round(100 * student_touch / class_size)) if class_size else 0
        ),
    }

    ai = AISettings.load()
    ai_enabled = ai.enabled and ai.provider != "none"
    insight = (
        ClassInsight.objects.filter(class_group=class_group)
        .order_by("-created_at")
        .first()
        if ai_enabled
        else None
    )

    # Areas for filter picker when a subject is selected
    filter_areas = []
    if subject_id:
        fw_ids = set(
            FrameworkAssignment.objects.filter(
                class_group=class_group, framework__is_active=True
            ).values_list("framework_id", flat=True)
        )
        filter_areas = list(
            AssessmentArea.objects.filter(
                subject_id=subject_id,
                framework_id__in=fw_ids,
            ).order_by("order", "name")
        )

    context = {
        "class_group": class_group,
        "period_label": period_label,
        "date_from": request.GET.get("date_from", ""),
        "date_to": request.GET.get("date_to", ""),
        "academic_years": AcademicYear.objects.all(),
        "terms": Term.objects.select_related("academic_year").all(),
        "selected_academic_year": request.GET.get("academic_year", ""),
        "selected_term": request.GET.get("term", ""),
        "mode": mode,
        "status_codes": status_codes,
        "status_choices": AssessmentRecord.STATUS_CHOICES,
        "stuck_statements": stuck,
        "stuck_grouped": stuck_grouped,
        "stuck_chart_data": stuck_chart_data,
        "stuck_summary": stuck_summary,
        "subject_heat": subject_heat,
        "filter_areas": filter_areas,
        "selected_subject_id": subject_id,
        "selected_area_id": area_id,
        "ai_enabled": ai_enabled,
        "insight": insight,
        **data,
        **chart_ctx,
    }
    return render(request, "assessments/class_analysis.html", context)


@login_required
def class_progress_export_excel(request, class_id):
    """Export class progress as an Excel file."""
    try:
        import openpyxl
        from openpyxl.styles import PatternFill, Font, Alignment
    except ImportError:
        return HttpResponse("openpyxl is not installed.", status=500)

    class_group = get_object_or_404(ClassGroup, pk=class_id)
    date_from, date_to, period_label = _cp_date_range(request)
    data = _cp_build_data(request, class_group, date_from, date_to)

    fills = {
        "SEC": PatternFill(start_color="198754", end_color="198754", fill_type="solid"),
        "DEV": PatternFill(start_color="FD7E14", end_color="FD7E14", fill_type="solid"),
        "EME": PatternFill(start_color="DC3545", end_color="DC3545", fill_type="solid"),
        "NYA": PatternFill(start_color="6C757D", end_color="6C757D", fill_type="solid"),
    }
    white_font = Font(color="FFFFFF", bold=True)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Class Progress"

    # Title rows
    ws.append([f"{class_group.name} — Class Progress"])
    ws.append([f"Period: {period_label}"])
    ws.append([])

    for ad in data["area_data"]:
        ws.append([ad["area"].name, "", "N", "E", "D", "S", "% Secure"])
        ws[ws.max_row][0].font = Font(bold=True, size=12)

        for row in ad["student_rows"]:
            r = [
                row["student"].full_name,
                row["student"].get_pathway_display(),
                row["counts"]["NYA"],
                row["counts"]["EME"],
                row["counts"]["DEV"],
                row["counts"]["SEC"],
                f'{row["pct_secure"]}%',
            ]
            ws.append(r)
            ri = ws.max_row
            status_cols = {"NYA": 3, "EME": 4, "DEV": 5, "SEC": 6}
            for status, col in status_cols.items():
                cell = ws.cell(row=ri, column=col)
                cell.fill = fills[status]
                cell.font = white_font
                cell.alignment = Alignment(horizontal="center")

        ws.append([])

    for col in range(1, 8):
        ws.column_dimensions[openpyxl.utils.get_column_letter(col)].width = 18

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    safe_name = class_group.name.replace(" ", "_")
    response["Content-Disposition"] = f'attachment; filename="class_progress_{safe_name}.xlsx"'
    wb.save(response)
    return response


@login_required
def class_progress_export_pdf(request, class_id):
    """Export class progress as a PDF."""
    import weasyprint
    from django.template.loader import render_to_string

    class_group = get_object_or_404(ClassGroup, pk=class_id)
    date_from, date_to, period_label = _cp_date_range(request)
    data = _cp_build_data(request, class_group, date_from, date_to)

    from core.models import branding_context

    context = {
        "class_group": class_group,
        "area_data": data["area_data"],
        "period_label": period_label,
        "today": timezone.now().date(),
        **branding_context(),
    }
    html_string = render_to_string("pdf/class_progress.html", context)
    pdf = weasyprint.HTML(string=html_string).write_pdf()
    response = HttpResponse(pdf, content_type="application/pdf")
    safe_name = class_group.name.replace(" ", "_")
    response["Content-Disposition"] = f'attachment; filename="class_progress_{safe_name}.pdf"'
    return response


# ── Whole-School Progress ───────────────────────────────────────────


def _school_gap_analysis(latest, students, area_stmt_map, *, stuck_codes=("EME",)):
    """Build drillable gap data + stuck-statement list from a latest-status map.

    ``latest``: {(student_id, statement_id): status_code}
    ``area_stmt_map``: {AssessmentArea: [statement_id, ...]}
    """
    from collections import defaultdict, OrderedDict
    from django.urls import reverse

    empty = {
        "enabled": False,
        "overall": {"NYA": 0, "EME": 0, "DEV": 0, "SEC": 0, "total": 0},
        "drill": {"enabled": False, "statuses": {}},
        "stuck_summary": {
            "status_codes": list(stuck_codes),
            "status_label": "",
            "statement_count": 0,
            "student_touch_count": 0,
            "class_size": len(students),
            "pct_of_class": 0,
        },
        "stuck_grouped": [],
        "stuck_chart_data": {"colour": "#dc3545", "status_label": "", "items": []},
        "subject_heat": [],
    }
    if not latest or not students:
        return empty

    student_by_id = {s.pk: s for s in students}
    stmt_meta = {}
    for area, sids in area_stmt_map.items():
        by_pk = {s.pk: s for s in area.statements.all()}
        for sid in sids:
            stmt = by_pk.get(sid)
            if not stmt:
                continue
            stmt_meta[sid] = {
                "id": sid,
                "text": stmt.statement_text,
                "subject": area.subject.name,
                "subject_id": area.subject_id,
                "topic": area.name,
                "area_id": area.pk,
                "area_order": area.order,
                "level": stmt.sub_area.name if stmt.sub_area_id else "",
                "stmt_order": stmt.order,
            }

    overall = {"NYA": 0, "EME": 0, "DEV": 0, "SEC": 0}
    # status → subject_id → stmt_id → [student_id]
    tree = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for (stu_id, stmt_id), status in latest.items():
        if status not in overall or stmt_id not in stmt_meta:
            continue
        overall[status] += 1
        meta = stmt_meta[stmt_id]
        tree[status][meta["subject_id"]][stmt_id].append(stu_id)
    overall["total"] = sum(overall.values())
    if overall["total"] <= 0:
        return empty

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
            rows.append({
                "id": sid,
                "name": stu.full_name,
                "url": reverse("students:progress", args=[sid]),
                "assess_url": reverse(
                    "assessments:assess_student", args=[sid, subject_id]
                )
                if subject_id
                else "",
            })
        return rows

    drill_statuses = {}
    for code, label, colour in STATUS_DRILL:
        subjects_map = tree.get(code) or {}
        if not subjects_map:
            continue
        groups = []
        for subject_id, stmts_map in subjects_map.items():
            first_meta = stmt_meta[next(iter(stmts_map))]
            statements_out = []
            for stmt_id, stu_ids in stmts_map.items():
                meta = stmt_meta[stmt_id]
                statements_out.append({
                    "id": stmt_id,
                    "text": meta["text"],
                    "count": len(set(stu_ids)),
                    "students": _student_rows(stu_ids, subject_id),
                })
            statements_out.sort(key=lambda s: (-s["count"], s["text"]))
            statements_out = statements_out[:12]
            mark_count = sum(len(v) for v in stmts_map.values())
            groups.append({
                "id": subject_id,
                "name": first_meta["subject"],
                "count": mark_count,
                "statements": statements_out,
            })
        groups.sort(key=lambda g: -g["count"])
        drill_statuses[label] = {
            "code": code,
            "color": colour,
            "groups": groups,
        }

    # Stuck statements for selected codes (default Emerging)
    stuck_set = set(stuck_codes) or {"EME"}
    status_labels = dict(AssessmentRecord.STATUS_CHOICES)
    stuck_rows = []
    heat_map = OrderedDict()
    for (stu_id, stmt_id), status in latest.items():
        if status not in stuck_set or stmt_id not in stmt_meta:
            continue
        # accumulate per statement
        pass

    # Group by statement
    by_stmt = defaultdict(list)
    for (stu_id, stmt_id), status in latest.items():
        if status not in stuck_set or stmt_id not in stmt_meta:
            continue
        by_stmt[stmt_id].append(stu_id)

    for stmt_id, stu_ids in by_stmt.items():
        meta = stmt_meta[stmt_id]
        uniq = list(dict.fromkeys(stu_ids))
        stuck_rows.append({
            **meta,
            "count": len(uniq),
            "share_pct": int(round(100 * len(uniq) / len(students))) if students else 0,
            "students": _student_rows(uniq, meta["subject_id"]),
        })
        h = heat_map.setdefault(
            meta["subject_id"],
            {
                "id": meta["subject_id"],
                "name": meta["subject"],
                "statement_count": 0,
                "student_ids": set(),
            },
        )
        h["statement_count"] += 1
        h["student_ids"].update(uniq)

    stuck_rows.sort(
        key=lambda r: (
            r["subject"],
            r["area_order"],
            r["topic"],
            -r["count"],
            r["stmt_order"],
            r["text"],
        )
    )

    # Group nested subject → topic
    subjects = OrderedDict()
    for row in stuck_rows:
        subj = subjects.setdefault(row["subject"], OrderedDict())
        topic = subj.setdefault(row["topic"], [])
        topic.append(row)
    stuck_grouped = []
    for subj_name, topics_map in subjects.items():
        topics = [
            {
                "name": topic_name,
                "statements": stmts,
                "count": sum(s["count"] for s in stmts),
            }
            for topic_name, stmts in topics_map.items()
        ]
        stuck_grouped.append({
            "name": subj_name,
            "topics": topics,
            "count": sum(t["count"] for t in topics),
            "statement_count": sum(len(t["statements"]) for t in topics),
        })

    max_heat = max((h["statement_count"] for h in heat_map.values()), default=1)
    subject_heat = []
    for h in sorted(heat_map.values(), key=lambda x: (-x["statement_count"], x["name"])):
        intensity = h["statement_count"] / max_heat
        subject_heat.append({
            "id": h["id"],
            "name": h["name"],
            "statement_count": h["statement_count"],
            "student_count": len(h["student_ids"]),
            "intensity": round(0.35 + 0.65 * intensity, 2),
        })

    bar_colour = {
        "NYA": "#6c757d",
        "EME": "#dc3545",
        "DEV": "#fd7e14",
        "SEC": "#198754",
    }.get(list(stuck_set)[0], "#dc3545")
    chart_rows = sorted(stuck_rows, key=lambda r: (-r["count"], r["subject"], r["text"]))
    status_label = ", ".join(status_labels.get(c, c) for c in stuck_codes)
    student_touch = len({s["id"] for row in stuck_rows for s in row["students"]})
    class_size = len(students)

    return {
        "enabled": True,
        "overall": overall,
        "drill": {
            "enabled": True,
            "group_label": "Subject",
            "statuses": drill_statuses,
        },
        "stuck_summary": {
            "status_codes": list(stuck_codes),
            "status_label": status_label,
            "statement_count": len(stuck_rows),
            "student_touch_count": student_touch,
            "class_size": class_size,
            "pct_of_class": (
                int(round(100 * student_touch / class_size)) if class_size else 0
            ),
        },
        "stuck_grouped": stuck_grouped,
        "stuck_chart_data": {
            "colour": bar_colour,
            "status_label": status_label,
            "default_limit": 40,
            "items": [
                {
                    "id": r["id"],
                    "label": (r["text"][:42] + "…") if len(r["text"]) > 42 else r["text"],
                    "text": r["text"],
                    "count": r["count"],
                    "subject": r["subject"],
                    "subject_id": r["subject_id"],
                    "topic": r["topic"],
                    "level": r.get("level") or "",
                }
                for r in chart_rows
            ],
        },
        "subject_heat": subject_heat,
    }


@login_required
@slt_or_subject_lead_required
def school_progress(request):
    """Cross-class progress overview for school leaders.

    Shows per-class summary rows with NEDS counts and progress bars,
    drill-down by subject/area, and all the same filters as class progress.
    """

    date_from, date_to, period_label = _cp_date_range(request)

    # ── Student-level filters ──
    students_qs = Student.objects.filter(is_active=True)
    pathways = request.GET.getlist("pathway")
    if pathways:
        students_qs = students_qs.filter(pathway__in=pathways)
    phases = request.GET.getlist("phase")
    if phases:
        students_qs = students_qs.filter(phase__in=[int(p) for p in phases])
    year_groups_filter = request.GET.getlist("year_group")
    if year_groups_filter:
        students_qs = students_qs.filter(year_group__in=[int(y) for y in year_groups_filter])

    # Which classes to show (scoped to active academic year)
    class_filter = request.GET.getlist("class_group")
    all_classes = year_classes_qs(request)
    if class_filter:
        classes = all_classes.filter(pk__in=[int(c) for c in class_filter])
    else:
        classes = all_classes

    # Subject / area (subject supports multi-select from lead deep-links)
    subject_ids = [s for s in request.GET.getlist("subject") if str(s).strip()]
    all_subjects = Subject.objects.filter(is_active=True).order_by("name")

    # All active areas
    areas = AssessmentArea.objects.filter(
        framework__is_active=True
    ).select_related("subject", "framework").prefetch_related("statements")
    if subject_ids:
        areas = areas.filter(subject_id__in=subject_ids)
    selected_area = request.GET.get("area")
    all_areas_for_picker = list(areas)
    if selected_area:
        areas = areas.filter(pk=selected_area)

    # Collect statement IDs per area
    area_stmt_map = {}
    for area in areas:
        sids = [s.pk for s in area.statements.all()]
        if sids:
            area_stmt_map[area] = sids
    all_stmt_ids = []
    for sids in area_stmt_map.values():
        all_stmt_ids.extend(sids)

    # Build per-class data
    class_data = []
    chart_raw_all = {}  # class_name → {date → [values]}
    school_latest = {}  # (student_id, statement_id) → status
    scoped_students = []
    seen_student_ids = set()

    # Year groups available for filter checkboxes
    year_groups_available = sorted(
        Student.objects.filter(is_active=True, year_group__isnull=False)
        .values_list("year_group", flat=True).distinct()
    )

    for cg in classes:
        students = list(
            students_qs.filter(class_group=cg).order_by("last_name", "first_name")
        )
        if not students:
            continue
        student_ids = [s.pk for s in students]
        for s in students:
            if s.pk not in seen_student_ids:
                seen_student_ids.add(s.pk)
                scoped_students.append(s)

        # Latest-status lookup within date window
        rec_qs = AssessmentRecord.objects.filter(student_id__in=student_ids)
        if date_from:
            rec_qs = rec_qs.filter(assessed_date__gte=date_from)
        if date_to:
            rec_qs = rec_qs.filter(assessed_date__lte=date_to)

        latest_records = (
            rec_qs.values("student_id", "statement_id")
            .annotate(latest_id=models.Max("id"))
        )
        latest_ids = [r["latest_id"] for r in latest_records]
        status_lookup = {}
        if latest_ids:
            for rec in AssessmentRecord.objects.filter(id__in=latest_ids).values(
                "student_id", "statement_id", "status"
            ):
                key = (rec["student_id"], rec["statement_id"])
                # Respect subject/area filter for gap analysis
                if all_stmt_ids and rec["statement_id"] not in all_stmt_ids:
                    continue
                status_lookup[key] = rec["status"]
                school_latest[key] = rec["status"]

        # Class-wide NEDS totals (across all filtered areas)
        class_totals = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0, "total": 0}
        area_rows = []
        for area, stmt_ids in area_stmt_map.items():
            area_totals = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0, "total": 0}
            for student in students:
                for sid in stmt_ids:
                    st = status_lookup.get((student.pk, sid))
                    if st is None:
                        continue
                    area_totals[st] += 1
                    area_totals["total"] += 1

            at = area_totals["total"] or 1
            area_rows.append({
                "area": area,
                "totals": dict(area_totals),
                "pcts": {
                    k: round(v / at * 100)
                    for k, v in area_totals.items() if k != "total"
                },
            })
            for k in ("SEC", "DEV", "EME", "NYA"):
                class_totals[k] += area_totals[k]
            class_totals["total"] += area_totals["total"]

        ct = class_totals["total"] or 1
        class_data.append({
            "class_group": cg,
            "student_count": len(students),
            "totals": class_totals,
            "pcts": {
                k: round(v / ct * 100)
                for k, v in class_totals.items() if k != "total"
            },
            "area_rows": area_rows,
        })

        # Chart data: average status per class per date
        chart_qs = rec_qs
        if subject_ids:
            chart_qs = chart_qs.filter(statement__area__subject_id__in=subject_ids)
        if selected_area:
            chart_qs = chart_qs.filter(statement__area_id=selected_area)

        date_vals = {}
        for rec in chart_qs.values("assessed_date", "status"):
            d = rec["assessed_date"].isoformat()
            date_vals.setdefault(d, []).append(
                STATUS_VALUE.get(rec["status"], 0)
            )
        if date_vals:
            sorted_dates = sorted(date_vals.keys())
            cum_total = 0
            cum_count = 0
            cum_counts = {"sec": 0, "dev": 0, "eme": 0, "nya": 0}
            val_to_key = {3: "sec", 2: "dev", 1: "eme", 0: "nya"}
            points = []
            for d in sorted_dates:
                day_count = len(date_vals[d])
                for v in date_vals[d]:
                    cum_total += v
                    cum_count += 1
                    cum_counts[val_to_key[v]] += 1
                points.append({
                    "date": d,
                    "avg": round(cum_total / cum_count, 2) if cum_count else 0,
                    "count": cum_count,
                    "day": day_count,
                    "sec": cum_counts["sec"],
                    "dev": cum_counts["dev"],
                    "eme": cum_counts["eme"],
                    "nya": cum_counts["nya"],
                })
            chart_raw_all[cg.name] = points

    # Grand totals across all classes
    grand = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0, "total": 0}
    for cd in class_data:
        for k in ("SEC", "DEV", "EME", "NYA"):
            grand[k] += cd["totals"][k]
        grand["total"] += cd["totals"]["total"]
    gt = grand["total"] or 1
    grand_pcts = {k: round(v / gt * 100) for k, v in grand.items() if k != "total"}

    # Comparison
    compare = request.GET.get("compare")
    compare_data = None
    compare_label = ""
    if compare:
        try:
            cmp_term = Term.objects.select_related("academic_year").get(pk=int(compare))
            # Quick rebuild with comparison dates — only need class totals
            cmp_class_data = []
            for cg in classes:
                cmp_students = list(
                    students_qs.filter(class_group=cg).order_by("last_name")
                )
                if not cmp_students:
                    continue
                cmp_sids = [s.pk for s in cmp_students]
                cmp_qs = AssessmentRecord.objects.filter(
                    student_id__in=cmp_sids,
                    assessed_date__gte=cmp_term.start_date,
                    assessed_date__lte=cmp_term.end_date,
                )
                cmp_latest = (
                    cmp_qs.values("student_id", "statement_id")
                    .annotate(latest_id=models.Max("id"))
                )
                cmp_lids = [r["latest_id"] for r in cmp_latest]
                cmp_lookup = {}
                if cmp_lids:
                    for rec in AssessmentRecord.objects.filter(id__in=cmp_lids).values(
                        "student_id", "statement_id", "status"
                    ):
                        cmp_lookup[(rec["student_id"], rec["statement_id"])] = rec["status"]

                ct2 = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0, "total": 0}
                for area, stmt_ids in area_stmt_map.items():
                    for student in cmp_students:
                        for sid in stmt_ids:
                            st = cmp_lookup.get((student.pk, sid))
                            if st is None:
                                continue
                            ct2[st] += 1
                            ct2["total"] += 1
                ctt = ct2["total"] or 1
                cmp_class_data.append({
                    "class_group": cg,
                    "student_count": len(cmp_students),
                    "totals": ct2,
                    "pcts": {k: round(v / ctt * 100) for k, v in ct2.items() if k != "total"},
                })
            compare_data = cmp_class_data
            compare_label = str(cmp_term)
        except (Term.DoesNotExist, ValueError):
            pass

    view_mode = request.GET.get("view", "both")

    gap_mode = request.GET.get("gap_mode", "statements")
    if gap_mode not in {"statements", "status"}:
        gap_mode = "statements"
    gap_status = (request.GET.get("gap_status") or "EME").upper()
    if gap_status not in {"NYA", "EME", "DEV", "SEC"}:
        gap_status = "EME"
    school_gap = _school_gap_analysis(
        school_latest,
        scoped_students,
        area_stmt_map,
        stuck_codes=(gap_status,),
    )

    context = {
        "class_data": class_data,
        "grand_totals": grand,
        "grand_pcts": grand_pcts,
        "view_mode": view_mode,
        "period_label": period_label,
        "date_from": request.GET.get("date_from", ""),
        "date_to": request.GET.get("date_to", ""),
        "academic_years": AcademicYear.objects.all(),
        "terms": Term.objects.select_related("academic_year").all(),
        "selected_academic_year": request.GET.get("academic_year", ""),
        "selected_term": request.GET.get("term", ""),
        "subjects": all_subjects,
        "selected_subject": subject_ids[0] if len(subject_ids) == 1 else "",
        "selected_subjects": subject_ids,
        "all_areas": all_areas_for_picker,
        "selected_area": selected_area,
        "all_classes": all_classes,
        "selected_classes": class_filter,
        "pathway_choices": Student.PATHWAY_CHOICES,
        "phase_choices": Student.PHASE_CHOICES,
        "selected_pathways": pathways,
        "selected_phases": phases,
        "year_groups_available": year_groups_available,
        "selected_year_groups": year_groups_filter,
        "chart_data_json": json.dumps(chart_raw_all),
        "compare": compare,
        "compare_data": compare_data,
        "compare_label": compare_label,
        "school_gap": school_gap,
        "gap_mode": gap_mode,
        "gap_status": gap_status,
        "status_choices": AssessmentRecord.STATUS_CHOICES,
    }
    return render(request, "assessments/school_progress.html", context)


@login_required
@slt_or_subject_lead_required
def school_progress_export_excel(request):
    """Export whole-school progress as an Excel file."""
    try:
        import openpyxl
        from openpyxl.styles import PatternFill, Font, Alignment
    except ImportError:
        return HttpResponse("openpyxl is not installed.", status=500)

    date_from, date_to, period_label = _cp_date_range(request)

    students_qs = Student.objects.filter(is_active=True)
    pathways = request.GET.getlist("pathway")
    if pathways:
        students_qs = students_qs.filter(pathway__in=pathways)
    phases_f = request.GET.getlist("phase")
    if phases_f:
        students_qs = students_qs.filter(phase__in=[int(p) for p in phases_f])
    yg_f = request.GET.getlist("year_group")
    if yg_f:
        students_qs = students_qs.filter(year_group__in=[int(y) for y in yg_f])

    class_filter = request.GET.getlist("class_group")
    classes = year_classes_qs(request)
    if class_filter:
        classes = classes.filter(pk__in=[int(c) for c in class_filter])

    subject_ids = [s for s in request.GET.getlist("subject") if str(s).strip()]
    areas = AssessmentArea.objects.filter(
        framework__is_active=True
    ).select_related("subject").prefetch_related("statements")
    if subject_ids:
        areas = areas.filter(subject_id__in=subject_ids)
    selected_area = request.GET.get("area")
    if selected_area:
        areas = areas.filter(pk=selected_area)

    area_stmt_map = {}
    for area in areas:
        sids = [s.pk for s in area.statements.all()]
        if sids:
            area_stmt_map[area] = sids

    fills = {
        "SEC": PatternFill(start_color="198754", end_color="198754", fill_type="solid"),
        "DEV": PatternFill(start_color="FD7E14", end_color="FD7E14", fill_type="solid"),
        "EME": PatternFill(start_color="DC3545", end_color="DC3545", fill_type="solid"),
        "NYA": PatternFill(start_color="6C757D", end_color="6C757D", fill_type="solid"),
    }
    white_font = Font(color="FFFFFF", bold=True)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "School Progress"
    ws.append(["Whole School Progress"])
    ws.append([f"Period: {period_label}"])
    ws.append([])
    ws.append(["Class", "Students", "NYA", "Emerging", "Developing", "Secure", "% Secure"])
    ws[ws.max_row][0].font = Font(bold=True)

    for cg in classes:
        students = list(students_qs.filter(class_group=cg))
        if not students:
            continue
        student_ids = [s.pk for s in students]

        rec_qs = AssessmentRecord.objects.filter(student_id__in=student_ids)
        if date_from:
            rec_qs = rec_qs.filter(assessed_date__gte=date_from)
        if date_to:
            rec_qs = rec_qs.filter(assessed_date__lte=date_to)

        latest_records = rec_qs.values("student_id", "statement_id").annotate(
            latest_id=models.Max("id")
        )
        latest_ids = [r["latest_id"] for r in latest_records]
        status_lookup = {}
        if latest_ids:
            for rec in AssessmentRecord.objects.filter(id__in=latest_ids).values(
                "student_id", "statement_id", "status"
            ):
                status_lookup[(rec["student_id"], rec["statement_id"])] = rec["status"]

        totals = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0, "total": 0}
        for area, stmt_ids in area_stmt_map.items():
            for student in students:
                for sid in stmt_ids:
                    st = status_lookup.get((student.pk, sid))
                    if st is None:
                        continue
                    totals[st] += 1
                    totals["total"] += 1

        tt = totals["total"] or 1
        ws.append([
            cg.name,
            len(students),
            totals["NYA"],
            totals["EME"],
            totals["DEV"],
            totals["SEC"],
            f'{round(totals["SEC"] / tt * 100)}%',
        ])
        ri = ws.max_row
        for col, status in [(3, "NYA"), (4, "EME"), (5, "DEV"), (6, "SEC")]:
            cell = ws.cell(row=ri, column=col)
            cell.fill = fills[status]
            cell.font = white_font
            cell.alignment = Alignment(horizontal="center")

    for col in range(1, 8):
        ws.column_dimensions[openpyxl.utils.get_column_letter(col)].width = 18

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = 'attachment; filename="school_progress.xlsx"'
    wb.save(response)
    return response


@login_required
@slt_or_subject_lead_required
def school_progress_export_pdf(request):
    """Export whole-school progress as a PDF."""
    import weasyprint, json as _json
    from django.template.loader import render_to_string

    date_from, date_to, period_label = _cp_date_range(request)

    students_qs = Student.objects.filter(is_active=True)
    pathways = request.GET.getlist("pathway")
    if pathways:
        students_qs = students_qs.filter(pathway__in=pathways)
    phases_f = request.GET.getlist("phase")
    if phases_f:
        students_qs = students_qs.filter(phase__in=[int(p) for p in phases_f])

    class_filter = request.GET.getlist("class_group")
    classes = year_classes_qs(request)
    if class_filter:
        classes = classes.filter(pk__in=[int(c) for c in class_filter])

    subject_ids = [s for s in request.GET.getlist("subject") if str(s).strip()]
    areas = AssessmentArea.objects.filter(
        framework__is_active=True
    ).select_related("subject").prefetch_related("statements")
    if subject_ids:
        areas = areas.filter(subject_id__in=subject_ids)
    selected_area = request.GET.get("area")
    if selected_area:
        areas = areas.filter(pk=selected_area)

    area_stmt_map = {}
    for area in areas:
        sids = [s.pk for s in area.statements.all()]
        if sids:
            area_stmt_map[area] = sids

    rows = []
    for cg in classes:
        students = list(students_qs.filter(class_group=cg))
        if not students:
            continue
        student_ids = [s.pk for s in students]

        rec_qs = AssessmentRecord.objects.filter(student_id__in=student_ids)
        if date_from:
            rec_qs = rec_qs.filter(assessed_date__gte=date_from)
        if date_to:
            rec_qs = rec_qs.filter(assessed_date__lte=date_to)

        latest = rec_qs.values("student_id", "statement_id").annotate(
            latest_id=models.Max("id")
        )
        lids = [r["latest_id"] for r in latest]
        lookup = {}
        if lids:
            for rec in AssessmentRecord.objects.filter(id__in=lids).values(
                "student_id", "statement_id", "status"
            ):
                lookup[(rec["student_id"], rec["statement_id"])] = rec["status"]

        totals = {"SEC": 0, "DEV": 0, "EME": 0, "NYA": 0, "total": 0}
        for area, stmt_ids in area_stmt_map.items():
            for student in students:
                for sid in stmt_ids:
                    totals[lookup.get((student.pk, sid), "NYA")] += 1
                totals["total"] += len(stmt_ids)
        tt = totals["total"] or 1
        rows.append({
            "name": cg.name,
            "students": len(students),
            "sec": totals["SEC"],
            "dev": totals["DEV"],
            "eme": totals["EME"],
            "nya": totals["NYA"],
            "pct_sec": round(totals["SEC"] / tt * 100),
        })

    from core.models import branding_context

    context = {
        "rows": rows,
        "period_label": period_label,
        "today": timezone.now().date(),
        **branding_context(),
    }
    html_string = render_to_string("pdf/school_progress.html", context)
    pdf = weasyprint.HTML(string=html_string).write_pdf()
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="school_progress.pdf"'
    return response
