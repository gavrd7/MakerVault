<p align="center">
  <img src="docs/guide/assets/makervault-logo.jpg" alt="MakerVault logo" width="180">
</p>

<h1 align="center">MakerVault</h1>
<p align="center"><strong>Your workshop, organised.</strong></p>
<p align="center">An open-source, self-hosted home for maker projects, electronics, inventory and 3D printing.</p>
<p align="center">
  <a href="docs/guide/getting-started/install.md">Get started</a> ·
  <a href="https://gavrd7.github.io/MakerVault-docs/">User guide</a> ·
  <a href="https://gavrd7.github.io/MakerVault-docs/slicer/">MakerVault Slicer</a> ·
  <a href="docs/ROADMAP.md">Roadmap</a> ·
  <a href="CHANGELOG.md">What's new</a> ·
  <a href="https://github.com/gavrd7/MakerVault-Hardware">Hardware</a>
</p>

<p align="center">
  <img src="docs/guide/assets/makervault-cover.png" alt="MakerVault cover" width="100%">
</p>

## Make things, not more spreadsheets

A workshop is more than a collection of parts. Projects need components, wiring, models, materials, print jobs and the notes that connect them. MakerVault brings those pieces together, so you can find what you have, see what a build needs and keep a record of what you make.

MakerVault runs on your own server, with your workshop data and files under your control. There is no MakerVault cloud subscription to manage.

## What can you do with MakerVault?

- **Know what you have.** Catalogue electronics, boards, tools and materials; track stock and storage locations. Record incoming orders, receive deliveries in batches and keep invoices and tracking details with the order.
- **Plan and document builds.** Keep notes, attachments, bills of materials, stock allocations and costs together. Clone a project, reuse a project or BOM template, or review possible replacements already in stock.
- **Work with electronics.** Design wiring diagrams with the Wiring Lab and connect components to your existing catalogues.
- **Organise files and models.** Store project files, revisions and 3D models, and preview STL/3MF files in the browser.
- **Prepare and manage prints.** Arrange models, slice them, review G-code and submit prints using supported printer connections.
- **Make it yours.** [Choose a colour palette and Light, Dark or Follow device](docs/guide/using/appearance.md) for your account.
- **Stay informed.** [Choose alerts](docs/guide/using/notifications.md) for printer faults, low stock and project deadlines. Check the bell or send updates to your preferred service.
- **Track filament and finished parts.** Manage material products, physical spools, print records and the parts you produce.
- **Connect the physical workshop.** Use QR/RFID/NFC MakerTags to identify records, with optional printer monitoring, cameras and MakerVault hardware.

<p align="center">
  <img src="https://raw.githubusercontent.com/gavrd7/MakerVault-docs/main/docs/guide/assets/screenshots/dashboard-overview.png" alt="MakerVault dashboard overview" width="92%">
</p>

## From an idea to a finished part

Start with a project and its bill of materials, or reuse a template for a repeat build. Review what is already on your shelves and record anything you need to order. Receive deliveries into Inventory before allocating those parts to the build. Attach design files or a wiring diagram, then prepare a model for printing. Record the result and associate a MakerTag with the box, spool or finished object so you can find its MakerVault record later.

Each part of that workflow can be used on its own, but the connections are what make MakerVault useful across the workbench.

## A slicer built into your workflow

**MakerVault Slicer** is a browser-based workspace for preparing models, choosing native profiles, slicing and reviewing G-code. Instead of tying your library to one slicing application, it provides a shared interface for independently managed engines:

**OrcaSlicer · Creality Print · Bambu Studio · PrusaSlicer · Snapmaker Orca · Elegoo Slicer · Anycubic Slicer Next · UltiMaker Cura**

The workbench includes model placement and transforms, colour, seam, support and fuzzy-skin painting, modifiers, variable layer heights and multi-material preparation where supported by the selected engine and profile. Choose native printer, process and filament profiles for the active engine, or find an official filament profile directly from a loaded slot. The same MakerVault build plate sits under manufacturer artwork whichever engine you use. When no matching artwork is available, the plate uses MakerVault’s own design. Engine versions can be installed, selected and managed separately.

Anycubic Slicer Next supports verified offline slicing. The engine manager prefers the official Linux distribution and may offer separately identified, checksum-reviewed community packages. See the [Anycubic guide](docs/V1_7_7_RELEASE_GUIDE.md) for native restrictions and hardware validation status.

UltiMaker Cura is available through the same engine manager on Linux AMD64. Install an official signed version, choose compatible Cura profiles in the Workbench, and slice and review the result in your private G-code Library. The [Cura guide](docs/guide/3d-printing/slicer.md#ultimaker-cura) explains the supported tools and when the standard printer submission flow is available.

Printer connectivity and advanced combinations depend on the engine, printer and firmware; software validation does not guarantee hardware compatibility. The [MakerVault Slicer guide](https://gavrd7.github.io/MakerVault-docs/slicer/) explains setup, profiles and supported workflows, with more detailed [compatibility and validation notes](docs/guide/3d-printing/slicer.md).

## Get started

Application version: v1.9.7. See the [changelog](CHANGELOG.md) for release history.

MakerVault is designed to be self-hosted with Docker Compose. Its standard deployment uses the application, MakerVault Slicer, PostgreSQL and Redis.

For a Linux installation, download [docker-compose.yml](https://raw.githubusercontent.com/gavrd7/MakerVault/main/docker-compose.yml) and [.env.example](https://raw.githubusercontent.com/gavrd7/MakerVault/main/.env.example) into a deployment folder. Save `.env.example` as `.env`, configure the required settings using the [installation guide](docs/guide/getting-started/install.md), then run:

```bash
sudo docker compose pull
sudo docker compose up -d
```

Visit **`http://YOUR-SERVER-IP:8765`** and follow the first-run setup.

For other setups and day-to-day management, see the [Windows / Docker Desktop guide](docs/guide/getting-started/windows.md), [environment configuration](docs/guide/getting-started/environment.md), [upgrade guide](docs/guide/administration/updates.md) and [backup guide](docs/guide/administration/backup.md).

## A workshop that can grow

MakerVault works in a browser on desktop and mobile. Optional connected devices, including the [MakerVault Terminal](https://github.com/gavrd7/MakerVault-Hardware), bring identification and RFID/NFC workflows to the physical bench.

The project is under active development. Additional integration work, connected hardware and broader real-printer testing are tracked in the [roadmap](docs/ROADMAP.md) and [GitHub issues](https://github.com/gavrd7/MakerVault/issues). Features and hardware support are qualified individually rather than assumed to work with every machine.

## Learn, contribute and get help

- **[User guide](https://gavrd7.github.io/MakerVault-docs/)** — installation, everyday workflows and administration.
- **[Slicer guide](https://gavrd7.github.io/MakerVault-docs/slicer/)** — engine management, profiles, painting and printing.
- **[MakerVault-Hardware](https://github.com/gavrd7/MakerVault-Hardware)** — connected devices, firmware and printable hardware.
- **[Changelog](CHANGELOG.md)** and **[detailed roadmap](docs/ROADMAP.md)** — release history and development priorities.
- **[Contributing](CONTRIBUTING.md)** and **[Support](SUPPORT.md)** — ways to help, ask questions or report a bug.
- **[Development partners](DEVELOPMENT_PARTNERS.md)** — information for manufacturers and collaborators.

MakerVault is an AI-coded open-source project developed under human direction. The maintainer leads product decisions and practical acceptance testing; automated checks do not replace real-world validation.

## Open source and acknowledgements

MakerVault-authored code is licensed under the [GNU Affero General Public License v3](LICENSE). Third-party components retain their respective licences and attributions.

MakerVault Slicer integrates independent upstream projects: [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer), [Creality Print](https://github.com/CrealityOfficial/CrealityPrint), [Bambu Studio](https://github.com/bambulab/BambuStudio), [PrusaSlicer](https://github.com/prusa3d/PrusaSlicer), [Snapmaker Orca](https://github.com/Snapmaker/OrcaSlicer), [ElegooSlicer](https://github.com/elegooofficial/ElegooSlicer) [Anycubic Slicer Next](https://github.com/ANYCUBIC-3D/AnycubicSlicerNext) and [UltiMaker Cura](https://github.com/Ultimaker/Cura). Thank you to their maintainers, contributors and the Slic3r community. See [third-party notices](THIRD_PARTY_NOTICES.md) and [reviewed Orca source/build information](docs/development/orca-corresponding-source.md). No endorsement by these projects is implied.

## Contact

For project enquiries, email [maker@makervault.co.uk](mailto:maker@makervault.co.uk); for manufacturer or development partnerships, use [partnerships@makervault.co.uk](mailto:partnerships@makervault.co.uk).

For support, contact [support@makervault.co.uk](mailto:support@makervault.co.uk) or open a [GitHub issue](https://github.com/gavrd7/MakerVault/issues/new/choose). Please report vulnerabilities privately through the [security policy](SECURITY.md), not in public issues.
