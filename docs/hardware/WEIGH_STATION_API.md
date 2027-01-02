# MakerVault Weigh Station API

This is the application-side contract for the Rev A filament weighing station. Use the existing MakerVault device protocol v1 and the existing wire device type `filament_scale`. This document does not describe enclosure, wiring, sensor sampling or calibration firmware. The Terminal (`rfid_terminal`) and CFS RFID workflows do not need to change.

The integration retains the existing endpoint paths and legacy request shapes. New measurement fields and status reporting are additive. Legacy gross payloads may omit `weighing_mode`; MakerVault will now reject unsafe or implausible updates rather than accepting them.

## Authentication and pairing

Connect to the user's configured MakerVault HTTPS origin. Validate the host name and certificate chain against a trusted CA; for a private CA, use the existing trusted-CA setup. Do not disable certificate validation or fall back to HTTP. Do not send credentials on redirects or log claim secrets, tokens, or preview receipts. Use these headers on authenticated requests:

```http
Authorization: Bearer <paired-device-api-key>
Accept: application/json
Content-Type: application/json
```

Send `Content-Type` for JSON request bodies; omit it for GET. Browser endpoints use a signed-in MakerVault session and normal CSRF protection, never a station token. Station routes do not accept browser cookies as a substitute for the bearer key. Firmware reports capabilities; MakerVault enforces authorisation from the active credential, granted scopes, account permissions and ownership, not the reported capabilities.

1. The station generates a cryptographically random claim secret (32 bytes encoded as unpadded base64url is 43 characters) and retains it only while pairing. Send `POST /api/device/v1/pairing/start/`, without a bearer token:

   ```json
   {"device_uid":"weigh-01a2b3c4","device_type":"filament_scale","claim_secret":"<43–128 base64url characters>"}
   ```

   `device_uid` is an installation-stable device identity (8–120 letters, digits, `.`, `_`, `:`, `-`). The response is `201 Created`:

   ```json
   {"pairing_id":"90b935a5-3bff-4f37-9310-00f525a09ae5","confirmation_code":"02694217","expires_at":"2026-12-14T12:05:00Z"}
   ```

   Show the eight-digit **string**, including a leading zero, on the station. The claim lasts five minutes.
2. The user opens **Settings → Connected Devices**, chooses the weigh station type, names the device, enters the code and reviews permissions. The browser submits `POST /api/account/connected-devices/pair/approve/` with `confirmation_code`, `device_type`, `name`, and `scopes`. Select `spools:weight` for weighing and `devices:status` for heartbeats. `inventory:read` and `tags:read` may be granted for supported read-only inventory/tag functions; the station does not need `tags:write`.
3. Submit `POST /api/device/v1/pairing/90b935a5-3bff-4f37-9310-00f525a09ae5/complete/` with `{"claim_secret":"<same secret>"}` and no bearer token. Poll while waiting for browser approval, about every 4–5 seconds, respecting `Retry-After`. `202` returns `{"status":"pending"}`. On `200`, save the API key securely and discard the claim secret:

   ```json
   {"status":"paired","device_id":"9ce9336f-2f41-4ad3-90e9-5bbf97bbb318","api_key":"<one-time credential>"}
   ```

   `410` means expired or already consumed. The server does not reissue a secret after a lost completion reply. If the key could not be saved, have the owner revoke/remove the unusable station entry and pair again; never try to recover a key by weakening authentication.

The browser can list devices with `GET /api/account/connected-devices/`, change name/scopes with `PATCH /api/account/connected-devices/<device_id>/`, revoke with `POST .../<device_id>/revoke/`, or remove with `DELETE .../<device_id>/`. Revoked keys cannot be used. Each station has its own identity and key. Do not copy one station's key to another.

## Status reporting

Send `POST /api/device/v1/heartbeat/` after pairing and about every 60 seconds when connected, using `devices:status`:

```json
{"firmware_version":"0.1.0-dev","capabilities":["weigh_requests"],"status":{"wifi":"connected","api":"ok","hardware":"ok","calibration":"calibrated"}}
```

`200` yields `{"status":"ok"}`. The application marks the station online while its last heartbeat is less than three minutes old. Online means the API was reachable, not that the scale is stable or calibrated. Optional status keys are `wifi`, `api`, `hardware` (values `connected`, `disconnected`, `ok`, `degraded`, `error`, or `unknown`). For `filament_scale`, `calibration` can be `calibrated`, `uncalibrated`, or `unknown`; omit it when unavailable. Do not send calibration coefficients, raw samples or user details. Report `weigh_requests` only if the firmware implements the application-initiated workflow below.

## Standalone weighing

### Identify the spool

`POST /api/device/v1/spools/identify/` requires `spools:weight` and the owner's spool-view permission:

```json
{"kind":"rfid","uid":"04-A1-B2-C3-D4-E5-F6"}
```

`kind` is `rfid` or `nfc`. The UID is a string of 4, 7 or 10 hexadecimal bytes; spaces, `:` and `-` are accepted separators. A matched reply includes the physical spool UUID in `spool.id`, the display ID `spool.spool_id`, catalogue details and any known tare. Use the UUID, not the display ID, in the measurement payload:

```json
{
  "found":true,
  "spool":{
    "id":"4573fb46-0689-4bca-bc6b-99abb1821f74",
    "spool_id":"PLA-042",
    "filament_name":"Workshop PLA",
    "manufacturer":"Example Filament",
    "material":"PLA",
    "colour_name":"Ocean Blue",
    "colour_hex":"#3269A8",
    "remaining_weight_g":"610.00",
    "original_capacity_g":"1000.00",
    "known_tare":{"source":"measured_reusable_spool","weight_g":"224.00","reel_id":"c0065183-27be-4e0f-aa9e-acce2f6d6a3f"}
  }
}
```

Match only by owner-scoped physical UID. Colour, material and printer-side material IDs cannot identify a physical spool. If `found` is false, the response also includes `kind`, the normalized `uid` and `code`: `unknown_tag` (register or associate the tag in MakerVault), `spool_missing` (correct the missing spool association), `not_spool_tag` (the tag belongs to a different record type), or `ambiguous_tag` (resolve conflicting associations). No spool details are returned for those outcomes. A spool without an RFID tag can be selected in the app workflow below. The Terminal/CFS read-only endpoint `GET /api/device/v1/spools/by-rfid/?uid=...` stays unchanged; it is not the station's weighing lookup.

### Measure and preview

Weights are non-negative **decimal strings in grams**, with at most two fractional digits (for example, `"784.00"`), not JSON numbers. UUIDs are strings. Decimal precision on the wire is not a claim about sensor accuracy. Only send a stable, calibrated reading within the supported range. Stop locally on instability, overload, negative readings or sensor fault; do not clamp them to an apparently valid value.

- **Gross** (`weighing_mode:"gross"` or omitted): `gross_weight_g` is the actual loaded spool and filament weight. `tare_weight_g` is the empty spool weight used to calculate net filament. Confirm known/source-labelled tare or supply a measured empty spool weight if it is missing. Never treat unknown tare as zero for gross inventory updates. Tare sources are `measured_reusable_spool`, `nominal_reusable_spool`, `filament_catalogue`, `manual` (no known weight for an ordinary spool), or `unknown` (the linked reel has no known tare). An attached reusable reel's tare takes precedence over factory spool metadata.
- **Session-tared** (`weighing_mode:"session_tared"`): use only if the operator has established a valid zero reference that makes the subsequent measurement the filament-only net weight. Do not tare a partly filled spool and submit an arbitrary difference as its remaining stock. For wire compatibility the net reading is carried in `gross_weight_g`, with `tare_weight_g:"0"`; the actual gross is unknown (`measured_gross_weight_g:null`). Never present the legacy field as a true gross weight in session mode. MakerVault must not subtract another empty spool weight. If the tare was merely a zero for display or the operator cannot verify the reference, use gross mode instead.
- The station's sensor zero offset, calibration, and a spool's physical empty weight are distinct. Tare is a local operation and never sends an inventory write.

For `POST /api/device/v1/measurements/preview/`, generate a fresh UUID once for the weighing attempt, select `target_type:"spool"` and use the identified UUID as `target_id`. Use `update_inventory:true` for the normal workflow. The existing endpoint also supports record-only weighing with `update_inventory:false`; never set it to true for non-spool targets.

```json
{
  "request_id":"26fb8ee6-9329-4c70-8a7f-e1596f87492e",
  "target_type":"spool",
  "target_id":"4573fb46-0689-4bca-bc6b-99abb1821f74",
  "gross_weight_g":"784.00",
  "tare_weight_g":"224.00",
  "weighing_mode":"gross",
  "update_inventory":true
}
```

`200 OK` supplies a reviewable measurement, a signed opaque preview receipt, and a five-minute lifetime. A preview does not change inventory. Example (receipt shortened):

```json
{
  "preview":{
    "request_id":"26fb8ee6-9329-4c70-8a7f-e1596f87492e",
    "target_type":"spool",
    "target_id":"4573fb46-0689-4bca-bc6b-99abb1821f74",
    "gross_weight_g":"784.00",
    "tare_weight_g":"224.00",
    "net_weight_g":"560.00",
    "measured_gross_weight_g":"784.00",
    "weighing_mode":"gross",
    "update_inventory":true,
    "measurement_id":null,
    "known_tare":{"source":"measured_reusable_spool","weight_g":"224.00","reel_id":"c0065183-27be-4e0f-aa9e-acce2f6d6a3f"},
    "previous_spool_weight_g":"610.00",
    "original_capacity_g":"1000.00",
    "remaining_percentage":"56.00",
    "difference_g":"-50.00"
  },
  "preview_receipt":"<opaque receipt>",
  "expires_in_seconds":300,
  "requires_confirmation":true
}
```

Display the server's net weight and previous weight, and show which tare was used. If capacity or previous weight is not known, represent unavailable percentage/difference as unknown, never zero. A negative difference means less filament than the previous recorded remaining weight. Do not silently overwrite inventory with a reading the server rejects as implausible, or replace a known tare with a guessed value. Spool inventory updates reject readings above 5 kg, retired spools, and net readings exceeding known capacity by more than the greater of 5 g or 2%. Capacity uses the spool's recorded initial weight, otherwise the product's nominal weight. This tolerance is server validation, not hardware calibration. Resolve the problem and obtain a fresh preview.

### Confirm, cancel or recover

1. Only the explicit physical Confirm action may send `POST /api/device/v1/measurements/confirm/`. Send the **same** request fields as preview plus the full `preview_receipt`. Keep the UUID, original submitted JSON values and receipt together. A valid first confirmation is `201 Created`, `{"created":true,"measurement":{...}}`; the measurement includes its non-null `measurement_id`. It sets inventory remaining to the authoritative net value (it is not an extra print-consumption deduction).
2. An identical retry under the same credential returns the existing measurement (`created:false`) and cannot apply another stock update. Following a lost reply or reconnect, first call `GET /api/device/v1/measurements/requests/<request_id>/` using that same key. `200` returns `{"confirmed":true,"measurement":{...}}`; `404` does not prove that another device or fresh pairing can safely replay it. Do not silently replay an unconfirmed operation after reboot, expiry, inventory change or operator cancellation.
3. **Back / Cancel** on a standalone preview simply discards the local attempt and receipt. There is no standalone cancel call: the server had not changed stock. Discarded receipts must never be sent for confirmation. If that UUID is already confirmed, cancellation is not an undo.
4. If a preview is stale, out of date, expired or invalid, discard the receipt. Return to review with a fresh measurement and explicitly confirm again. Never use a new UUID as an automatic fallback for a lost response. A conflict indicates the displayed preview is no longer valid.

Use `GET /api/device/v1/measurements/history/?target_type=spool&target_id=<spool_uuid>` to read up to 25 recent measurements with `spools:weight` and owner view permission. Physical rows report `source:"physical_measurement"`, `source_device_name`, `source_device_id` (when paired), `updated_spool`, and the recorded weights. The browser history is `GET /api/weight-history/?target_type=spool&target_id=<spool_uuid>` (session only; optional `limit` defaults to 5, range 1–100). Browser history also reports the confirming MakerVault user for application-initiated updates, where available. Timestamps are server-generated ISO-8601 values. Do not use firmware timestamps as the inventory authority.

## Application-initiated weighing

The owner picks an existing spool and eligible online station in MakerVault. This can be an untagged spool. The station should display the requested spool code before accepting; do not substitute an RFID match for the selected target. Discovery and acknowledgement must not change inventory.

**Browser routes (session/API CSRF):**

| Method | Route | Request |
| --- | --- | --- |
| POST | `/api/account/weigh-requests/` | `{ "device_id": "<station UUID>", "spool_id": "<spool UUID>", "request_id": "<new UUID>" }` |
| GET | `/api/account/weigh-requests/<request_id>/` | No body; recover progress or result |
| POST | `/api/account/weigh-requests/<request_id>/` | `{ "action": "confirm", "preview_id": "<UUID from reviewed request>" }` or `{ "action": "cancel" }` |

**Station routes (bearer, assigned station only):**

| Method | Route | Request |
| --- | --- | --- |
| GET | `/api/device/v1/pending-work/` | No body; returns a `weigh_request` object or `{"weigh_request":null}` |
| GET | `/api/device/v1/weigh-requests/<request_id>/` | No body; read that request's status |
| POST | `/api/device/v1/weigh-requests/<request_id>/` | `{"action":"accept"}`, `{"action":"cancel"}`, or submit below |

```json
{
  "action":"submit",
  "measurement":{"gross_weight_g":"784.00","tare_weight_g":"224.00","weighing_mode":"gross"}
}
```

Discovery returns the assigned request under `weigh_request`, with `id`, `status`, `device_id`, `spool_id`, `spool`, `expires_at` and `preview` when available. Both parties require current spool-view and edit permission; the station must keep its own `spools:weight` scope. `spool_id` at the request level is the spool UUID, while `spool.spool_id` is the display code. The other device and browser routes wrap progress in `request`; `preview_id` binds the browser decision to the exact sample. A ready request exposes measurement values directly under `request.preview` and its deadline under `request.preview_expires_at`. The signed receipt stays on the server. `request.measurement` holds the confirmed result. Use the request UUID supplied by MakerVault, not a new standalone measurement UUID. Do not invoke standalone confirmation with an application-request UUID. The browser is the only party that can commit an app-initiated result after review; the station may accept, submit or cancel. The request state moves `pending` → `accepted` → `ready` → `confirmed`; terminal alternatives include `cancelled`, `expired` or `unavailable`. A submitted reading is still only a preview until the browser confirms it. The request expires after ten minutes. `preview_expires_at` is the earlier of the request deadline and the standalone preview lifetime. After an expired or stale preview, the workflow returns to `accepted` and requires a new sample. A ready result can still be reviewed if a station temporarily stops heartbeating, provided its credential remains active and the review has not expired. Revocation or re-pairing never transfers unfinished work to the new key.

Poll about every 5–10 seconds when idle or 2–5 seconds while waiting on an active request. Do not poll in a tight loop. For example, receive pending work, show `PLA-042`, wait for local acceptance, submit the stable 784 g gross/224 g empty reading, and show that review is pending in MakerVault. After browser confirmation, poll status for the final record and display 560 g remaining. After cancel, expiry or an unavailable state, clear the local operation. An identical `submit` retry in `ready` returns the existing preview. A different sample conflicts with `preview_locked` while that preview is active. Recover ambiguous POST outcomes with GET and use the current status before taking another action.

## Error and retry handling

Treat HTTP status and any machine-readable response code as authoritative; do not parse translated/display text. Older v1 responses may include only `{"error":"..."}`; use the status fallback. Do not treat an HTML response, login redirect, failed TLS check or malformed JSON as successful.

| Status | Firmware action |
| --- | --- |
| `400 Bad Request` | Check UID/UUID, units, required fields, supported weighing mode and tare; do not blindly retry. |
| `401 Unauthorized` | Credential or pairing proof rejected. Stop sending measurements and show that authorisation needs attention. |
| `403 Forbidden` | Check trusted HTTPS, granted device scopes, paired station state and owner permissions. Do not fall back to browser cookies. |
| `404 Not Found` | Target or request is unavailable to this credential. For unresolved tags, guide the owner to Maker Tags/spool settings; do not pick another spool by colour. |
| `409 Conflict` | Resolve stale inventory, known tare mismatch, expiry, duplicate ID with different data, or invalid request transition as applicable. Recover confirmed outcomes via status; require a new review for changed data. |
| `410 Gone` | Pairing session expired/consumed or an application-initiated request ended. Pair again or start a new request only when the owner is ready or has requested it. |
| `413 Content Too Large` | Keep device measurement/identification JSON within 1 KiB and pairing/status JSON within 2 KiB. Never upload raw samples. |
| `422 Unprocessable Content` | `tare_required`, `implausible_weight` or `scale_capacity`: stop and resolve the physical weight or tare before previewing again. |
| `429 Too Many Requests` | Honour `Retry-After` (seconds), then resume with backoff. |
| `503 Service Unavailable`, connection loss or timeout | Wait and back off. On an uncertain measurement write, ask status before any retry. Never modify cached inventory while offline. |

Measurement `code` values include `invalid_measurement` and `preview_required` (`400`); `tare_mismatch`, `retired_spool`, `invalid_preview`, `preview_expired`, `request_conflict` and `stale_inventory` (`409`); and the `422` cases above. Application request failures also include `accept_required` (accept before submitting), `preview_locked` (a different sample is already awaiting review), `review_required` (re-read and review the current preview), `request_ended` (stop the operation), and station availability/busy conflicts. Rate limiting and older protocol responses may provide only `error`.

Use bounded TLS/HTTP timeouts (for example, start around 10 seconds and tune on real hardware). Reuse connections where supported without bypassing TLS validation. Use exponential backoff with jitter after connectivity failures, and reset it after recovery. Existing default authenticated quotas are 120 reads and 30 write-class calls per key per minute, configurable by the server; do not assume equal settings in every deployment.

Existing opt-in low-filament and device-inactivity alerts already see the updated inventory and station heartbeat. Device-inactivity alerts use the existing 24-hour rule, not the three-minute online indicator. No additional station-specific alert subscriptions are created by pairing.

For a hardware-free walkthrough against a development instance, see the [Weigh Station simulator](WEIGH_STATION_SIMULATOR.md).
