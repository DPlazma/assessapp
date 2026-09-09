import django.db.models.deletion
from django.db import migrations, models


def backfill_memberships(apps, schema_editor):
    """Create a ClassMembership for every Student that has a class_group."""
    Student = apps.get_model("students", "Student")
    ClassMembership = apps.get_model("students", "ClassMembership")

    memberships = []
    for student in Student.objects.filter(class_group__isnull=False).select_related("class_group"):
        memberships.append(
            ClassMembership(student=student, class_group=student.class_group)
        )
    if memberships:
        ClassMembership.objects.bulk_create(memberships, ignore_conflicts=True)


class Migration(migrations.Migration):

    dependencies = [
        ("students", "0005_classgroup_academic_year"),
    ]

    operations = [
        migrations.CreateModel(
            name="ClassMembership",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "student",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="class_memberships",
                        to="students.student",
                    ),
                ),
                (
                    "class_group",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="memberships",
                        to="students.classgroup",
                    ),
                ),
            ],
            options={
                "ordering": ["class_group__academic_year", "student__last_name"],
                "unique_together": {("student", "class_group")},
            },
        ),
        migrations.RunPython(backfill_memberships, migrations.RunPython.noop),
    ]
