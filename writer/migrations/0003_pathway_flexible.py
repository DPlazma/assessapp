from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("writer", "0002_alter_reporttemplate_organisation_name"),
    ]

    operations = [
        migrations.AlterField(
            model_name="reporttemplate",
            name="pathway",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Optional — limit this template to one class-organisation group.",
                max_length=32,
            ),
        ),
    ]
