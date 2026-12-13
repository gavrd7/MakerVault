# Email and account recovery

SMTP lets MakerVault send password resets and [email alerts](../using/notifications.md). You can use the in-app inbox without a mail server.

## Configure SMTP in Settings

1. Sign in as a superuser. Open **Settings → Users & storage → Account onboarding → Configure SMTP**.
2. Enter the mail server and an authorised sender address. Use the port and encryption your provider specifies, usually **STARTTLS** on 587 or **SSL** on 465.
3. Enter the username and password together. Re-enter both on every save. Leave both blank only for an unauthenticated relay. Use plain transport only on a trusted, unauthenticated relay.
4. Select **Save SMTP settings**. Check the active source and sender in **Account onboarding**.

Saving replaces the entire configuration immediately. MakerVault encrypts it using a key derived from `DJANGO_SECRET_KEY`. Preserve this key with your backups. If you rotate it, re-enter the settings.

## Configure SMTP in .env

Alternatively, edit the private `.env` beside your Compose file. Replace these example values with your provider’s details.

```dotenv
EMAIL_HOST=smtp.example.org
EMAIL_PORT=587
EMAIL_HOST_USER=YOUR_SMTP_USERNAME
EMAIL_HOST_PASSWORD=YOUR_SMTP_PASSWORD
EMAIL_USE_TLS=true
EMAIL_USE_SSL=false
DEFAULT_FROM_EMAIL="MakerVault <maker@example.org>"
EMAIL_TIMEOUT=15
```

For SSL on port 465, set `EMAIL_USE_TLS=false` and `EMAIL_USE_SSL=true`. Never enable both. The timeout is in seconds. Recreate the application from the Compose directory to load changes.

```bash
sudo docker compose up -d --force-recreate --no-deps makervault
```

**Saved settings take precedence.** If you previously saved settings in the interface, select **Restore .env settings** to remove that override. This leaves the file unchanged. An empty `EMAIL_HOST` with no override disables outgoing email.

## Verify account recovery

In **Account onboarding**, check the test recipient and select **Send test email**. Look for the message below. If it fails, check the active settings source, encryption, sender permissions and outbound SMTP access.

![MakerVault email test confirming SMTP delivery for password resets](../assets/screenshots/smtp-test.webp)

Request a password reset for a local account you control. Check that the link uses the correct HTTPS hostname. The SMTP test checks administrator mail delivery. To check a user's alert address, use **Notifications → Email → Test** separately.

## Recover a local password without email

An authorised server operator can reset a local password interactively:

```bash
sudo docker compose exec makervault python manage.py changepassword USERNAME
```

Replace `USERNAME`. The prompt avoids putting the new password in shell history. This is not a general MFA-bypass procedure. Use saved MFA recovery codes or the authentication provider's supported recovery process as applicable.

If `MAKERVAULT_ADMIN_PASSWORD` remains configured, startup can reset that configured administrator's password again. Clear the bootstrap password after the initial setup if you want later interactive password changes to persist across restarts. The beginner guide avoids that bootstrap method.
