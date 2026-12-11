from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0087_slicer_engine_lifecycle_actions")]

    operations = [
        migrations.CreateModel(
            name="CuraRuntimeGate",
            fields=[
                ("version", models.CharField(max_length=11, primary_key=True, serialize=False)),
                ("removal_token", models.UUIDField(editable=False, null=True)),
            ],
        ),
    ]
