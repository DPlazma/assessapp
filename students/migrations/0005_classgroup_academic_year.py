import django.db.models.deletion
from django.db import migrations, models


def backfill_academic_year(apps, schema_editor):
    """Assign all existing ClassGroups to the current academic year."""
    AcademicYear = apps.get_model("core", "AcademicYear")
    ClassGroup = apps.get_model("students", "ClassGroup")
    try:
        current = AcademicYear.objects.get(is_current=True)
    except AcademicYear.DoesNotExist:
        return
    ClassGroup.objects.filter(academic_year__isnull=True).update(
        academic_year=current,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0007_classinsight"),
        ("students", "0004_studentgroup"),
    ]

    operations = [
        migrations.AddField(
            model_name="classgroup",
            name="academic_year",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="class_groups",
                to="core.academicyear",
            ),
        ),
        migrations.RunPython(backfill_academic_year, migrations.RunPython.noop),
    ]
