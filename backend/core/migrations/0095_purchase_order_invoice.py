import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0094_purchase_order_tracking")]

    operations = [
        migrations.AddField(
            model_name="purchaseorder",
            name="invoice",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name="purchase_orders", to="core.fileasset"),
        ),
    ]
