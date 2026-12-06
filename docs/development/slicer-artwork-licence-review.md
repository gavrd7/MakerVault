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

## Post-merge rights evidence (5 December 2026)

- The exact [OrcaSlicer 2.5.0 upstream README](https://github.com/OrcaSlicer/OrcaSlicer/blob/40ecc66f78ed72dc368e0c1ebe40d77f00cc8a19/README.md) credits the logo's designer, Justin Levine. Record this attribution explicitly; it does not establish a separate licence for third-party branding.
- [Creality's legal information](https://www.creality.com/resources/legal-information) reserves rights in its website graphics and identifies Creality marks. This website policy is not a determination of the licence for the exact GitHub SVGs copied from slicer repositories; do not treat it as permission for those images either.
- [Snapmaker's terms, section 6.4](https://www.snapmaker.com/terms-of-use), distinguish open-source components and proprietary software and preserve IP notices. They do not explicitly authorize MakerVault's reuse of the separate Snapmaker Orca icon.
- The official Prusa product literature and Bambu product legal notices identify registered or company marks. No asset-specific permission for the copied slicer icons was established during this review. This is an unresolved evidence gap, not a claim that descriptive use necessarily infringes a mark.

Keep the exact source attributions and existing non-endorsement language. Obtain specific rights evidence/maintainer review for the current copied marks and plate art, or use original neutral graphics/text as the fallback. Do not silently claim authorization or contact rights holders without the maintainer's direction. No asset was removed or changed during this evidence-only pass.

## Maintainer decision (5 December 2026)

Gavin requested that the original graphics remain in place pending permission. No copied artwork was replaced, no permission is asserted, and no rights holder was contacted. The exact source identity, author credits, descriptive engine names and non-endorsement notices are retained. The [official OrcaSlicer contact page](https://www.orcaslicer.com/contact/) provides a channel for media/business questions; the [Prusa website terms, section 9.5](https://www.prusa3d.com/page/general-terms-and-conditions-of-use-of-the-prusa-websites_231226/) and [Creality website legal information](https://www.creality.com/resources/legal-information) reserve rights in website graphics and are not a grant of permission for GitHub repository assets. No specific reuse grant for all five exact engine icons and the two bundled bed textures has been established. This is an outstanding permission decision, separate from the successful source audit and not a claim that the current descriptive use is unlawful. Retain an original neutral-identifier fallback if permission is declined or cannot be established.


## Maintainer decision (6 December 2026)

The maintainer accepts the existing descriptive product-identification treatment in MakerVault, a UK-based project: retain the reviewed upstream engine icons and Creality K1/K2 plate textures, use them only to identify compatible third-party products, preserve the source links and credits, and do not imply affiliation, endorsement or ownership. This supersedes the earlier decision to hold the copied artwork pending a separate permission request. The rationale is the upstream open-source project licence evidence and the UK Trade Marks Act 1994 [section 11(2)(c)](https://www.legislation.gov.uk/ukpga/1994/26/section/11) referential-use limitation, subject to honest practices. This records the maintainer's decision, not a legal opinion or a blanket worldwide rights grant; any explicit asset-specific restriction, rights-holder objection or future different use requires reassessment. No artwork changes or external contacts were made.

### Bundled artwork versus imported printer assets

The two named Creality textures are the starter graphics physically checked into both frontend asset directories; they are not the complete set of supported printer graphics. Native profile artwork is separate: `backend/core/slicer_bed_artwork.py` resolves the owned, version-registered official printer profile or exact indexed model's `bed_texture` (SVG) or `bed_model` (STL), validates it and caches on demand when the preview endpoints in `backend/core/slicer_api.py` are requested. The registered source adapters currently cover Orca, Creality Print, Bambu Studio, PrusaSlicer and Snapmaker Orca. Missing, unsupported or invalid assets use the procedural MakerVault plate; a general catalogue record does not guarantee a native asset.

The hardware catalogue's product cover/photo is a separate image pipeline: `backend/core/catalogue_image_sources.py` can identify the exact Orca `<model>_cover.png` from recorded vendor/model/ref metadata, validate the remote image response and retain the upstream URL and source page rather than bundling the image. Manufacturer and other image sources are also supported. Neither pipeline establishes a guarantee every imported printer has a valid image. This decision concerns the checked-in artwork only, not blanket permission for all future remote assets.
