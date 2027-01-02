from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0102_appearance_mode")]
    operations = [
        migrations.AddField(model_name="printingintegrationsetting", name="auth_method", field=models.CharField(max_length=12, default="none", choices=[("none", "None"), ("bearer", "API key / Bearer token"), ("password", "Username and password"), ("oauth", "OIDC / OAuth 2.0")])),
        migrations.AddField(model_name="printingintegrationsetting", name="auth_options", field=models.JSONField(default=dict, blank=True)),
        migrations.AddField(model_name="printingintegrationsetting", name="auth_secret", field=models.TextField(blank=True, default="", editable=False)),
    ]
