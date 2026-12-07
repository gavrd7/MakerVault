# Native slicer version compatibility

MakerVault uses one installed-version lifecycle across OrcaSlicer, Creality
Print, Bambu Studio, PrusaSlicer, Snapmaker Orca, Elegoo Slicer and Anycubic
Slicer Next. Official package discovery and extraction differ by publisher, but
version activation, rollback and compatibility reporting use common contracts.

## Three separate verifications

1. **Package provenance and installed executable identity.** Install only
   allowlisted, versioned publisher distributions with the package checksum
   validated against publisher-provided metadata. Anycubic additionally supports
   explicitly reviewed community AppImage digests and independently measured
   native ELF hashes, never an unreviewed 'latest' executable. The installer
   records the exact native entrypoint SHA-256. New versions can coexist with
   the selected working version.
2. **Native test evidence.** `native-compatibility.json` in each versioned
   engine directory records the same feature categories: real single/multi
   G-code, colour/seam/support/fuzzy painting, variable layers, positive and
   negative modifiers, prime tower placement, flush-volume effects, combined
   features and physical printer submission. Untested is not passed. The
   installer currently reports CLI startup separately; only Prusa's
   installation procedure additionally proves real single-material extrusion.
3. **Version-specific feature admission.** The backend and unprivileged
   slicing worker independently validate native projects and feature
   compatibility. A reporting receipt cannot bypass native G-code audits,
   printer submission restrictions or unsupported material counts.

The common data model contains the same categories for every engine. Passing
`--help` does not confer full-feature support. The real fixture test and its
scope must be established for **every exact new runtime version**, even for
upstream forks with compatible APIs.

## Native test suites and evidence

`slicer_worker/native_suite_evidence.py` maps named native fixtures onto
only the feature effects each fixture explicitly asserts. The real test
process supplies the actual pass/fail result. An unsuccessful test reports
`failed`; an unexecuted test reports `not_tested`. No test assumes
printer submission from offline G-code.

For Anycubic, the manual official Linux workflow downloads the original
publisher DEB, checks its APT-listed SHA-256, and runs the staged vendor
executable through the MakerVault worker on real Kobra X STL and advanced
3MF fixtures. The workflow produces the review artifact
`anycubic-official-native-evidence.json`, keyed to both the original ELF
digest and its MakerVault launcher digest. The manual workflow currently
depends on a vendor CDN which has returned HTTP 403 to GitHub runners.
Independently reviewed community archives are now an alternative *distribution*
source, not publisher-authenticated releases. Their separate
`anycubic-community-native-review.json` artifact binds the original archive
digest, ELF identity, full native file manifest and MakerVault launcher identity.
The research workflow does not automatically promote feature permissions.
See [Anycubic community policy](anycubic-community-distribution.md).

Only independently asserted Anycubic categories are marked passed by that
workflow. Its research-only flush-volume and prime-tower position diagnostics
do **not** qualify those features, and no offline run approves ACE slot
routing, multi-unit physical addressing or actual printer submission.

## Reviewed promotion

An exact-version native suite artifact is **not automatically an installer
approval**. An installer administrator must examine the source, native
binary identity, fixture version and individual test results before
promoting the evidence. Run the following command as the engine-store
installer UID (10002), with the reviewed artifact made available inside the
isolated container:

```sh
python3 -m slicer_worker.native_suite_promotion \
  --store /opt/engine-store \
  --evidence /path/to/reviewed-native-evidence.json \
  --reviewed
```

This local-only tool is intentionally not exposed to the browser or engine
installer HTTP service. It rechecks the installed engine, exact application
version and executable SHA, verifies the existing installer receipt, and, for
Anycubic, checks the package and original ELF provenance identities. It
re-derives feature outcomes from named suite results rather than trusting an
arbitrary submitted list of passed capabilities. It atomically updates only
the selected version's reporting receipt, without switching versions or
changing printer permission. Both official DEB and reviewed community
distributions are independently validated against their own archive/ELF
identity, rather than treating the community package as an official one.

For Anycubic's future native 3MF releases, the backend and worker also
require promoted evidence for real G-code, multi-material, colour/seam/
support/fuzzy painting, variable layers, modifiers and combinations for the
**currently active exact executable**, before enabling its offline native
project workflow. The former version-number-only 2.0.0.7 exception has been
removed; even an installed 2.0.0.7 executable needs its own native receipts.
Expanded 5–16 logical tools require independent exact-native evidence; they
are not conferred by baseline four-tool acceptance. Source-local actual
G-code auditing still runs on every job.

## Qualification gaps

The official full-feature Anycubic suite still needs a successful native
publisher-package run for publisher-specific qualification. A separately
reviewed community source can be promoted only against its exact installed
archive, native ELF, file manifest, launcher and actual G-code evidence. Other engines already have
dedicated real-binary CI diagnostics, but those workflows still need to
produce the same machine-readable, version-and-binary-bound review artifact;
the generic one-suite identifiers in `native_suite_evidence.py` do **not**
claim that those tests have run for an arbitrary new version. For all seven
engines, review and promote the effect-specific native tests before enabling
a new native schema. Preserve known-working versions for rollback.

Hardware-specific print submission is independently qualified and must
never be inferred from passing an offline slicing suite.
