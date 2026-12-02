# Framework assessment mode: ladder vs tick-off

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("assessments", "0006_framework_status_labels"),
    ]

    operations = [
        migrations.AddField(
            model_name="assessmentframework",
            name="assessment_mode",
            field=models.CharField(
                choices=[
                    (
                        "ladder",
                        "Progress ladder (Not yet → Emerging → Developing → Secure)",
                    ),
                    ("tick", "Tick off (Not started / Done)"),
                ],
                default="ladder",
                help_text=(
                    "Ladder: each statement can be progressed through levels. "
                    "Tick off: each statement is simply achieved or not "
                    "(use when levels are separate groups of statements)."
                ),
                max_length=10,
            ),
        ),
        migrations.AlterField(
            model_name="assessmentframework",
            name="label_nya",
            field=models.CharField(
                blank=True,
                help_text="Optional. Leave blank to use the school default.",
                max_length=40,
                verbose_name="Label: Not Yet Assessed / Not started",
            ),
        ),
        migrations.AlterField(
            model_name="assessmentframework",
            name="label_eme",
            field=models.CharField(
                blank=True,
                help_text="Optional. Ladder mode only.",
                max_length=40,
                verbose_name="Label: Emerging",
            ),
        ),
        migrations.AlterField(
            model_name="assessmentframework",
            name="label_dev",
            field=models.CharField(
                blank=True,
                help_text="Optional. Ladder mode only.",
                max_length=40,
                verbose_name="Label: Developing",
            ),
        ),
        migrations.AlterField(
            model_name="assessmentframework",
            name="label_sec",
            field=models.CharField(
                blank=True,
                help_text="Optional. Leave blank to use the school default.",
                max_length=40,
                verbose_name="Label: Secure / Done",
            ),
        ),
    ]
