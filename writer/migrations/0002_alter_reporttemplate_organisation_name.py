# Clear West Gate default on ReportTemplate.organisation_name

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("writer", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="reporttemplate",
            name="organisation_name",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Defaults to School settings organisation name when blank.",
                max_length=200,
            ),
        ),
    ]
