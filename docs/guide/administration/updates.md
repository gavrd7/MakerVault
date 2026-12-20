# Update MakerVault

**Goal:** move to the current deployable release while keeping a recoverable copy of your data.

MakerVault updates use published GHCR images and the single repository `docker-compose.yml`.

1. Read the release notes/CHANGELOG for changes since your installed version.
2. If upgrading from before v0.7, read [the migration chapter](../advanced/legacy-upgrade.md) first.
3. Make and verify a [complete backup](backup.md), including media and keys.
4. Keep your existing `.env`; never overwrite it with `.env.example`.

## Recommended: update the pre-built GHCR image

From the directory containing your existing Compose configuration (no Git checkout required):

```bash
sudo docker compose pull
sudo docker compose up -d
sudo docker compose ps
sudo docker compose logs --tail=100 makervault
sudo docker compose exec -T makervault python manage.py v1_release_preflight
```

`docker compose pull` downloads the current MakerVault image and any newer PostgreSQL/Redis image allowed by the Compose file. `docker compose up -d` then recreates only what needs changing.

If you pin the images in `.env`, update both image tags to the same published release before pulling. For example:

```dotenv
MAKERVAULT_IMAGE=ghcr.io/gavrd7/makervault:1.9.7
MAKERVAULT_SLICER_WORKER_IMAGE=ghcr.io/gavrd7/makervault-slicer:1.9.7
```

## Updating the four-container stack

The published images are downloaded from GHCR using **one `docker-compose.yml`**. MakerVault, its slicer, PostgreSQL and Redis are managed together; there are no profiles, extra Compose files or locally built production images.

```bash
sudo docker compose config --quiet
sudo docker compose pull
sudo docker compose up -d
sudo docker compose ps
```

Installed native slicer engines and their registry live in a persistent named volume or configured bind mount. The published slicer image prepares a standard root-owned store at startup using its dedicated installer group, without changing the existing Compose file or engine contents. An installer-owned store remains supported. If a filesystem rejects POSIX group or mode changes, check `sudo docker compose logs slicer-worker`; use a compatible filesystem or a named volume, preserving existing engine data. Never recursively relax permissions. Updating the MakerVault and combined slicer images does not by itself authorise changing the versions of those native engines; use the application engine manager for explicit changes.

**Upgrading an older multi-file staging deployment:** first back up the complete installation, inspect existing custom files and private `.slicer-staging.env`, and preserve existing image identities and the named engine volume. Map relevant settings into the private `.env` before using the one-file configuration. Do **not** delete legacy containers or volumes until the new deployment has been checked and engine installations have been verified. Consult the dedicated [slicer guide](../3d-printing/slicer.md).

Never use `docker compose down -v` for upgrades; it can delete persistent database, media, keys and native engine storage.

**For the v1.7.7 Anycubic Slicer Next integration:** update the application and combined slicer images as a matching published release pair. Do **not** assume an application upgrade changes the independently installed native slicer binaries or enables Anycubic hardware submission. An administrator may install a source-verified Anycubic release through the engine manager after deployment; the publisher source is preferred, and only previously approved, pinned community packages are alternatives when necessary. Confirm native profile discovery and make a small **offline** slice before relying on the integration. See [Anycubic Slicer Next compatibility](../3d-printing/slicer.md#anycubic-slicer-next-v177) and the [v1.7.7 release guide](https://github.com/gavrd7/MakerVault/blob/main/docs/V1_7_7_RELEASE_GUIDE.md).

**Re-slicing after the v1.8.0 hotfix:** update the application and slicer worker as a matching pair. Reopen and re-slice affected Workbench plates; the upgrade does not change any previously generated G-code. Check the G-code preview for the original model layout and confirm that your printer lists the models separately before starting a print.

**To use UltiMaker Cura:** update the application and slicer worker together, then install a verified Cura runtime in the engine manager on Linux AMD64. Use the normal Workbench to select matching profiles, run a small slice and reopen it from the private G-code Library. See the [Cura setup and compatibility guide](../3d-printing/slicer.md#ultimaker-cura).

## Check the result

The `v1_release_preflight` command performs a read-only deployment check for the database, migrations, Redis, encryption key, media/backup storage and production configuration.

Sign in, confirm the version, open a project, download a private file and inspect integrations.

`docker compose restart` does not pull a new image, rebuild source or reload changed environment settings.

## If an update fails

Read the application logs first. Preserve the original backup and avoid repeated destructive experiments. If you need to return to an earlier version, restore the matching database, files, key and configuration with that earlier application version on a clean target. Older code may not understand an upgraded database.

## After upgrading to v1.9.7

Update the **application and slicer worker together** and keep your existing engine store. No engines need to be reinstalled.

If you paused [Spoolman sync](../integrations/spoolman.md), run one manual sync before re-enabling the schedule. MakerVault imports only active Spoolman spools and remembers linked spools deleted in MakerVault. The upgrade does not remove old entries that were already imported. Review those entries separately before deleting anything.

## After upgrading to v1.9.6

Update the **application and slicer worker together**. Keep your existing engine store; installed engines do not need to be downloaded again. The managed [Backup & restore](backup.md) workflow is unchanged. If you use the legacy host backup helper instead, it now accepts the standard Compose filenames, including `docker-compose.yml`.

## After upgrading to v1.9.5

Update the **application and slicer worker together** and keep your existing engine store. Installed versions appear independently of upstream release checks in Engine Manager. No engines need to be reinstalled for this upgrade.

If a Cura filament name appears in more than one diameter, choose the diameter required by the signed printer profile. This is separate from nozzle size. Leave the nozzle on **Profile default** unless you need a compatible alternative.

## After upgrading to v1.9.4

Update **both the application and the slicer worker** to v1.9.4. Keep your existing engine store and open **Engines → Refresh** to see eligible releases. No engine needs to be reinstalled just because you upgraded. By default, signed-in users can manage engines, including Cura. An administrator can restrict that access in the administration panel under Slicer engine access settings.

## After upgrading to v1.9.3

Update the application and slicer worker together and keep the existing engine store. In Engine Manager, refresh available releases to download **OrcaSlicer 2.5.4**. Choose it explicitly after installation if you want to switch; existing versions remain available for rollback.

Re-slice affected Creality plates to get output eligible for mapped CFS submission. Older G-code is not changed by the upgrade. Review the current CFS bay mapping before confirming a print-start.

## After upgrading to v1.9.0

Existing SMTP settings in `.env` continue to apply until an administrator saves an override. [Test email delivery](../advanced/email.md) before relying on password resets. Each user must [select channels and events](../using/notifications.md) to start receiving alerts.

## After upgrading to v1.9.1

Existing accounts keep the Original palette in Dark mode. Each person can choose a different [appearance](../using/appearance.md) without changing anyone else’s settings.

Before slicing again, confirm that **Build plate** matches the surface fitted to your printer. If a supported profile has no default, select a surface manually. See [how Build plate is selected](../3d-printing/slicer.md#choose-the-fitted-build-plate).
