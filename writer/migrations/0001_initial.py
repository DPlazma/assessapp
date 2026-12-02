import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import writer.models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("core", "0008_auditlog"),
        ("students", "0006_classmembership"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ReportTemplate",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=120)),
                ("description", models.TextField(blank=True, default="")),
                ("organisation_name", models.CharField(blank=True, default="West Gate School", max_length=200)),
                ("header_text", models.CharField(blank=True, default="End of Year Report", max_length=255)),
                ("footer_text", models.CharField(blank=True, default="", max_length=255)),
                ("logo", models.ImageField(blank=True, null=True, upload_to="report_templates/logos/")),
                (
                    "pathway",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("PREP", "Preparations"),
                            ("EXP", "Explorers"),
                            ("FUT", "Futures"),
                            ("HOR", "Horizons"),
                        ],
                        default="",
                        help_text="Optional — limit this template to one pathway.",
                        max_length=4,
                    ),
                ),
                ("default_blocks", models.JSONField(default=writer.models.default_eoy_blocks)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="report_templates_created",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["name"],
            },
        ),
        migrations.CreateModel(
            name="StudentReport",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=255)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("draft", "Draft"),
                            ("submitted", "Submitted"),
                            ("approved", "Approved"),
                            ("returned", "Returned"),
                        ],
                        default="draft",
                        max_length=20,
                    ),
                ),
                ("version", models.CharField(blank=True, default="1.0", max_length=20)),
                ("body_blocks", models.JSONField(default=writer.models.empty_body_blocks)),
                ("submitted_at", models.DateTimeField(blank=True, null=True)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("approver_notes", models.TextField(blank=True, default="")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "academic_year",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="eoy_reports",
                        to="core.academicyear",
                    ),
                ),
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="eoy_reports_approved",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "authors",
                    models.ManyToManyField(
                        blank=True,
                        help_text="Staff co-authoring this report.",
                        related_name="eoy_reports_authored",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="eoy_reports_created",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "student",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="eoy_reports",
                        to="students.student",
                    ),
                ),
                (
                    "submitted_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="eoy_reports_submitted",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "template",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reports",
                        to="writer.reporttemplate",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="eoy_reports_updated",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["student__last_name", "student__first_name", "-updated_at"],
            },
        ),
        migrations.AddConstraint(
            model_name="studentreport",
            constraint=models.UniqueConstraint(
                fields=("student", "academic_year"),
                name="unique_eoy_report_per_student_year",
            ),
        ),
    ]
