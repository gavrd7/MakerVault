# Slicer artwork and typeface attribution review

Scope: third-party images included in MakerVault's web frontend build, not runtime-downloaded profile thumbnails. Review performed against the **actual checked-in asset paths** and exact upstream revision evidence described in [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md).

## Bundled engine marks

| Local asset | Identity and credited source | Reviewed local Git blob |
| --- | --- | --- |
| `frontend/public/slicer-engines/orcaslicer.svg` | OrcaSlicer original artwork; see [upstream repository](https://github.com/OrcaSlicer/OrcaSlicer/blob/40ecc66f78ed72dc368e0c1ebe40d77f00cc8a19/resources/images/OrcaSlicer.svg) | `f8d677c55578547745ad87ccb99d936ab6b1b04b` |
| `frontend/public/slicer-engines/crealityprint.svg` | Creality Print original artwork; upstream v7.3.0 `resources/images/CrealityPrint.svg` | `013f17bb7768acd278f5a44ed496b3f5858a8c18` |
| `frontend/public/slicer-engines/bambustudio.svg` | Bambu Studio `splash_logo.svg`, source revision `23a33758933e712c6041e1f8f135f7d6b50004aa` | `b8781be37a94f0a6f67e978aada682399ce37f58` |
| `frontend/public/slicer-engines/prusaslicer.svg` | PrusaSlicer original icon, upstream `version_2.9.7` | `927c3e70ba99b04792f432068c1474f1ca8d977f` |
| `frontend/public/slicer-engines/snapmakerorca.svg` | Snapmaker Orca upstream `splash_app_icon.svg`, `v2.4.1` | `5af194dcfe1f51bb67406756ef76823c24442a29` |

Additional ElegooSlicer, Cura and Anycubic icons identified in the third-party notices have separately recorded upstream source artwork identities; these should be reviewed if brought into the checked-in `slicer-engines/` directory. Licence CI now fails when its inventory changes, requiring an explicit review and updated pinned source identities.

**Rights treatment:** Project-level code licences and byte-for-byte source comparisons establish traceable provenance, not a licence to imply sponsorship, use a registered mark as MakerVault branding, or reproduce independently restricted artwork. These marks appear only as product identifiers for independently supported engines, accompanied by linked upstream credits and express non-endorsement text in the About page and notices. Nothing in this PR asserts ownership or transferred trademark rights. For any vendor mark whose separate permissions remain uncertain, the safe replacement is a neutral text engine label, not invented permission.

## Build-plate images

`frontend/public/slicer-bed-art/creality-k1.svg` and `creality-k2.svg` originate in OrcaSlicer **v2.4.2** profile artwork. The [bed-art provenance document](../../frontend/public/slicer-bed-art/README.md) links each upstream SVG, preserves attribution and identifies MakerVault's own logo separately. The bed-art files are independent of the third-party engine marks; preserve upstream rights notices. The procedural plate remains a rendering fallback.

## Bundled typefaces

The four JSON typeface assets under `frontend/src/assets/slicer-fonts/` are distributed with their MAGENTA Ltd. permission and copyright notice in `LICENSE`. Their local filenames are `gentilis_regular.typeface.json`, `helvetiker_bold.typeface.json`, `helvetiker_regular.typeface.json` and `optimer_regular.typeface.json`. The licence permits reproduction and distribution with copyright and permission notice preserved; modified font software cannot continue under a prohibited `MgOpen` name. None of these checked-in filenames uses `MgOpen`. MakerVault packages the notice at `/app/licenses/slicer-fonts-LICENSE`, and licensing CI requires it.

## Release boundary

This record supports a technical attribution and packaging review. It **does not grant or adjudicate** trademark rights. If project maintainers cannot approve the use of particular upstream marks, replace those specific marks with neutral labels before public release. Record that decision in this file and the attribution notices; do not silently update their pinned hashes.
