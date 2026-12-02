from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("staff", "0004_staffprofile_arbor_staff_id"),
        ("core", "0010_flexible_class_groupings"),
    ]

    operations = [
        migrations.AlterField(
            model_name="staffprofile",
            name="lead_pathway",
            field=models.CharField(
                blank=True,
                default="",
                help_text="For Pathway/House leads: which class-organisation group they oversee.",
                max_length=32,
            ),
        ),
    ]
