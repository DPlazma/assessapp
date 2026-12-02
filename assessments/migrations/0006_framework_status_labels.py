# Custom display labels for NYA/EME/DEV/SEC per framework

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("assessments", "0005_framework_guide"),
    ]

    operations = [
        migrations.AddField(
            model_name="assessmentframework",
            name="label_nya",
            field=models.CharField(
                blank=True,
                help_text="Optional. Leave blank to use the school default.",
                max_length=40,
                verbose_name="Label: Not Yet Assessed",
            ),
        ),
        migrations.AddField(
            model_name="assessmentframework",
            name="label_eme",
            field=models.CharField(
                blank=True,
                help_text="Optional. e.g. Basic for Music.",
                max_length=40,
                verbose_name="Label: Emerging",
            ),
        ),
        migrations.AddField(
            model_name="assessmentframework",
            name="label_dev",
            field=models.CharField(
                blank=True,
                help_text="Optional.",
                max_length=40,
                verbose_name="Label: Developing",
            ),
        ),
        migrations.AddField(
            model_name="assessmentframework",
            name="label_sec",
            field=models.CharField(
                blank=True,
                help_text="Optional. e.g. Maestro for Music.",
                max_length=40,
                verbose_name="Label: Secure",
            ),
        ),
    ]
