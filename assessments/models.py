from django.db import models
from django.conf import settings
from students.models import ClassGroup, Student, Subject
from core.models import Term


class AssessmentFramework(models.Model):
    """A framework for assessment (e.g. National Curriculum, Small Steps, EHCP, MAPP)."""

    MODE_LADDER = "ladder"
    MODE_TICK = "tick"
    ASSESSMENT_MODE_CHOICES = [
        (MODE_LADDER, "Progress ladder (Not yet → Emerging → Developing → Secure)"),
        (MODE_TICK, "Tick off (Not started / Done)"),
    ]

    # Default display names for the shared NYA/EME/DEV/SEC ladder.
    # Frameworks may override these; codes and ordinal meaning stay the same.
    DEFAULT_STATUS_LABELS = {
        "NYA": "Not Yet Assessed",
        "EME": "Emerging",
        "DEV": "Developing",
        "SEC": "Secure",
    }
    DEFAULT_TICK_LABELS = {
        "NYA": "Not started",
        "SEC": "Done",
    }

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    assessment_mode = models.CharField(
        max_length=10,
        choices=ASSESSMENT_MODE_CHOICES,
        default=MODE_LADDER,
        help_text=(
            "Ladder: each statement can be progressed through levels. "
            "Tick off: each statement is simply achieved or not "
            "(use when levels are separate groups of statements)."
        ),
    )
    label_nya = models.CharField(
        max_length=40,
        blank=True,
        verbose_name="Label: Not Yet Assessed / Not started",
        help_text="Optional. Leave blank to use the school default.",
    )
    label_eme = models.CharField(
        max_length=40,
        blank=True,
        verbose_name="Label: Emerging",
        help_text="Optional. Ladder mode only.",
    )
    label_dev = models.CharField(
        max_length=40,
        blank=True,
        verbose_name="Label: Developing",
        help_text="Optional. Ladder mode only.",
    )
    label_sec = models.CharField(
        max_length=40,
        blank=True,
        verbose_name="Label: Secure / Done",
        help_text="Optional. Leave blank to use the school default.",
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def is_tick_mode(self):
        return self.assessment_mode == self.MODE_TICK

    def get_status_choices(self):
        """Status codes with this framework's display labels (defaults if blank)."""
        if self.is_tick_mode:
            return [
                (
                    "NYA",
                    (self.label_nya or "").strip() or self.DEFAULT_TICK_LABELS["NYA"],
                ),
                (
                    "SEC",
                    (self.label_sec or "").strip() or self.DEFAULT_TICK_LABELS["SEC"],
                ),
            ]
        return [
            ("NYA", (self.label_nya or "").strip() or self.DEFAULT_STATUS_LABELS["NYA"]),
            ("EME", (self.label_eme or "").strip() or self.DEFAULT_STATUS_LABELS["EME"]),
            ("DEV", (self.label_dev or "").strip() or self.DEFAULT_STATUS_LABELS["DEV"]),
            ("SEC", (self.label_sec or "").strip() or self.DEFAULT_STATUS_LABELS["SEC"]),
        ]

    def get_status_label(self, code):
        return dict(self.get_status_choices()).get(code, code)

    @property
    def has_custom_status_labels(self):
        fields = (
            ("label_nya", "label_sec")
            if self.is_tick_mode
            else ("label_nya", "label_eme", "label_dev", "label_sec")
        )
        return any((getattr(self, f) or "").strip() for f in fields)


def framework_attachment_upload_path(instance, filename):
    return f"framework_guides/{instance.framework_id}/{filename}"


class FrameworkGuideSection(models.Model):
    """A heading + body block on a framework's teacher-facing guide page."""

    framework = models.ForeignKey(
        AssessmentFramework,
        on_delete=models.CASCADE,
        related_name="guide_sections",
    )
    title = models.CharField(max_length=200)
    body = models.TextField(
        blank=True,
        help_text="Plain text or simple HTML (paragraphs, lists, bold/italic).",
    )
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "pk"]

    def __str__(self):
        return f"{self.framework.name}: {self.title}"


class FrameworkAttachment(models.Model):
    """Supporting file attached to a framework guide (handbook, exemplar, etc.)."""

    framework = models.ForeignKey(
        AssessmentFramework,
        on_delete=models.CASCADE,
        related_name="guide_attachments",
    )
    title = models.CharField(max_length=200)
    file = models.FileField(upload_to=framework_attachment_upload_path)
    original_filename = models.CharField(max_length=255, blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="framework_attachments_uploaded",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "-created_at"]

    def __str__(self):
        return self.title or self.original_filename


class FrameworkAssignment(models.Model):
    """Assigns a framework to a class group or individual student."""

    framework = models.ForeignKey(
        AssessmentFramework, on_delete=models.CASCADE, related_name="assignments"
    )
    class_group = models.ForeignKey(
        ClassGroup, on_delete=models.CASCADE,
        null=True, blank=True, related_name="framework_assignments",
    )
    student = models.ForeignKey(
        Student, on_delete=models.CASCADE,
        null=True, blank=True, related_name="framework_assignments",
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                check=(
                    models.Q(class_group__isnull=False, student__isnull=True)
                    | models.Q(class_group__isnull=True, student__isnull=False)
                ),
                name="assignment_target_required",
            ),
        ]

    def __str__(self):
        target = self.class_group or self.student
        return f"{self.framework.name} → {target}"


class PersonalisedFramework(models.Model):
    """Per-student statement selection within a framework.

    When a framework is assigned to a student (directly or via class),
    the teacher can pick which statements are relevant to that individual.
    If no PersonalisedFramework row exists the student sees ALL statements
    (backward-compatible default).
    """

    student = models.ForeignKey(
        Student, on_delete=models.CASCADE, related_name="personalised_frameworks"
    )
    framework = models.ForeignKey(
        AssessmentFramework, on_delete=models.CASCADE, related_name="personalisations"
    )
    statements = models.ManyToManyField(
        "AssessmentStatement", blank=True, related_name="personalisations"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("student", "framework")
        ordering = ["student", "framework"]

    def __str__(self):
        return f"{self.student} — {self.framework.name} personalisation"


class AssessmentArea(models.Model):
    """An area within a framework+subject (e.g. 'Reading — Year 3')."""

    framework = models.ForeignKey(
        AssessmentFramework, on_delete=models.CASCADE, related_name="areas"
    )
    subject = models.ForeignKey(
        Subject, on_delete=models.CASCADE, related_name="assessment_areas"
    )
    name = models.CharField(max_length=200, help_text="e.g. 'Reading — Year 3'")
    year_group = models.PositiveSmallIntegerField(
        blank=True, null=True, help_text="Applicable year group"
    )
    phase = models.PositiveSmallIntegerField(
        blank=True, null=True, help_text="Applicable phase (1 or 2)"
    )
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["subject", "order", "name"]

    def __str__(self):
        return f"{self.name} ({self.framework})"


class SubArea(models.Model):
    """A level/sub-area within an assessment area (e.g. 'Foundation', 'Level 1')."""

    area = models.ForeignKey(
        AssessmentArea, on_delete=models.CASCADE, related_name="sub_areas"
    )
    name = models.CharField(max_length=200, help_text="e.g. 'Foundation', 'Level 1'")
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["area", "order", "name"]

    def __str__(self):
        return f"{self.name} ({self.area.name})"


class AssessmentStatement(models.Model):
    """An individual statement to assess against (e.g. 'I can link what I read to my experiences')."""

    area = models.ForeignKey(
        AssessmentArea, on_delete=models.CASCADE, related_name="statements"
    )
    sub_area = models.ForeignKey(
        SubArea, on_delete=models.CASCADE, null=True, blank=True,
        related_name="statements",
        help_text="Optional level within the area",
    )
    statement_text = models.TextField()
    order = models.PositiveIntegerField(default=0, help_text="Display order within the area")

    class Meta:
        ordering = ["area", "order"]

    def __str__(self):
        truncated = (
            self.statement_text[:80] + "..."
            if len(self.statement_text) > 80
            else self.statement_text
        )
        return truncated


class AssessmentRecord(models.Model):
    """A single assessment entry: student + statement + status."""

    STATUS_CHOICES = [
        ("NYA", "Not Yet Assessed"),
        ("EME", "Emerging"),
        ("DEV", "Developing"),
        ("SEC", "Secure"),
    ]

    # Same teacher cycling cohort/assess buttons within this window updates the
    # latest row instead of inserting intermediates (avoids false regressions).
    COALESCE_SECONDS = 60

    student = models.ForeignKey(
        Student, on_delete=models.CASCADE, related_name="assessment_records"
    )
    statement = models.ForeignKey(
        AssessmentStatement, on_delete=models.CASCADE, related_name="records"
    )
    status = models.CharField(max_length=3, choices=STATUS_CHOICES, default="NYA")
    assessed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="assessments_made",
    )
    assessed_date = models.DateField()
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-assessed_date", "-created_at"]

    def __str__(self):
        return f"{self.student} — {self.get_status_display()} — {self.statement}"

    @classmethod
    def upsert_status(cls, *, student, statement, status, user, notes="", assessed_date=None):
        """Create a mark, or update the latest if the same user just changed it.

        Within ``COALESCE_SECONDS`` of the latest same-user mark, updates that
        row in place and refreshes ``created_at`` so continued cycling keeps
        coalescing. Returns ``(record, created)``.
        """
        from django.utils import timezone

        now = timezone.now()
        if assessed_date is None:
            assessed_date = now.date()
        notes = notes or ""

        latest = (
            cls.objects.filter(student=student, statement=statement)
            .order_by("-assessed_date", "-created_at", "-pk")
            .first()
        )
        if (
            latest
            and latest.assessed_by_id == getattr(user, "pk", None)
            and latest.created_at
            and (now - latest.created_at).total_seconds() <= cls.COALESCE_SECONDS
        ):
            latest.status = status
            latest.assessed_date = assessed_date
            # Slide the grace window with each click (auto_now_add would
            # otherwise freeze created_at at the first click in the burst).
            latest.created_at = now
            latest.save(update_fields=["status", "assessed_date", "created_at"])
            return latest, False

        record = cls.objects.create(
            student=student,
            statement=statement,
            status=status,
            assessed_by=user,
            assessed_date=assessed_date,
            notes=notes,
        )
        return record, True


def previous_status_map(pair_filter, coalesce_seconds=None):
    """Map each AssessmentRecord pk → previous status outside the coalesce window.

    Skips same-assessor marks created within ``coalesce_seconds`` before the
    newer mark, so mid-cycle clicks (EME→DEV→SEC→NYA) do not count as
    regressions against each other.
    """
    from datetime import timedelta

    from django.db.models import Q

    if coalesce_seconds is None:
        coalesce_seconds = AssessmentRecord.COALESCE_SECONDS

    if not isinstance(pair_filter, Q):
        raise TypeError("pair_filter must be a Django Q object")

    rows = list(
        AssessmentRecord.objects.filter(pair_filter)
        .order_by("student_id", "statement_id", "-assessed_date", "-created_at", "-pk")
        .values_list(
            "pk", "student_id", "statement_id", "status", "created_at", "assessed_by_id"
        )
    )
    from collections import defaultdict

    by_key = defaultdict(list)
    for row in rows:
        by_key[(row[1], row[2])].append(row)

    grace = timedelta(seconds=coalesce_seconds)
    prev_map = {}
    for group in by_key.values():
        # group is newest-first
        for i, (pk, _sid, _stid, _status, created, by_id) in enumerate(group):
            for older in group[i + 1 :]:
                _opk, _, _, ostatus, ocreated, oby = older
                if (
                    by_id is not None
                    and oby == by_id
                    and created is not None
                    and ocreated is not None
                    and created >= ocreated
                    and (created - ocreated) <= grace
                ):
                    continue
                prev_map[pk] = ostatus
                break
    return prev_map


class AssessmentSnapshot(models.Model):
    """Termly snapshot of a student's assessment status per area."""

    student = models.ForeignKey(
        Student, on_delete=models.CASCADE, related_name="snapshots"
    )
    area = models.ForeignKey(
        AssessmentArea, on_delete=models.CASCADE, related_name="snapshots"
    )
    term = models.ForeignKey(
        Term, on_delete=models.CASCADE, related_name="snapshots"
    )
    # Counts at time of snapshot
    total_statements = models.PositiveIntegerField(default=0)
    secure_count = models.PositiveIntegerField(default=0)
    developing_count = models.PositiveIntegerField(default=0)
    emerging_count = models.PositiveIntegerField(default=0)
    not_assessed_count = models.PositiveIntegerField(default=0)
    snapshot_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ["student", "area", "term"]
        ordering = ["student", "area", "term"]

    def __str__(self):
        return f"{self.student} — {self.area} — {self.term}"

    @property
    def secure_percentage(self):
        if self.total_statements == 0:
            return 0
        return round((self.secure_count / self.total_statements) * 100)
