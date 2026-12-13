# Appearance feasibility (issue #124)

## Findings

The signed-in application is React with a Django-rendered HTML shell. Its shared CSS is around 380 KB, mostly literal dark colours rather than theme tokens. Settings already has responsive tabs and uses session-authenticated JSON APIs. The sign-in pages have their own stylesheet. AG Grid, charts, the slicer's 3D canvas and material artwork are not reliable targets for broad CSS colour replacement.

An accent palette is feasible now without moving controls or changing any workflows. A complete light mode is feasible, but only after semantic surface, text, border and state tokens are adopted by the affected views and renderers. A few global CSS overrides or an inversion filter would leave mixed light/dark surfaces and could distort filament, bed artwork, chart series, and device status. System mode should resolve between two qualified themes, not ship before light mode.

## First pass: opt-in accent palettes

- Add a personal **Settings → Appearance** tab on the existing layout: Original (default), Ocean, Plum, Forest, Ember, Graphite and Midnight. Preview in the actual workspace before **Save appearance**, and discard unsaved changes on leaving Appearance; **Reset to default** restores the shipped look. Theme changes must not change any layout, density, touch target, workflow or role.
- Use shared semantic tokens for opt-in workspace background, hero and metric surfaces, headings, descriptive text, primary actions, selection, sidebar colour and keyboard focus. Retain the current Original appearance and keep functional/status colours, photos, charts, slicer canvas, logos, and existing account/sign-in pages unchanged. Theme-selected navigation and settings tabs use a complete one-pixel boundary rather than a left-only stripe; keyboard focus remains separate.
- Store only a fixed palette identifier against the authenticated account. No raw CSS, uploaded theme definitions, remote fonts/assets, or dependencies. A missing preference row means Original; no backfill required. DB backups include preferences and the row cascades on account deletion. A private, non-cacheable HTML response sets the palette before the stylesheet paints, without an inline script or device storage. Signing into a different account must not inherit a previous account's palette.
- Test all optional palettes against WCAG 2.2 AA targets: 4.5:1 for normal text and 3:1 for meaningful control boundaries and focus where applicable. Keep labels and focus visible, without adding transitions.

## Colour modes

Dark, Light and Follow device are independent of the palette. Migration 0102 keeps existing accounts on Dark and preserves their saved palettes. Dark + Original continues to use the original stylesheet fallbacks. The signed-in HTML carries the account preference and a self-hosted bootstrap resolves the device preference before CSS paint; Follow device listens for changes without a save or reload. Embedded same-origin account settings share the mode, while standalone sign-in and recovery pages retain their existing appearance.

Light uses semantic surface and text tokens, including the shared controls, grids and dialogs. It does not invert the UI or recolour printer statuses, filament, artwork or scene geometry. Staging verification should cover real iPhone Safari/PWA and populated or hardware-driven views not fully exercised in the isolated browser test. Keep issue #124 open for that acceptance and any separately approved presentation variants. Do not change density, sizing or layouts as part of mode selection.
