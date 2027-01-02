# Anycubic official-source recovery diagnostic

On 28 December 2026 the official Anycubic APT index and its single indexed
Linux package (application 2.0.0.7, Debian version `1:2.0.0.7`) were accessible
from the development environment. The
[upstream 403 report](https://github.com/ANYCUBIC-3D/AnycubicSlicerNext/issues/21)
remains open, so other regions and hosted runners may still be blocked.

The downloaded publisher DEB was 153,651,122 bytes and matched the live
indexed SHA-256 `fd6c63718b6dc8aee080562f5697e47570fb6b36db1bd703620a7ddae69713a2`.
Compared with the already reviewed MineTech13 2.0.0.7 AppImage, the native ELF,
all 2,406 resource files and 12 runtime library files matched (2,419 shared
native files in total). The official package additionally has two CMake files
and two static archives; it is **not** an identical package. Its staged native
manifest is `af0638c024c260d35b7760b01586537c60fcfaf6263309d09a67a68cebea9ba2`.
The trusted MakerVault-generated launcher also matches the reviewed community
launcher. This is file/provenance evidence, not publisher signature
verification or a transfer of community feature approvals.

The actual official staged candidate started with `--help`, sliced a single
STL using the existing MakerVault worker (87,800 G-code bytes, 611 positive
moving deposition segments), and completed the existing native four-material
tower relocation experiment at (30,30) and (220,205) using stock Kobra X
0.4 mm profiles. Each target showed 17,200 positive moves across 86 deposited
layers; the alternative region had zero moves. The same experiment passed
with the exact reviewed community AppImage. The local development runtime
lacked Xvfb, so these were isolated **offscreen-only** diagnostics; the new
narrow workflow repeats them using the production virtual-display wrapper.

Run `Anycubic official source recovery` manually to repeat the exact comparison
and CLI regression on a Linux runner. It intentionally fails when the
publisher is unreachable, the exact pinned package is unavailable, any
native file changes, or slicing fails. It does not publish or promote an
engine. The separate manually dispatched `Anycubic official Linux binary
diagnostic` remains the full source-specific native feature suite. Review that
suite before granting any new official feature receipt; retain the existing
community selection, versions and rollback policy. No physical ACE behaviour
or printer submission has been established by these diagnostics.

The separate upstream
[2.0.0.7 filament usage report](https://github.com/ANYCUBIC-3D/AnycubicSlicerNext/issues/23)
describes incorrect per-tool accounting when a second colour begins only on
upper layers. That exact Windows multi-part case is not covered by this
tower/independent-object probe and was not reproduced with the local
production transport. It remains an open investigation, not a claim of a
fixed upstream bug.
