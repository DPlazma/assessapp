# Generated manually for SchoolSettings singleton

from django.db import migrations, models

import core.models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0008_auditlog"),
    ]

    operations = [
        migrations.CreateModel(
            name="SchoolSettings",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "organisation_name",
                    models.CharField(
                        default="Your School",
                        help_text="Shown in the app header and PDF footers.",
                        max_length=200,
                    ),
                ),
                (
                    "logo",
                    models.ImageField(
                        blank=True,
                        help_text="Optional school logo for the navbar and reports.",
                        null=True,
                        upload_to=core.models.school_logo_upload_path,
                    ),
                ),
                ("pathway_prep_label", models.CharField(default="Preparations", max_length=40)),
                ("pathway_exp_label", models.CharField(default="Explorers", max_length=40)),
                ("pathway_fut_label", models.CharField(default="Futures", max_length=40)),
                ("pathway_hor_label", models.CharField(default="Horizons", max_length=40)),
                ("pathway_prep_enabled", models.BooleanField(default=True)),
                ("pathway_exp_enabled", models.BooleanField(default=True)),
                ("pathway_fut_enabled", models.BooleanField(default=True)),
                ("pathway_hor_enabled", models.BooleanField(default=True)),
                ("phase_1_label", models.CharField(default="Phase 1", max_length=40)),
                ("phase_2_label", models.CharField(default="Phase 2", max_length=40)),
                (
                    "phases_apply_to",
                    models.CharField(
                        blank=True,
                        default="PREP",
                        help_text="Pathway code that uses phases (blank = none).",
                        max_length=4,
                    ),
                ),
                (
                    "uses_arbor",
                    models.BooleanField(
                        default=True,
                        help_text="School uses Arbor MIS integration.",
                    ),
                ),
                (
                    "uses_microsoft_sso",
                    models.BooleanField(
                        default=True,
                        help_text="School uses Microsoft Entra SSO.",
                    ),
                ),
                (
                    "uses_mapp",
                    models.BooleanField(
                        default=True,
                        help_text="School uses the MAPP learning-priority tool.",
                    ),
                ),
                (
                    "onboarding_dismissed",
                    models.BooleanField(
                        default=False,
                        help_text="SLT dismissed the first-run setup checklist.",
                    ),
                ),
                (
                    "instance_slug",
                    models.SlugField(
                        blank=True,
                        default="",
                        help_text="Optional id for this deploy (used in multi-instance MAT setups).",
                        max_length=40,
                    ),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "School settings",
                "verbose_name_plural": "School settings",
            },
        ),
    ]
