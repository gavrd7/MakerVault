<p align="center">
  <img src="docs/guide/assets/makervault-logo.jpg" alt="MakerVault logo" width="180">
</p>

<h1 align="center">MakerVault</h1>
<p align="center"><strong>Make things, not more spreadsheets.</strong></p>
<p align="center">A free, open-source workshop manager for makers, electronics enthusiasts and 3D printing hobbyists. Plan builds, track parts and filament, and manage prints in one place instead of juggling separate apps.</p>
<p align="center">Self-hosted on your own server, with your workshop data under your control.</p>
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

## Why MakerVault?

- **Free and open source.** No subscription fees or paid slicing credits.
- **Fully self-hosted.** Run on your own hardware and keep control of your data.
- **Organised inventory.** Know what parts and materials you have, where they are and what your next build needs.
- **Electronics reference library.** Find component and board information and bring it into your projects.
- **Connected project management.** Keep bills of materials, design files, notes and costs together.
- **Manufacturer-independent 3D printing.** Manage supported printers, filament and print jobs in one place.
- **Eight slicer engines, one workspace.** Prepare and slice models from your browser, without cloud processing limits.
- **Desktop and mobile access.** Work at your desk or physical workbench, with optional QR/RFID/NFC tagging.

## What can you do with MakerVault?

- **Know what you have.** Catalogue electronics, boards, tools and materials; track stock and storage locations. Record incoming orders, receive deliveries in batches and keep invoices and tracking details with the order.
- **Plan and document builds.** Keep notes, attachments, bills of materials, stock allocations and costs together. Clone a project, reuse a project or BOM template, or review possible replacements already in stock.
- **Work with electronics.** Design wiring diagrams with the Wiring Lab and connect components to your existing catalogues.
- **Organise files and models.** Store project files, revisions and 3D models, and preview STL/3MF files in the browser.
- **Prepare and manage prints.** Arrange models, slice them, review G-code and submit prints using supported printer connections.
- **Make it yours.** [Choose a colour palette and Light, Dark or Follow device](docs/guide/using/appearance.md) for your account.
- **Stay informed.** [Choose alerts](docs/guide/using/notifications.md) for printer faults, low stock and project deadlines. Check the bell or send updates to your preferred service.
- **Track filament and finished parts.** Manage material products, physical spools, print records and the parts you produce, with optional [Spoolman or authenticated Spoolman-NG synchronisation](docs/guide/integrations/spoolman.md).
- **Connect the physical workshop.** Use QR/RFID/NFC MakerTags to identify records, with optional printer monitoring, cameras and MakerVault hardware.

<p align="center">
  <img src="https://raw.githubusercontent.com/gavrd7/MakerVault-docs/main/docs/guide/assets/screenshots/dashboard-overview.png" alt="MakerVault dashboard overview" width="92%">
</p>

## From an idea to a finished part

Start with a project and its bill of materials, or reuse a template for a repeat build. Review what is already on your shelves and record anything you need to order. Receive deliveries into Inventory before allocating those parts to the build. Attach design files or a wiring diagram, then prepare a model for printing. Record the result and associate a MakerTag with the box, spool or finished object so you can find its MakerVault record later.

Each part of that workflow can be used on its own, but the connections are what make MakerVault useful across the workbench.

## A slicer built into your workflow

**MakerVault Slicer** lets you prepare, slice and preview 3D models without leaving MakerVault. Work from a desktop, tablet or phone, with all slicing performed on your own hardware rather than in the cloud.

Choose from eight independently managed slicing engines, all accessible through the same MakerVault workspace:

**OrcaSlicer · Creality Print · Bambu Studio · PrusaSlicer · Snapmaker Orca · Elegoo Slicer · Anycubic Slicer Next · UltiMaker Cura**

- Arrange, scale and prepare models on an interactive build plate.
- Choose compatible native printer, process and filament profiles.
- Fine-tune your prints with painting, modifiers, variable layer heights and multi-material tools where supported.
- Preview and save G-code, then send it to supported printers.
- Install, update and switch between available engine versions from within MakerVault.

There are no cloud slicing credits, subscription fees or service-imposed usage limits. Available tools and printer compatibility vary by engine, profile and firmware. See the [MakerVault Slicer guide](https://gavrd7.github.io/MakerVault-docs/slicer/) for setup and everyday workflows, and the [detailed compatibility notes](docs/guide/3d-printing/slicer.md) for engine-specific requirements and hardware validation.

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

MakerVault Slicer integrates independent upstream projects: [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer), [Creality Print](https://github.com/CrealityOfficial/CrealityPrint), [Bambu Studio](https://github.com/bambulab/BambuStudio), [PrusaSlicer](https://github.com/prusa3d/PrusaSlicer), [Snapmaker Orca](https://github.com/Snapmaker/OrcaSlicer), [ElegooSlicer](https://github.com/elegooofficial/ElegooSlicer), [Anycubic Slicer Next](https://github.com/ANYCUBIC-3D/AnycubicSlicerNext) and [UltiMaker Cura](https://github.com/Ultimaker/Cura). Thank you to their maintainers, contributors and the Slic3r community. See [third-party notices](THIRD_PARTY_NOTICES.md) and [reviewed Orca source/build information](docs/development/orca-corresponding-source.md). No endorsement by these projects is implied.

## Contact

For project enquiries, email [maker@makervault.co.uk](mailto:maker@makervault.co.uk); for manufacturer or development partnerships, use [partnerships@makervault.co.uk](mailto:partnerships@makervault.co.uk).

For support, contact [support@makervault.co.uk](mailto:support@makervault.co.uk) or open a [GitHub issue](https://github.com/gavrd7/MakerVault/issues/new/choose). Please report vulnerabilities privately through the [security policy](SECURITY.md), not in public issues.
