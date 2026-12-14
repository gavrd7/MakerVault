# Find your way around

| Area | Use it for |
| --- | --- |
| Dashboard | Workspace/storage summaries, live printer status and compact camera feeds |
| Search | Universal search and filtered results with direct navigation to records |
| Maker Tags | QR/NFC/RFID identities, printable labels and record resolution |
| Interactive Wiring | Project or standalone board/component wiring diagrams |
| Inventory | The physical boards, components, tools and other assets you own |
| Board Catalogue | Shared board descriptions and technical specifications |
| Components | Shared descriptions of generic maker components |
| Projects | Build notes, BOMs, allocated stock, files and repository links |
| 3D Printing | Printers, cameras, filament products, spools, models, print records and retained printed parts |
| Files | Uploaded assets, including files with no project |
| Settings | Administrative schedules, integrations and account/storage controls, according to permissions |
| About | Version, application information and media attribution |

The lower navigation area links to **Administration**, **Account & Security** and **Sign out**. Administration opens Django's management interface and requires suitable permissions; ordinary workshop tasks use the main application.

## Tables and detail views

Use the page's search and filter controls to narrow a list. Select a record to open its full details. In Inventory, supported cells can be edited inline; use the detail editor when you need to review several fields together. Check that the save succeeds before closing a form.

On a phone, panels stack and some tables scroll horizontally. Swipe the table to reach hidden columns. A desktop is more comfortable for large cataloguing sessions or detailed model inspection, but the same server and records are available from both.

## Shared information and your own records

Catalogue edits may affect the descriptions other users see. Your inventory quantity and project notes are personal records. Creating another account is not a way to access the first account's projects. See [accounts and storage](../administration/accounts.md).

## Printer viewing and setup

**Open 3D Printing** opens the complete workspace. A printer’s **Open live** action shows telemetry and optional controls. Configured camera feeds appear automatically on visible dashboard and printer cards, with **Fullscreen** opening the viewer rather than setup. Use **Camera setup** on the printer card to configure sources or choose the preview camera. See [camera feeds](../integrations/printer-cameras.md).

## Search, tags and wiring

Use the shell search to locate a record, or open Search for filters. Maker Tags links a QR/NFC/RFID identity to an owned record and keeps reassignment history; supported reader/browser capabilities determine which scan methods are available. Interactive Wiring stores diagrams with board/component nodes, pin connections and export options. Its basic electrical checks depend on available catalogue data and do not replace device specifications or an electrical design review.

## Notifications

Open **Settings → User Account → Notifications**. All channels and events start off. Select **In-app inbox**, choose events and a time zone, then save. **Send test now** sends a fixed message to the saved channels, including during quiet hours. Tests are limited to one per minute. Open the header bell for the latest 50 alerts and delivery results. MakerVault keeps this account history for 30 days even if you select only external delivery. Clear the channels to stop new alerts.

MakerVault checks for pauses, errors and runout when a live printer snapshot is saved. Detected alerts go straight to the worker. The bell listens for live changes while the page is visible. Every 60 seconds MakerVault rechecks conditions and picks up missed deliveries, and the visible bell refreshes even if its live connection is unavailable. Time-based reminders still depend on scheduled checks. A state that starts and ends between printer polls may go unreported. Completed and failed prints come from live print history. A pause alone does not indicate filament runout. Explicit runout reports are supported for recognised Moonraker messages and Creality error keys. Different firmware may report different information. Alerts never issue printer commands.

- **3D Printing** uses recorded material requirements for planned jobs with a linked spool. Maintenance intervals use total recorded print hours for each printer.
- **Projects & Inventory** checks open project deadlines today, tomorrow and overdue, outstanding deliveries, remaining spool weights and unallocated catalogue stock. Readiness compares item-based catalogue requirements with available stock and existing allocations. It does not reserve anything.
- **Workshop & Devices** uses recorded drying dates and a 24-hour gap since a paired device last checked in. Inactivity does not prove a device is offline.
- **System & Security** includes sign-ins, password changes and storage warnings. Only superusers can select backup failures and update checks. Opting into release checks contacts GitHub for MakerVault and the configured installer for slicer releases. Numeric versions are compared every six hours.

Repeated observations of the same condition are suppressed. A group of more than three new alerts of one type is summarised. Quiet hours delay external delivery in your selected time zone. Failed channels retry after approximately 1, 4 and 16 minutes. Check the bell for pending, sent, failed or cancelled delivery. A sent status means the provider accepted the request.

### External destinations

Email requires configured SMTP. Under **Notification providers → Email**, choose a verified address and select **Save**. Your verified account email is the default. Use **Edit** to choose another address, **Test** to send a message or **Delete** to stop email alerts without removing the address from your account. To add or verify an address, open **Settings → User Account → Email addresses**.

Superusers can select a button under **Notification providers** above the delivery channels to save a Gotify, Apprise, ntfy or Home Assistant HTTPS destination for their own account. For Gotify, enter the HTTPS server address and application token. MakerVault adds `/message` to a bare address. For Home Assistant, enter the HTTPS server address and long-lived access token. MakerVault adds `/api/services/notify/notify` by default. Set **Notification service** to a configured action such as `mobile_app_phone` to target a device. For Apprise API, enter the server address and **Configuration key**. MakerVault adds `/notify/{key}`. For ntfy, enter the server address and **Private topic**. MakerVault adds `/{topic}`. Enter any access token separately. These fields are masked after saving. Leave them blank when editing to keep them on the same server URL.

Existing complete endpoints are used as entered. If the server is behind a reverse proxy with a path prefix, enter the complete endpoint including the prefix.

MakerVault encrypts the details using a key derived from the Django secret. Saved details override the environment for that provider. Select **Edit** to change an enabled destination. Leave the token blank to keep it when the address is unchanged. If the address changes, enter a new token or explicitly remove the stored token. **Delete** turns off just that channel and restores any environment setting for future use. Pending alerts for the previous destination are cancelled.

For push, select **Browser / PWA push**, enter an administrator contact email and choose **Save**. This creates one signing identity for the instance. The push services receive the contact address. Editing the contact preserves the keys. Removing the keys turns off push for the entire instance and requires all devices to register again. Each user needs to enable push and grant browser permission. Environment keys take precedence. Preserve the Django secret and database when moving the instance.

Use **Test** beside a saved provider to send one message there before turning on regular alerts. These individual tests bypass quiet hours, run once without retries and are limited to one per provider per minute. Push tests request permission on the current device. For automatic alerts, enable the channel checkbox and save. When multiple channels are enabled, choose one under **Test destination** to test it alone. The bell shows delivery status even if the inbox channel is disabled. The one-minute test limit applies to repeat requests. The first test is queued immediately. Confirm actual receipt on the destination device. If a test fails, check the bell for an HTTP status. Check the token and permissions for 401 or 403, and the endpoint or service name for 404. If browser registration fails before a test is queued, check site permissions and browser push connectivity.

Administrators can also assign HTTPS endpoints by numeric account ID using the following example in the private application environment. Replace the sample values and omit unused channels. Restart the application with its updated environment. Protect this file like a password and remove obsolete account routes.

```dotenv
MAKERVAULT_NOTIFICATION_ROUTES='{"42":{"gotify":{"url":"https://gotify.example.org/message","token":"APP_TOKEN"},"apprise":{"url":"https://apprise.example.org/notify/CONFIG_KEY"},"ntfy":{"url":"https://ntfy.example.org/PRIVATE_TOPIC","token":"ACCESS_TOKEN"},"home_assistant":{"url":"https://ha.example.org/api/services/notify/mobile_app_phone","token":"ACCESS_TOKEN"}}}'
```

Use a dedicated Gotify application, a saved Apprise API configuration, a private ntfy topic or a Home Assistant notify service. External alerts can contain printer names, project names and order references. Use only trusted destinations. Redirects are not followed.

To supply existing browser push keys instead, configure `MAKERVAULT_VAPID_PUBLIC` (base64url uncompressed P-256 public key), `MAKERVAULT_VAPID_PRIVATE` (matching private key file path readable by the worker) and `MAKERVAULT_VAPID_CONTACT` (a mailto URI). Use HTTPS. Save the browser channel and grant permission. On iOS use the installed Home Screen app. One subscription is retained per account. Disable and save before enabling on another device. Push contains a generic notice. Open the bell for details.

### Appearance

Choose **Dark**, **Light** or **Follow device** independently of your colour palette. Follow device updates when the browser's light/dark preference changes. Existing accounts stay on Dark unless they change it. Reset restores Dark and the Original palette.

Open **Settings → Appearance** to preview the Original, Ocean, Plum, Forest, Ember, Graphite or Midnight palette. The workspace previews your choice while Appearance is open. Choose **Save appearance** to keep it, or **Cancel preview** to go back without saving. The choice follows your account on other devices when they next open MakerVault. **Reset to default** restores the Original palette. Alternative palettes change the workspace background, shared panels, tables, dialogs, headings and controls without recolouring status indicators, charts, or model previews.

Palettes change the sidebar colour and key interface accents without changing layouts, printer status indicators, material colours, charts or model previews. Sign-in screens retain MakerVault's standard appearance.
