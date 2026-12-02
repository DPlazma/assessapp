"""EOY report writer views."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST

from core.year_utils import get_active_year
from evidence.models import Evidence
from students.models import get_pathway_choices, Student
from writer.access import (
    author_candidates,
    can_approve_report,
    can_edit_report,
    can_manage_templates,
    can_use_writer,
    visible_reports_qs,
)
from writer.html_utils import content_to_html
from writer.models import (
    SECTION_TYPES,
    ReportTemplate,
    StudentReport,
    normalize_body_block,
)


def _author_nav(active):
    return {"writer_nav": active}


def _parse_body_blocks(raw):
    try:
        data = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return None, "Body blocks data was invalid."
    if not isinstance(data, list):
        return None, "Body blocks data was invalid."
    cleaned = []
    seen = set()
    for index, item in enumerate(data, start=1):
        block = normalize_body_block(item)
        if not block:
            return None, f"Body block {index} needs a heading."
        if block["id"] in seen:
            block["id"] = uuid.uuid4().hex[:12]
        seen.add(block["id"])
        cleaned.append(block)
    return cleaned, None


def _save_block_images(request, blocks, report_id):
    """Attach uploaded files named block_image_<blockId>_<itemId> onto gallery items."""
    for block in blocks:
        if block.get("type") != "image":
            continue
        items = block.get("images") or []
        for item in items:
            item_id = item.get("id") or ""
            if not item_id:
                continue
            key = f"block_image_{block['id']}_{item_id}"
            uploaded = request.FILES.get(key)
            if not uploaded:
                continue
            ext = Path(uploaded.name).suffix.lower() or ".png"
            if ext not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
                ext = ".png"
            path = f"writer/body/{report_id}/{block['id']}_{item_id}{ext}"
            if default_storage.exists(path):
                default_storage.delete(path)
            saved = default_storage.save(path, uploaded)
            item["image"] = saved
    return blocks


def _normalize_blocks(raw_blocks):
    blocks = []
    for item in raw_blocks or []:
        block = normalize_body_block(item)
        if block:
            blocks.append(block)
    return blocks


def _blocks_for_display(blocks):
    """Attach rendered HTML + evidence objects for PDF/preview."""
    display = []
    all_ids = []
    for block in blocks:
        if block.get("type") == "evidence":
            all_ids.extend(block.get("evidence_ids") or [])
    evidence_map = {}
    if all_ids:
        evidence_map = {
            e.pk: e
            for e in Evidence.objects.filter(pk__in=all_ids).prefetch_related("students")
        }
    for block in blocks:
        row = dict(block)
        if block.get("type") in {"heading_text", "subheading_text"}:
            row["content_html"] = content_to_html(block.get("content") or "")
        elif block.get("type") == "evidence":
            row["evidence_items"] = [
                evidence_map[eid]
                for eid in (block.get("evidence_ids") or [])
                if eid in evidence_map
            ]
        display.append(row)
    return display


# ── Templates ────────────────────────────────────────────────────────


@login_required
def template_list(request):
    if not can_manage_templates(request.user):
        return HttpResponseForbidden("Not authorised to manage report templates.")
    templates = ReportTemplate.objects.all()
    return render(
        request,
        "writer/template_list.html",
        {"templates": templates, **_author_nav("templates")},
    )


@login_required
def template_edit(request, pk=None):
    if not can_manage_templates(request.user):
        return HttpResponseForbidden("Not authorised to manage report templates.")

    template = None
    if pk:
        template = get_object_or_404(ReportTemplate, pk=pk)

    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()
        if not name:
            messages.error(request, "Enter a template name.")
            if pk:
                return redirect("writer:template_edit", pk=pk)
            return redirect("writer:template_new")

        blocks, err = _parse_body_blocks(request.POST.get("body_json", "[]"))
        if err:
            messages.error(request, err)
            if pk:
                return redirect("writer:template_edit", pk=pk)
            return redirect("writer:template_new")

        if template is None:
            template = ReportTemplate(created_by=request.user)

        template.name = name
        template.description = (request.POST.get("description") or "").strip()
        from core.models import SchoolSettings

        template.organisation_name = (
            request.POST.get("organisation_name")
            or SchoolSettings.load().organisation_name
            or "Your School"
        ).strip()
        template.header_text = (request.POST.get("header_text") or "").strip()
        template.footer_text = (request.POST.get("footer_text") or "").strip()
        pathway = (request.POST.get("pathway") or "").strip()
        template.pathway = pathway if pathway in dict(get_pathway_choices(enabled_only=False)) else ""
        template.is_active = request.POST.get("is_active") == "1"
        template.default_blocks = blocks or []

        logo = request.FILES.get("logo")
        if logo:
            template.logo = logo
        if request.POST.get("clear_logo") == "1":
            template.logo = None

        template.save()
        messages.success(request, f"Saved template “{template.name}”.")
        return redirect("writer:template_edit", pk=template.pk)

    initial_blocks = _normalize_blocks(
        template.default_blocks if template else None
    )
    if not initial_blocks and template is None:
        from writer.models import default_eoy_blocks

        initial_blocks = _normalize_blocks(default_eoy_blocks())

    return render(
        request,
        "writer/template_edit.html",
        {
            "template_obj": template,
            "initial_blocks": initial_blocks,
            "section_types": SECTION_TYPES,
            "pathway_choices": get_pathway_choices(enabled_only=False),
            **_author_nav("templates"),
        },
    )


@login_required
@require_POST
def template_duplicate(request, pk):
    if not can_manage_templates(request.user):
        return HttpResponseForbidden("Not authorised.")
    template = get_object_or_404(ReportTemplate, pk=pk)
    clone = template.clone(created_by=request.user)
    messages.success(request, f"Duplicated as “{clone.name}”.")
    return redirect("writer:template_edit", pk=clone.pk)


# ── Drafts ───────────────────────────────────────────────────────────


@login_required
def draft_list(request):
    if not can_use_writer(request.user):
        return HttpResponseForbidden("Not authorised.")
    year = get_active_year(request)
    reports = visible_reports_qs(request.user, year=year)
    return render(
        request,
        "writer/draft_list.html",
        {
            "reports": reports,
            "year": year,
            "can_manage_templates": can_manage_templates(request.user),
            **_author_nav("drafts"),
        },
    )


@login_required
def draft_new(request):
    if not can_use_writer(request.user):
        return HttpResponseForbidden("Not authorised.")
    year = get_active_year(request)
    if not year:
        messages.error(request, "Set an academic year before creating reports.")
        return redirect("writer:draft_list")

    templates = ReportTemplate.objects.filter(is_active=True)
    students = (
        Student.objects.filter(is_active=True)
        .select_related("class_group")
        .order_by("last_name", "first_name")
    )
    # Prefer year-scoped class memberships when present
    if year:
        from students.models import ClassMembership

        member_ids = ClassMembership.objects.filter(
            class_group__academic_year=year
        ).values_list("student_id", flat=True)
        if member_ids:
            students = students.filter(pk__in=member_ids)

    if request.method == "POST":
        student_id = request.POST.get("student_id")
        template_id = request.POST.get("template_id")
        student = get_object_or_404(Student, pk=student_id, is_active=True)
        template = get_object_or_404(ReportTemplate, pk=template_id, is_active=True)

        existing = StudentReport.objects.filter(
            student=student, academic_year=year
        ).first()
        if existing:
            messages.info(
                request,
                f"A report for {student.full_name} already exists this year.",
            )
            return redirect("writer:draft_edit", pk=existing.pk)

        title = (
            request.POST.get("title") or ""
        ).strip() or f"EOY Report — {student.full_name} — {year.name}"

        report = StudentReport.objects.create(
            student=student,
            academic_year=year,
            template=template,
            title=title,
            body_blocks=_normalize_blocks(template.default_blocks),
            created_by=request.user,
            updated_by=request.user,
        )
        report.authors.add(request.user)
        messages.success(request, f"Created draft for {student.full_name}.")
        return redirect("writer:draft_edit", pk=report.pk)

    return render(
        request,
        "writer/draft_new.html",
        {
            "students": students,
            "templates": templates,
            "year": year,
            **_author_nav("drafts"),
        },
    )


@login_required
def draft_edit(request, pk):
    report = get_object_or_404(
        StudentReport.objects.select_related(
            "student", "template", "academic_year", "created_by"
        ),
        pk=pk,
    )
    if not can_edit_report(request.user, report) and not can_approve_report(
        request.user, report
    ):
        return HttpResponseForbidden("Not authorised to view this report.")

    editable = can_edit_report(request.user, report) and report.status not in {
        StudentReport.STATUS_APPROVED,
        StudentReport.STATUS_SUBMITTED,
    }
    # Pathway leads / SLT unlock via return, not direct edit while approved
    if report.status == StudentReport.STATUS_SUBMITTED and can_approve_report(
        request.user, report
    ):
        editable = False

    if request.method == "POST":
        if not can_edit_report(request.user, report):
            return HttpResponseForbidden("Not authorised to edit this report.")
        if report.status == StudentReport.STATUS_APPROVED:
            messages.error(request, "Approved reports are locked. Return it first.")
            return redirect("writer:draft_edit", pk=report.pk)
        if report.status == StudentReport.STATUS_SUBMITTED and not can_approve_report(
            request.user, report
        ):
            messages.error(request, "Submitted reports are locked pending approval.")
            return redirect("writer:draft_edit", pk=report.pk)

        title = (request.POST.get("title") or "").strip()
        if not title:
            messages.error(request, "Enter a report title.")
            return redirect("writer:draft_edit", pk=report.pk)

        blocks, err = _parse_body_blocks(request.POST.get("body_json", "[]"))
        if err:
            messages.error(request, err)
            return redirect("writer:draft_edit", pk=report.pk)

        blocks = _save_block_images(request, blocks, report.pk)
        report.title = title
        report.body_blocks = blocks
        report.updated_by = request.user
        if report.status == StudentReport.STATUS_RETURNED:
            report.status = StudentReport.STATUS_DRAFT
        report.save()

        candidate_ids = {u.pk for u in author_candidates()}
        selected_ids = {
            int(uid)
            for uid in request.POST.getlist("author_ids")
            if str(uid).isdigit() and int(uid) in candidate_ids
        }
        if not selected_ids:
            selected_ids = {request.user.pk}
        report.authors.set(selected_ids)

        action = request.POST.get("action") or "save"
        if action == "submit":
            report.mark_submitted(request.user)
            report.save(update_fields=[
                "status", "submitted_at", "submitted_by", "approver_notes"
            ])
            messages.success(request, "Saved and submitted for approval.")
        else:
            messages.success(request, f"Saved “{report.title}”.")
        return redirect("writer:draft_edit", pk=report.pk)

    blocks = _normalize_blocks(report.body_blocks)
    owner_ids = set(report.authors.values_list("id", flat=True))
    author_rows = [
        {
            "user": u,
            "name": u.get_full_name() or u.username,
            "selected": u.pk in owner_ids,
        }
        for u in author_candidates()
    ]

    student_evidence = (
        Evidence.objects.filter(students=report.student)
        .order_by("-created_at")[:40]
    )

    return render(
        request,
        "writer/draft_edit.html",
        {
            "report": report,
            "template_obj": report.template,
            "initial_blocks": blocks,
            "section_types": SECTION_TYPES,
            "author_rows": author_rows,
            "editable": editable,
            "can_approve": can_approve_report(request.user, report),
            "student_evidence": student_evidence,
            **_author_nav("drafts"),
        },
    )


@login_required
@require_POST
def draft_submit(request, pk):
    report = get_object_or_404(StudentReport, pk=pk)
    if not can_edit_report(request.user, report):
        return HttpResponseForbidden("Not authorised.")
    if report.status == StudentReport.STATUS_APPROVED:
        messages.error(request, "Already approved.")
        return redirect("writer:draft_edit", pk=pk)
    report.mark_submitted(request.user)
    report.updated_by = request.user
    report.save()
    messages.success(request, "Submitted for pathway-lead approval.")
    return redirect("writer:draft_edit", pk=pk)


@login_required
@require_POST
def draft_approve(request, pk):
    report = get_object_or_404(StudentReport, pk=pk)
    if not can_approve_report(request.user, report):
        return HttpResponseForbidden("Not authorised to approve.")
    report.mark_approved(request.user)
    report.updated_by = request.user
    report.save()
    messages.success(request, "Report approved.")
    return redirect("writer:draft_edit", pk=pk)


@login_required
@require_POST
def draft_return(request, pk):
    report = get_object_or_404(StudentReport, pk=pk)
    if not can_approve_report(request.user, report):
        return HttpResponseForbidden("Not authorised.")
    notes = (request.POST.get("approver_notes") or "").strip()
    report.mark_returned(request.user, notes=notes)
    report.updated_by = request.user
    report.save()
    messages.info(request, "Report returned to authors.")
    return redirect("writer:draft_edit", pk=pk)


@login_required
def draft_pdf(request, pk):
    report = get_object_or_404(
        StudentReport.objects.select_related(
            "student", "student__class_group", "template", "academic_year"
        ),
        pk=pk,
    )
    if not can_edit_report(request.user, report) and not can_approve_report(
        request.user, report
    ):
        # Also allow any authenticated staff who can see it in the list
        if not visible_reports_qs(request.user).filter(pk=pk).exists():
            return HttpResponseForbidden("Not authorised.")

    import weasyprint
    from django.conf import settings

    from core.models import branding_context

    blocks = _blocks_for_display(_normalize_blocks(report.body_blocks))
    context = {
        "report": report,
        "student": report.student,
        "template_obj": report.template,
        "blocks": blocks,
        "year": report.academic_year,
        "MEDIA_URL": settings.MEDIA_URL,
        **branding_context(),
    }
    html_string = render_to_string("pdf/eoy_report.html", context)
    base_url = request.build_absolute_uri("/")
    pdf = weasyprint.HTML(string=html_string, base_url=base_url).write_pdf()

    filename = f"eoy_{report.student.last_name}_{report.academic_year.name}.pdf"
    filename = "".join(c if c.isalnum() or c in "-_." else "_" for c in filename)
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
