# Expand pathway code length; drop fixed choices

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("students", "0006_classmembership"),
        ("core", "0010_flexible_class_groupings"),
    ]

    operations = [
        migrations.AlterField(
            model_name="classgroup",
            name="pathway",
            field=models.CharField(
                blank=True,
                default="",
                help_text="School class-organisation group code (see School settings).",
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="student",
            name="pathway",
            field=models.CharField(blank=True, default="PREP", max_length=32),
        ),
    ]
