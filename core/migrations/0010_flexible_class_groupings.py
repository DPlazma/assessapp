# Flexible class groupings: dimension label + JSON list (any count)

from django.db import migrations, models

import core.models


def populate_class_groupings(apps, schema_editor):
    SchoolSettings = apps.get_model("core", "SchoolSettings")
    for row in SchoolSettings.objects.all():
        if row.class_groupings:
            continue
        row.class_groupings = [
            {
                "code": "PREP",
                "label": row.pathway_prep_label or "Preparations",
                "enabled": bool(row.pathway_prep_enabled),
                "order": 0,
            },
            {
                "code": "EXP",
                "label": row.pathway_exp_label or "Explorers",
                "enabled": bool(row.pathway_exp_enabled),
                "order": 1,
            },
            {
                "code": "FUT",
                "label": row.pathway_fut_label or "Futures",
                "enabled": bool(row.pathway_fut_enabled),
                "order": 2,
            },
            {
                "code": "HOR",
                "label": row.pathway_hor_label or "Horizons",
                "enabled": bool(row.pathway_hor_enabled),
                "order": 3,
            },
        ]
        if not row.grouping_label:
            row.grouping_label = "Pathway"
        if not row.grouping_label_plural:
            row.grouping_label_plural = "Pathways"
        row.save()


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0009_schoolsettings"),
    ]

    operations = [
        migrations.AddField(
            model_name="schoolsettings",
            name="grouping_label",
            field=models.CharField(
                default="Pathway",
                help_text='Singular label, e.g. "Pathway" or "House".',
                max_length=40,
            ),
        ),
        migrations.AddField(
            model_name="schoolsettings",
            name="grouping_label_plural",
            field=models.CharField(
                default="Pathways",
                help_text='Plural label, e.g. "Pathways" or "Houses".',
                max_length=40,
            ),
        ),
        migrations.AddField(
            model_name="schoolsettings",
            name="class_groupings",
            field=models.JSONField(
                blank=True,
                default=core.models.default_class_groupings,
                help_text='List of {"code","label","enabled","order"} class organisation groups.',
            ),
        ),
        migrations.AlterField(
            model_name="schoolsettings",
            name="phases_apply_to",
            field=models.CharField(
                blank=True,
                default="PREP",
                help_text="Grouping code that uses phases (blank = none).",
                max_length=32,
            ),
        ),
        migrations.RunPython(populate_class_groupings, noop),
    ]
