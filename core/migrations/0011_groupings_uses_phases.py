# Backfill uses_phases on each class grouping from legacy phases_apply_to

from django.db import migrations


def backfill_uses_phases(apps, schema_editor):
    SchoolSettings = apps.get_model("core", "SchoolSettings")
    for row in SchoolSettings.objects.all():
        groups = list(row.class_groupings or [])
        if not groups:
            continue
        phase_code = (row.phases_apply_to or "").strip()
        changed = False
        for g in groups:
            if "uses_phases" not in g:
                g["uses_phases"] = bool(phase_code) and g.get("code") == phase_code
                changed = True
        if changed:
            row.class_groupings = groups
            row.save(update_fields=["class_groupings"])


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0010_flexible_class_groupings"),
    ]

    operations = [
        migrations.RunPython(backfill_uses_phases, noop),
    ]
