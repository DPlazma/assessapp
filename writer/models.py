import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from students.models import PATHWAY_CHOICES
from writer.html_utils import sanitize_report_html


def _new_block_id():
    return uuid.uuid4().hex[:12]


SECTION_TYPES = {
    "heading_text": {
        "label": "Section",
        "description": "Main heading plus rich text.",
    },
    "subheading_text": {
        "label": "Sub-heading",
        "description": "Sub-heading under a section, plus rich text.",
    },
    "table": {
        "label": "Table",
        "description": "A table with rows and columns.",
    },
    "image": {
        "label": "Image gallery",
        "description": "One or more images, each with optional caption.",
    },
    "evidence": {
        "label": "Evidence picker",
        "description": "Link evidence items already uploaded for this student.",
    },
}


def empty_body_blocks():
    return []


def default_eoy_blocks():
    """Starter outline for a new pathway template."""
    return [
        {
            "id": _new_block_id(),
            "type": "heading_text",
            "title": "About the learner",
            "content": "",
        },
        {
            "id": _new_block_id(),
            "type": "heading_text",
            "title": "Attendance & engagement",
            "content": "",
        },
        {
            "id": _new_block_id(),
            "type": "heading_text",
            "title": "Progress across the curriculum",
            "content": "",
        },
        {
            "id": _new_block_id(),
            "type": "table",
            "title": "Subject summary",
            "headers": ["Subject", "Strengths", "Next steps"],
            "rows": [["", "", ""]],
        },
        {
            "id": _new_block_id(),
            "type": "heading_text",
            "title": "Personal development & EHCP",
            "content": "",
        },
        {
            "id": _new_block_id(),
            "type": "heading_text",
            "title": "Looking ahead",
            "content": "",
        },
        {
            "id": _new_block_id(),
            "type": "evidence",
            "title": "Evidence",
            "evidence_ids": [],
        },
    ]


def normalize_body_block(item):
    """Clean a report body block. Returns None if invalid."""
    if not isinstance(item, dict):
        return None
    stype = (item.get("type") or "heading_text").strip()
    if stype not in SECTION_TYPES:
        stype = "heading_text"
    title = (item.get("title") or "").strip()
    if stype in {"heading_text", "subheading_text"} and not title:
        return None
    if stype == "table" and not title:
        title = "Table"
    if stype == "image" and not title:
        title = "Image"
    if stype == "evidence" and not title:
        title = "Evidence"
    sid = (item.get("id") or "").strip() or _new_block_id()

    block = {
        "id": sid,
        "type": stype,
        "title": title,
    }
    if stype in {"heading_text", "subheading_text"}:
        block["content"] = sanitize_report_html(item.get("content") or "")
    elif stype == "table":
        headers = item.get("headers")
        if not isinstance(headers, list) or not headers:
            headers = ["Column A", "Column B"]
        rows = item.get("rows")
        if not isinstance(rows, list):
            rows = [["", ""]]
        block["headers"] = [str(h) for h in headers]
        block["rows"] = [
            [str(c) for c in (row if isinstance(row, list) else [row])]
            for row in rows
        ]
    elif stype == "image":
        images = item.get("images")
        if not isinstance(images, list):
            images = []
        cleaned_images = []
        for entry in images:
            if not isinstance(entry, dict):
                continue
            path = (entry.get("image") or "").strip()
            caption = (entry.get("caption") or "").strip()
            iid = (entry.get("id") or "").strip() or _new_block_id()
            cleaned_images.append(
                {"id": iid, "image": path, "caption": caption}
            )
        legacy_image = (item.get("image") or "").strip()
        legacy_caption = (item.get("caption") or "").strip()
        if legacy_image and not any(i["image"] == legacy_image for i in cleaned_images):
            cleaned_images.insert(
                0,
                {
                    "id": _new_block_id(),
                    "image": legacy_image,
                    "caption": legacy_caption,
                },
            )
        elif legacy_caption and cleaned_images and not cleaned_images[0]["caption"]:
            cleaned_images[0]["caption"] = legacy_caption
        block["images"] = cleaned_images
    elif stype == "evidence":
        ids = item.get("evidence_ids") or []
        if isinstance(ids, str):
            ids = [p.strip() for p in ids.replace(";", ",").split(",") if p.strip()]
        cleaned_ids = []
        for raw in ids:
            try:
                cleaned_ids.append(int(raw))
            except (TypeError, ValueError):
                continue
        block["evidence_ids"] = cleaned_ids
    return block


class ReportTemplate(models.Model):
    """Branding shell + default section outline for EOY reports."""

    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    organisation_name = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text="Defaults to School settings organisation name when blank.",
    )
    header_text = models.CharField(
        max_length=255,
        blank=True,
        default="End of Year Report",
    )
    footer_text = models.CharField(max_length=255, blank=True, default="")
    logo = models.ImageField(
        upload_to="report_templates/logos/",
        blank=True,
        null=True,
    )
    pathway = models.CharField(
        max_length=32,
        blank=True,
        default="",
        help_text="Optional — limit this template to one class-organisation group.",
    )
    default_blocks = models.JSONField(default=default_eoy_blocks)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="report_templates_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def clone(self, *, created_by=None, name=None):
        new = ReportTemplate(
            name=name or f"Copy of {self.name}",
            description=self.description,
            organisation_name=self.organisation_name,
            header_text=self.header_text,
            footer_text=self.footer_text,
            logo=self.logo,
            pathway=self.pathway,
            default_blocks=list(self.default_blocks or []),
            is_active=True,
            created_by=created_by,
        )
        new.save()
        return new


class StudentReport(models.Model):
    """An end-of-year report draft for one student in one academic year."""

    STATUS_DRAFT = "draft"
    STATUS_SUBMITTED = "submitted"
    STATUS_APPROVED = "approved"
    STATUS_RETURNED = "returned"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_SUBMITTED, "Submitted"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_RETURNED, "Returned"),
    ]

    student = models.ForeignKey(
        "students.Student",
        on_delete=models.CASCADE,
        related_name="eoy_reports",
    )
    academic_year = models.ForeignKey(
        "core.AcademicYear",
        on_delete=models.PROTECT,
        related_name="eoy_reports",
    )
    template = models.ForeignKey(
        ReportTemplate,
        on_delete=models.PROTECT,
        related_name="reports",
    )
    title = models.CharField(max_length=255)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
    )
    version = models.CharField(max_length=20, blank=True, default="1.0")
    body_blocks = models.JSONField(default=empty_body_blocks)

    authors = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="eoy_reports_authored",
        help_text="Staff co-authoring this report.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="eoy_reports_created",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="eoy_reports_updated",
    )
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="eoy_reports_submitted",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="eoy_reports_approved",
    )
    approver_notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["student__last_name", "student__first_name", "-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "academic_year"],
                name="unique_eoy_report_per_student_year",
            )
        ]

    def __str__(self):
        return f"{self.student} — {self.title}"

    def mark_submitted(self, user):
        self.status = self.STATUS_SUBMITTED
        self.submitted_at = timezone.now()
        self.submitted_by = user
        self.approver_notes = ""

    def mark_approved(self, user):
        self.status = self.STATUS_APPROVED
        self.approved_at = timezone.now()
        self.approved_by = user

    def mark_returned(self, user, notes=""):
        self.status = self.STATUS_RETURNED
        self.approved_at = None
        self.approved_by = None
        self.approver_notes = notes or ""
        self.submitted_at = None
        self.submitted_by = None
