# MakerVault v1.7.7 — Anycubic Slicer Next

MakerVault v1.7.7 adds **Anycubic Slicer Next** to the integrated MakerVault Slicer workbench, bringing the total to **seven independently managed native slicing engines**. Prepare models, choose real native profiles, paint supported surfaces, configure materials and review G-code without leaving MakerVault.

## What's new

- **Anycubic Slicer Next integration:** a shared plate workspace with native printer, process and filament profiles and compatible cross-manufacturer machine selections.
- **More built-in tools:** independently verified offline colour, seam, support and fuzzy-skin painting; variable layer heights; positive and negative modifiers; prime-tower controls; and explicitly qualified combinations.
- **Multi-material preparation:** the reviewed native 2.0.0.7 software passed offline tests with up to **16 logical materials** on separately assigned plain models. This is **not** physical 16-colour or ACE feeder certification.
- **Native printer bed artwork:** verified installed PNG textures and STL geometry where available, falling back to MakerVault's procedural plate.
- **Safer version management:** the official Anycubic Linux package is preferred. If its distribution is unavailable, separately labelled, **independently reviewed and checksum-pinned** community AppImages may be offered. Installed versions remain individually selectable; unreviewed downloads and later versions do not inherit approvals.
- **Compatibility-aware editing:** MakerVault restricts combinations that the exact native binary cannot reliably produce, rather than silently discarding user settings or editing native G-code.

## Known limitations

The reviewed native executable does not reliably honour **stock manual directional flushing overrides** or arbitrary mixed-feature combinations. Different per-object variable-layer schedules with the prime tower enabled are rejected by the native CLI; matching schedules or a user-selected tower-off configuration may be used instead. A separately qualified, narrowly bounded alternate purge-volume mode remains available where its test conditions are satisfied.

**Physical Anycubic printer submission and ACE slot/feeder routing have not been validated.** This release qualifies offline slicing; hardware verification is tracked in [issue #37](https://github.com/gavrd7/MakerVault/issues/37). A reviewed community executable is not claimed to be publisher-authenticated.

## Updating

Back up your MakerVault data, keys, configuration and native engine storage, then use the standard [upgrade procedure](guide/administration/updates.md) with the **matching v1.7.7 application and slicer images** after the release has been published. You do not need to reinstall existing native engines merely because the MakerVault application version changes.

Read the [v1.7.7 release guide](V1_7_7_RELEASE_GUIDE.md), [slicer user guide](guide/3d-printing/slicer.md) and [full changelog](../CHANGELOG.md) for further detail.

Thanks to the upstream slicer authors and independent contributors. MakerVault is not affiliated with or endorsed by Anycubic or the other slicer vendors.
