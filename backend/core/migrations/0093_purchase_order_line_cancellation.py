from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0092_purchase_orders")]

    operations = [
        migrations.AddField(
            model_name="purchaseorderline",
            name="cancelled_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
