from django.conf import settings
from django.db import models
from django.utils import timezone


class AcademicYear(models.Model):
    """Represents an academic year (e.g. 2025-2026)."""

    name = models.CharField(max_length=20, unique=True, help_text="e.g. 2025-2026")
    start_date = models.DateField()
    end_date = models.DateField()
    is_current = models.BooleanField(default=False)

    class Meta:
        ordering = ["-start_date"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self.is_current:
            AcademicYear.objects.filter(is_current=True).exclude(pk=self.pk).update(
                is_current=False
            )
        super().save(*args, **kwargs)


class Term(models.Model):
    """A term within an academic year (Autumn, Spring, Summer)."""

    TERM_CHOICES = [
        ("AUT", "Autumn"),
        ("SPR", "Spring"),
        ("SUM", "Summer"),
    ]

    academic_year = models.ForeignKey(
        AcademicYear, on_delete=models.CASCADE, related_name="terms"
    )
    name = models.CharField(max_length=3, choices=TERM_CHOICES)
    start_date = models.DateField()
    end_date = models.DateField()

    class Meta:
        ordering = ["start_date"]
        unique_together = ["academic_year", "name"]

    def __str__(self):
        return f"{self.get_name_display()} {self.academic_year}"

    @classmethod
    def get_current(cls):
        today = timezone.now().date()
        return cls.objects.filter(start_date__lte=today, end_date__gte=today).first()


class AISettings(models.Model):
    """Singleton model for AI / LLM configuration."""

    PROVIDER_CHOICES = [
        ("none", "Disabled"),
        ("openai", "OpenAI"),
        ("azure", "Azure OpenAI"),
        ("copilot", "Microsoft 365 Copilot"),
        ("gemini", "Google Gemini"),
        ("ollama", "Ollama (local)"),
        ("custom", "Custom endpoint"),
    ]

    provider = models.CharField(
        max_length=10, choices=PROVIDER_CHOICES, default="none"
    )
    api_key = models.CharField(
        max_length=255, blank=True, default="",
        help_text="API key (stored encrypted at rest in production).",
    )
    endpoint_url = models.URLField(
        blank=True, default="",
        help_text="Base URL for API calls (required for Azure / Ollama / Custom).",
    )
    model_name = models.CharField(
        max_length=100, blank=True, default="",
        help_text="e.g. gpt-4o, gpt-3.5-turbo, llama3.",
    )
    enabled = models.BooleanField(
        default=False,
        help_text="Master switch — must be on for any AI features to work.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "AI settings"
        verbose_name_plural = "AI settings"

    def __str__(self):
        return f"AI Settings ({self.get_provider_display()})"

    def save(self, *args, **kwargs):
        self.pk = 1  # enforce singleton
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class DashboardPreference(models.Model):
    """Per-user dashboard widget layout preferences."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="dashboard_preference",
    )
    widget_layout = models.JSONField(
        default=list,
        blank=True,
        help_text="Ordered list of {widget_id, visible} dicts.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Dashboard prefs — {self.user}"


class ClassInsight(models.Model):
    """AI-generated assessment insight for a class (one latest row per class)."""

    class_group = models.OneToOneField(
        "students.ClassGroup",
        on_delete=models.CASCADE,
        related_name="ai_insight",
    )
    content = models.TextField(
        blank=True,
        help_text="Sanitised HTML produced by the AI provider.",
    )
    generated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="class_insights",
    )
    created_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Insight — {self.class_group}"


# ── Arbor Integration ──────────────────────────────────────────────


class ArborSettings(models.Model):
    """Singleton model for Arbor MIS API configuration."""

    base_url = models.URLField(
        blank=True,
        default="",
        help_text="School Arbor URL, e.g. https://west-gate.uk.arbor.sc",
    )
    app_username = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Arbor app username (from developer portal).",
    )
    api_key = models.CharField(
        max_length=500,
        blank=True,
        default="",
        help_text="Arbor API key for your school.",
    )
    enabled = models.BooleanField(
        default=False,
        help_text="Master switch — must be on for Arbor sync to work.",
    )
    last_connected = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Arbor settings"
        verbose_name_plural = "Arbor settings"

    def __str__(self):
        return f"Arbor Settings (enabled={self.enabled})"

    def save(self, *args, **kwargs):
        self.pk = 1  # enforce singleton
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class ArborMapping(models.Model):
    """Maps an AssessApp entity to its Arbor counterpart."""

    ENTITY_CHOICES = [
        ("assessment", "Assessment (Subject)"),
        ("grade", "Grade (Status)"),
        ("period", "Progress Measurement Period (Term)"),
        ("grade_set", "Grade Set"),
    ]

    entity_type = models.CharField(max_length=20, choices=ENTITY_CHOICES)
    local_id = models.CharField(
        max_length=100,
        help_text="AssessApp identifier (e.g. subject PK, status code, term PK).",
    )
    local_label = models.CharField(
        max_length=200,
        blank=True,
        help_text="Human-readable label from AssessApp.",
    )
    arbor_id = models.CharField(
        max_length=100,
        blank=True,
        help_text="Arbor entity ID.",
    )
    arbor_label = models.CharField(
        max_length=200,
        blank=True,
        help_text="Human-readable label from Arbor.",
    )
    arbor_href = models.CharField(
        max_length=500,
        blank=True,
        help_text="Arbor REST href for this entity.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ["entity_type", "local_id"]
        ordering = ["entity_type", "local_label"]

    def __str__(self):
        return f"{self.get_entity_type_display()}: {self.local_label} → {self.arbor_label or '(unmapped)'}"


class ArborSyncLog(models.Model):
    """Tracks each sync attempt and its results."""

    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("running", "Running"),
        ("success", "Success"),
        ("partial", "Partial (some errors)"),
        ("failed", "Failed"),
    ]

    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending")
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
    )
    records_attempted = models.PositiveIntegerField(default=0)
    records_succeeded = models.PositiveIntegerField(default=0)
    records_failed = models.PositiveIntegerField(default=0)
    error_details = models.JSONField(
        default=list,
        blank=True,
        help_text="List of {student, error} dicts for failed records.",
    )
    summary = models.TextField(blank=True)

    class Meta:
        ordering = ["-started_at"]

    def __str__(self):
        return f"Sync {self.started_at:%Y-%m-%d %H:%M} — {self.get_status_display()}"


class AuditLog(models.Model):
    """Immutable audit trail for security-sensitive actions."""

    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=50, db_index=True)
    object_type = models.CharField(max_length=50, blank=True)
    object_id = models.CharField(max_length=50, blank=True)
    object_repr = models.CharField(max_length=255, blank=True)
    student_id = models.PositiveIntegerField(null=True, blank=True, db_index=True)
    details = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-timestamp"]
        indexes = [
            models.Index(fields=["action", "-timestamp"]),
        ]

    def __str__(self):
        who = self.user.username if self.user else "system"
        return f"{self.timestamp:%Y-%m-%d %H:%M} {who} — {self.action}"


def school_logo_upload_path(instance, filename):
    return f"school/logo/{filename}"


def default_class_groupings():
    """Default class-organisation groups (West Gate–shaped starter set)."""
    return [
        {"code": "PREP", "label": "Preparations", "enabled": True, "order": 0, "uses_phases": True},
        {"code": "EXP", "label": "Explorers", "enabled": True, "order": 1, "uses_phases": False},
        {"code": "FUT", "label": "Futures", "enabled": True, "order": 2, "uses_phases": False},
        {"code": "HOR", "label": "Horizons", "enabled": True, "order": 3, "uses_phases": False},
    ]


def branding_context():
    """Minimal branding dict for PDF / email templates (no request)."""
    try:
        school = SchoolSettings.load()
        return {
            "school": school,
            "school_name": school.organisation_name or "AssessApp",
            "grouping_label": school.grouping_label or "Pathway",
            "grouping_label_plural": school.grouping_label_plural or "Pathways",
        }
    except Exception:
        return {
            "school": None,
            "school_name": "AssessApp",
            "grouping_label": "Pathway",
            "grouping_label_plural": "Pathways",
        }


class SchoolSettings(models.Model):
    """Singleton school branding, class groupings, and onboarding state.

    One row per deployment (pk=1). Schools choose what to call their class
    organisation dimension (Pathway / House / …) and how many groups they have.
    """

    organisation_name = models.CharField(
        max_length=200,
        default="Your School",
        help_text="Shown in the app header and PDF footers.",
    )
    logo = models.ImageField(
        upload_to=school_logo_upload_path,
        blank=True,
        null=True,
        help_text="Optional school logo for the navbar and reports.",
    )
    # What teachers call the class-organisation dimension
    grouping_label = models.CharField(
        max_length=40,
        default="Pathway",
        help_text='Singular label, e.g. "Pathway" or "House".',
    )
    grouping_label_plural = models.CharField(
        max_length=40,
        default="Pathways",
        help_text='Plural label, e.g. "Pathways" or "Houses".',
    )
    class_groupings = models.JSONField(
        default=default_class_groupings,
        blank=True,
        help_text='List of {"code","label","enabled","order"} class organisation groups.',
    )
    # Legacy fixed-slot fields (kept for older rows; UI reads/writes class_groupings)
    pathway_prep_label = models.CharField(max_length=40, default="Preparations")
    pathway_exp_label = models.CharField(max_length=40, default="Explorers")
    pathway_fut_label = models.CharField(max_length=40, default="Futures")
    pathway_hor_label = models.CharField(max_length=40, default="Horizons")
    pathway_prep_enabled = models.BooleanField(default=True)
    pathway_exp_enabled = models.BooleanField(default=True)
    pathway_fut_enabled = models.BooleanField(default=True)
    pathway_hor_enabled = models.BooleanField(default=True)
    # Phases (optional band within one grouping)
    phase_1_label = models.CharField(max_length=40, default="Phase 1")
    phase_2_label = models.CharField(max_length=40, default="Phase 2")
    phases_apply_to = models.CharField(
        max_length=32,
        default="PREP",
        blank=True,
        help_text="Legacy: first grouping that uses phases (prefer uses_phases on each group).",
    )
    uses_arbor = models.BooleanField(
        default=True,
        help_text="School uses Arbor MIS integration.",
    )
    uses_microsoft_sso = models.BooleanField(
        default=True,
        help_text="School uses Microsoft Entra SSO.",
    )
    uses_mapp = models.BooleanField(
        default=True,
        help_text="School uses the MAPP learning-priority tool.",
    )
    onboarding_dismissed = models.BooleanField(
        default=False,
        help_text="SLT dismissed the first-run setup checklist.",
    )
    instance_slug = models.SlugField(
        max_length=40,
        blank=True,
        default="",
        help_text="Optional id for this deploy (used in multi-instance MAT setups).",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "School settings"
        verbose_name_plural = "School settings"

    def __str__(self):
        return self.organisation_name or "School settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        if not self.class_groupings:
            self.class_groupings = default_class_groupings()
        self._sync_legacy_pathway_fields()
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, created = cls.objects.get_or_create(pk=1)
        if created:
            from django.conf import settings as dj_settings

            name = getattr(dj_settings, "ASSESSAPP_SCHOOL_NAME", "") or ""
            slug = getattr(dj_settings, "ASSESSAPP_INSTANCE_SLUG", "") or ""
            updates = []
            if name:
                obj.organisation_name = name[:200]
                updates.append("organisation_name")
            if slug:
                obj.instance_slug = slug[:40]
                updates.append("instance_slug")
            if updates:
                obj.save(update_fields=updates)
        elif not obj.class_groupings:
            obj.class_groupings = obj._groupings_from_legacy_fields()
            obj.save(update_fields=["class_groupings"])
        return obj

    def _groupings_from_legacy_fields(self):
        phase_code = (self.phases_apply_to or "").strip()
        return [
            {
                "code": "PREP",
                "label": self.pathway_prep_label or "Preparations",
                "enabled": bool(self.pathway_prep_enabled),
                "order": 0,
                "uses_phases": (not phase_code) or phase_code == "PREP",
            },
            {
                "code": "EXP",
                "label": self.pathway_exp_label or "Explorers",
                "enabled": bool(self.pathway_exp_enabled),
                "order": 1,
                "uses_phases": phase_code == "EXP",
            },
            {
                "code": "FUT",
                "label": self.pathway_fut_label or "Futures",
                "enabled": bool(self.pathway_fut_enabled),
                "order": 2,
                "uses_phases": phase_code == "FUT",
            },
            {
                "code": "HOR",
                "label": self.pathway_hor_label or "Horizons",
                "enabled": bool(self.pathway_hor_enabled),
                "order": 3,
                "uses_phases": phase_code == "HOR",
            },
        ]

    def _sync_legacy_pathway_fields(self):
        """Keep legacy columns roughly in sync for older code paths."""
        by_code = {g.get("code"): g for g in (self.class_groupings or []) if g.get("code")}
        for code, attr in (
            ("PREP", "prep"),
            ("EXP", "exp"),
            ("FUT", "fut"),
            ("HOR", "hor"),
        ):
            g = by_code.get(code)
            if not g:
                continue
            setattr(self, f"pathway_{attr}_label", (g.get("label") or code)[:40])
            setattr(self, f"pathway_{attr}_enabled", bool(g.get("enabled", True)))
        # Legacy single field = first group that uses phases
        phase_codes = [
            g.get("code")
            for g in self._sorted_groupings()
            if g.get("uses_phases") and g.get("code")
        ]
        self.phases_apply_to = (phase_codes[0] if phase_codes else "")[:32]

    def _sorted_groupings(self):
        groups = list(self.class_groupings or [])
        if not groups:
            groups = default_class_groupings()
        # Backfill uses_phases from legacy phases_apply_to when missing
        phase_code = (self.phases_apply_to or "").strip()
        normalised = []
        for g in groups:
            item = dict(g)
            if "uses_phases" not in item:
                item["uses_phases"] = bool(phase_code) and item.get("code") == phase_code
            normalised.append(item)
        return sorted(normalised, key=lambda g: (g.get("order", 0), g.get("label") or ""))

    def get_pathway_choices(self, enabled_only=True):
        choices = []
        for g in self._sorted_groupings():
            code = (g.get("code") or "").strip()
            if not code:
                continue
            if enabled_only and not g.get("enabled", True):
                continue
            choices.append((code, (g.get("label") or code).strip() or code))
        return choices

    def pathway_display(self, code):
        if not code:
            return ""
        for g in self._sorted_groupings():
            if g.get("code") == code:
                return (g.get("label") or code).strip() or code
        return code

    def pathway_enabled(self, code):
        for g in self._sorted_groupings():
            if g.get("code") == code:
                return bool(g.get("enabled", True))
        return False

    def get_phase_choices(self):
        return [
            (1, self.phase_1_label or "Phase 1"),
            (2, self.phase_2_label or "Phase 2"),
        ]

    def pathway_uses_phases(self, code):
        if not code:
            return False
        for g in self._sorted_groupings():
            if g.get("code") == code:
                return bool(g.get("uses_phases"))
        return False

    def groupings_with_phases(self):
        return [g.get("code") for g in self._sorted_groupings() if g.get("uses_phases") and g.get("code")]

    def phase_display(self, phase):
        return dict(self.get_phase_choices()).get(phase, f"Phase {phase}")

    def onboarding_checklist(self):
        """Derive first-run checklist items from live data + this settings row."""
        from assessments.models import AssessmentFramework, FrameworkAssignment
        from students.models import ClassGroup, Subject
        from django.contrib.auth import get_user_model

        User = get_user_model()
        plural = self.grouping_label_plural or "Pathways"
        has_year = AcademicYear.objects.exists()
        has_classes = ClassGroup.objects.exists()
        classes_pathed = (
            ClassGroup.objects.exclude(pathway="").exists() if has_classes else False
        )
        has_subjects = Subject.objects.filter(is_active=True).exists()
        has_framework = AssessmentFramework.objects.filter(is_active=True).exists()
        has_assignment = FrameworkAssignment.objects.exists()
        has_staff = User.objects.filter(is_active=True, is_superuser=False).exists()
        branded = (
            (self.organisation_name or "").strip()
            and self.organisation_name.strip() not in {"Your School", "West Gate School"}
        ) or bool(self.logo)
        has_groups = len(self.get_pathway_choices(enabled_only=False)) >= 1

        items = [
            {
                "id": "branding",
                "label": "Set school name (and optional logo)",
                "done": branded,
                "url_name": "core:school_settings",
            },
            {
                "id": "pathways",
                "label": f"Configure {plural.lower()} (names and how many)",
                "done": has_groups and branded,
                "url_name": "core:school_settings",
            },
            {
                "id": "years",
                "label": "Create academic year and terms",
                "done": has_year,
                "url_name": "core:academic_year_setup",
            },
            {
                "id": "classes",
                "label": f"Assign classes to {plural.lower()}",
                "done": classes_pathed,
                "url_name": "core:classes_manage",
            },
            {
                "id": "subjects",
                "label": "Set up subjects",
                "done": has_subjects,
                "url_name": "core:subjects_manage",
            },
            {
                "id": "frameworks",
                "label": "Add a framework and assign it",
                "done": has_framework and has_assignment,
                "url_name": "assessments:framework_hub",
            },
            {
                "id": "users",
                "label": "Invite or import staff accounts",
                "done": has_staff,
                "url_name": "core:users_manage",
            },
        ]
        if self.uses_arbor:
            arbor = ArborSettings.load()
            items.append({
                "id": "arbor",
                "label": "Connect Arbor (optional but recommended)",
                "done": bool(arbor and arbor.enabled and arbor.api_key),
                "url_name": "core:arbor_settings",
            })
        return items

    @property
    def onboarding_complete(self):
        items = self.onboarding_checklist()
        required = [i for i in items if i["id"] != "arbor"]
        return all(i["done"] for i in required)

    @property
    def show_onboarding(self):
        return not self.onboarding_dismissed and not self.onboarding_complete
