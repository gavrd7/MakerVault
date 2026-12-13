from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0101_expand_appearance_palettes")]
    operations = [
        migrations.AddField(
            model_name="appearancepreference",
            name="mode",
            field=models.CharField(
                choices=[("dark", "Dark"), ("light", "Light"), ("system", "Follow device")],
                default="dark", max_length=6,
            ),
        ),
        migrations.AddConstraint(
            model_name="appearancepreference",
            constraint=models.CheckConstraint(
                condition=models.Q(mode__in=("dark", "light", "system")),
                name="core_appearance_mode_supported",
            ),
        ),
    ]
