# MakerVault v1.7.5 — Production stability hotfix

This maintenance release addresses production slicer connectivity, catalogue availability and startup reliability following v1.7.4.

## Changes

- Asynchronous official release discovery, coalesced refresh requests, GitHub rate-limit backoff and explicit catalogue outage reporting. Previously verified entries are retained during provider failures and installed inventory remains accessible independently.
- Improved worker health probes, database startup retries and disconnected-client handling. An unreachable worker is distinguished from an empty engine installation.
- Fixed camera discovery rendering and selected spool colour inheritance for new plate objects.
- Clarified custom Compose DNS aliases and non-destructive engine recovery.

## Upgrade

Follow the [standard update procedure](guide/administration/updates.md). Back up the database and persistent application and engine storage before updating. Use the matching application and combined slicer images for 1.7.5; the normal release workflow publishes both and embeds the slicer image identity in the application. Preserve existing volumes, bind mounts and engine-store ownership. If using custom Compose service names, retain the legacy `slicer-worker` network alias or update both worker and installer endpoints to the actual service hostname. Do not reinstall engines merely because catalogue discovery is unavailable.

After updating, verify database readiness, worker/installer connectivity, installed engine inventory, catalogue recovery and a representative slice. Check camera discovery and selected spool colour when adding models. See the [slicer guide](guide/3d-printing/slicer.md) for troubleshooting and platform restrictions.

## Validation

[Hotfix PR #228](https://github.com/gavrd7/MakerVault/pull/228) passed all ten workflows at its final head, including 404 worker unit tests and the asynchronous catalogue outage/recovery regression. This is automated software validation, not a claim of live production or additional physical printer qualification. Existing engine compatibility restrictions remain unchanged.

The release tag and paired images must be published by the maintainer after release preparation merges.
