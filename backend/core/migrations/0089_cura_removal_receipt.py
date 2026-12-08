from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0088_cura_runtime_gate")]

    operations = [
        migrations.AddField(
            model_name="curaruntimegate",
            name="removal_receipt",
            field=models.CharField(editable=False, max_length=64, null=True),
        ),
        migrations.AddConstraint(
            model_name="curaruntimegate",
            constraint=models.CheckConstraint(
                condition=models.Q(removal_receipt__isnull=True) | models.Q(removal_token__isnull=False),
                name="cura_removal_receipt_requires_fence",
            ),
        ),
    ]
