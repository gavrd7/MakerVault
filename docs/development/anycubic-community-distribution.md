# Anycubic community distribution policy

Official APT identities remain preferred. If unavailable, discover stable x86_64 AppImages from MineTech13 and develonrails in descending numeric application version order. Community discovery is not publisher authentication or runtime approval.

Before exposing an installable community release, require an independently reviewed exact archive digest, bounded static extraction without running AppRun or the AppImage runtime, safe file/link handling, native ELF and runtime resource identities, dependency/security review, and isolated native G-code and artwork qualification. Preserve distinct source provenance and feature-specific receipts; a research result cannot grant production permissions. A changed digest is a new candidate even if the version label is unchanged. Do not overwrite an active installation or silently downgrade. Physical validation remains issue #37.

This initial discovery module deliberately does not connect candidates to the production installer. Subsequent work must extend the shared installer and worker identity checks together and prove the actual payload before enabling fallback. No community package is approved by this change.
