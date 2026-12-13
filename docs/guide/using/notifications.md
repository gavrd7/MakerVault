# Workshop notifications

## Get your first alert

1. Open **Settings → User Account → Notifications**. All channels and events start off.
2. Select **In-app inbox**. Expand **3D Printing** and tick **Printer error**, for example.
3. Choose your time zone and select **Save preferences**.
4. Choose **Send test now**, then open the header bell. A test checks delivery. A real printer alert also needs the printer to report the condition.

![Notification provider buttons, delivery channels and 3D Printing event checkboxes](../assets/screenshots/notification-settings.webp)

This example also enables Gotify and ntfy. You can choose any combination. Clear all delivery channels and save to stop new alerts.

## Add a destination

Select a provider button, fill in the details and choose **Save**. Use **Test** to confirm receipt. To receive automatic alerts, tick the channel under **Delivery channels**, choose your events and **Save preferences**.

For **Email**, ask an administrator to [configure SMTP](../advanced/email.md). Choose a verified address. Your verified account email is the default. Add or verify other addresses under **Settings → User Account → Email addresses**. Deleting the destination leaves your account address intact.

Superusers can set up the following HTTPS destinations for their own account. Enter the server address, such as `https://alerts.example.org`, and supply secrets separately.

| Provider | What to enter | Path MakerVault adds |
| --- | --- | --- |
| Gotify | Application token | `/message` |
| Apprise API | Saved configuration key | `/notify/{key}` |
| ntfy | Private topic and any required access token | `/{topic}` |
| Home Assistant | Long-lived access token and notification service, such as `mobile_app_phone` | `/api/services/notify/{service}` (default `/api/services/notify/notify`) |

Use HTTPS even on a local network. Complete endpoints are preserved. For a reverse proxy with a path prefix, include the full endpoint. Use **Edit** without disabling the channel. Leave masked values blank to keep them on the same server. When changing the address, replace or explicitly remove the token. **Delete** disables that channel and cancels pending deliveries to the old destination. Saved encrypted settings override account routes in the environment until removed.

## Browser and PWA push

1. As a superuser, open **Browser / PWA push**, enter an administrator contact email and save. Push services receive this address. Editing it preserves the signing keys. Deleting those keys disables push for everyone and requires fresh registrations.
2. Open MakerVault over HTTPS with a certificate the browser trusts. On iOS, launch the installed Home Screen app. Select **Test** and allow notifications on this device.
3. Enable the browser channel and save preferences. MakerVault retains one subscription per account. Disable and save before switching devices. Push shows a generic notice. Open the bell for details.

If registration fails, check for a certificate warning on the MakerVault address. The certificate must cover the hostname or IP you use. Clicking through a warning can still leave the service worker blocked. For an **AbortError**, try a regular browser window, check site permissions and confirm the browser can reach its push service.

## Choose events

- **3D Printing** uses recorded material requirements for planned jobs with a linked spool. Maintenance intervals use total recorded print hours for each printer.
- **Projects & Inventory** checks open project deadlines today, tomorrow and overdue, outstanding deliveries, remaining spool weights and unallocated catalogue stock. Readiness compares item-based catalogue requirements with available stock and existing allocations. It does not reserve anything.
- **Workshop & Devices** uses recorded drying dates and a 24-hour gap since a paired device last checked in. Inactivity does not prove a device is offline.
- **System & Security** includes sign-ins, password changes and storage warnings. Only superusers can select backup failures and update checks. Opting into release checks contacts GitHub for MakerVault and the configured installer for slicer releases. Numeric versions are compared every six hours.

## Where is my alert?

Open the bell for the latest 50 alerts. History is retained for 30 days even with external delivery only.

- **No entry.** Check saved channels and events. A printer can report an error and a pause at 0% before printing starts. Both can appear if selected. Brief states between polls may be missed. Runout needs an explicit report, such as a recognised Moonraker message or Creality error key. Print completion and failure depend on recorded print history.
- **Pending.** Quiet hours delay external alerts. For example, an alert at 03:04 during 00:00–07:00 quiet hours appears in the bell immediately and waits until 07:00 local time for external delivery. Clear quiet hours and save if you need overnight alerts.
- **Sent.** The provider accepted the request. Check the destination device for receipt.
- **Failed or cancelled.** Check credentials and permissions for HTTP 401 or 403, or the path and service name for 404. Regular failures retry after about 1, 4 and 16 minutes. Changing a destination can cancel queued deliveries.

MakerVault queues detected events immediately and checks every 60 seconds for missed work. Scheduled checks still determine when reminders become due. Repeat observations are suppressed and more than three new alerts of one type are grouped.

Tests bypass quiet hours. Individual provider tests run once without retries and are limited to one per provider per minute. Use **Test destination** with **Send test now** to check one or all enabled channels.

## Administrator environment options

Administrators can also assign HTTPS endpoints by numeric account ID using the following example in the private application environment. Replace the sample values and omit unused channels. Restart the application with its updated environment. Protect this file like a password and remove obsolete account routes.

```dotenv
MAKERVAULT_NOTIFICATION_ROUTES='{"42":{"gotify":{"url":"https://gotify.example.org/message","token":"APP_TOKEN"},"apprise":{"url":"https://apprise.example.org/notify/CONFIG_KEY"},"ntfy":{"url":"https://ntfy.example.org/PRIVATE_TOPIC","token":"ACCESS_TOKEN"},"home_assistant":{"url":"https://ha.example.org/api/services/notify/mobile_app_phone","token":"ACCESS_TOKEN"}}}'
```

Use a dedicated Gotify application, a saved Apprise API configuration, a private ntfy topic or a Home Assistant notify service. External alerts can contain printer names, project names and order references. Use only trusted destinations. Redirects are not followed.

To supply existing browser push keys instead, configure `MAKERVAULT_VAPID_PUBLIC` (base64url uncompressed P-256 public key), `MAKERVAULT_VAPID_PRIVATE` (matching private key file path readable by the worker) and `MAKERVAULT_VAPID_CONTACT` (a mailto URI). Environment signing keys take precedence over keys created in Settings.
