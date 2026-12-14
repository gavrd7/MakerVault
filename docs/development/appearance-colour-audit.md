# MakerVault appearance colour audit

This audit follows the staging report that the Settings heading and active tab changed colour while other boxes, search and embedded account buttons retained parts of Original. A palette should colour shared interface roles, not just featured panels. It should not make a status, selected item, warning or diagram harder to interpret.

## Scope and colour ownership

| Area | Follow the palette | Keep independent |
| --- | --- | --- |
| Navigation, global search and headings | Page, sidebar and search surfaces, normal and selected labels, icons, separators, hover, selection and focus | MakerVault logo and third-party logos |
| Dashboard, projects, inventory, catalogue and Files | Panel, card and nested surfaces; section labels and helper copy; grid headers, rows, filters and separators; actions and dialogs | Status and priority badges, stock signals, chart series, thumbnails and uploads |
| Settings and account | Tabs, account options, field inputs, headings and form actions, including the signed-in same-origin embedded account document | Public login, recovery and setup pages; validation and security-status colours |
| Printing and model library | Lists, tabs, cards, menus, labels, configuration controls and modals | Printer telemetry states, camera feed, device and bed artwork, and filament colours |
| Slicer and preview | Shared control surfaces, settings groups, popovers, menus, buttons, icons and slider tracks | Plate and model colours, axes, layer/type legend, toolpath, painting and material meaning |
| MakerTags and wiring | Cards, labels, actions, fields and dialogs | QR/barcode output, wiring colours and exports, device illustrations, and electrical validation states |
| Cross-cutting | Default, subdued and link text; control and panel borders; hover, checked and keyboard focus; disabled controls keep their established affordance | Success/warning/error semantics, transparent modal backdrops, browser forced colours and custom user content |

## Implementation and verification

- A source scan covered colour-bearing declarations in the shared app and component stylesheets, the account stylesheet, and hard-coded CSS/JS/SVG colours in React components. The scan found several separate styling systems: native shell controls, app panel and form classes, AG Grid's injected theme, and a separate Django account document inside Settings. Existing component-level surface/text variables now resolve to the same roles as shared controls.
- Each replaced Original colour remains its declaration's fallback. The selected palette defines the workspace roles once, and both authenticated documents load that stylesheet. Only the signed-in, same-origin embedded account document adopts its parent's palette; directly opened account pages do not.
- Tests compare computed browser colours on actual app routes and dialogs rather than just comparing swatches. Also check desktop and phone widths, overlay headers, nested text, grid surfaces, navigation selection, account iframe boundaries, and persistence/discard behaviour. Preserve contrast between text, surfaces, controls and focus for each palette.
- This is not a claim that every possible state has been rendered. For the next visual review include seeded records, error and disabled states, long scrollable dialogs, dropdowns, terminal illustrations and copy/selection, installed slicer and advanced preview overlays, real Safari/PWA, and keyboard and forced-colour modes. Review any remaining purple/blue literal by its role, not by global replacement. The initial palette-only pass did not expose a colour-mode switch. The follow-up adds Light, Dark and Follow device. Use the authenticated appearance smoke to check mode persistence, live device changes, shared surfaces and embedded account isolation.

## Re-run the colour inventories

From a checkout with frontend dev dependencies installed:

```sh
node frontend/scripts/auditAppearanceSources.mjs > appearance-source-inventory.json
```

For rendered colours, start a disposable, loopback-only MakerVault instance with built frontend assets and use the same environment variables and test account as `appearance-smoke.mjs`:

```sh
node frontend/tests/browser/appearance-inventory.mjs > appearance-rendered-inventory.json
```

The source report gives the file, line, selector and media context for colour declarations, plus candidate literals in JS, JSX and SVG. The browser report compares Original with every named palette on each measurable rendered element and generated pseudo-element, including the embedded Settings documents. It covers text, backgrounds, borders, outlines, shadows, input accents and SVG fill/stroke. It changes only the page's theme attribute during capture and does not save preferences or log record text, URLs, or image contents. Treat unchanged colours as candidates for review, not automatically as defects.

This pass found 2,083 source entries across 47 files and inspected 8,490 colour observations across 56 document snapshots in Chromium at desktop and phone widths. The browser sweep covered available top-level views, Settings tabs, embedded account/security and representative Board Catalogue, Files, Projects, Inventory and Notifications dialogs. This is an isolated app without live printers or a configured slicing workflow; deeper workbench views were reviewed in source, not qualified against a native runtime.

Confirmed UI leftovers addressed in this pass include ordinary links, mobile account shortcut borders, loading spinners, ordinary storage-meter fill, search result and filter colours, nested BOM borders, selection controls and specialised slicer dialog chrome. Threshold colours on storage, printer/job and other status colours, artwork backgrounds, white action labels and scrims remain fixed for their function or contrast.

One residual needing explicit role review is the shared accent badge. The same style currently labels neutral metadata (for example, a search term or model metadata) and functional status (for example, printing, stock in use and pending BOM allocation). Do not globally recolour it. Separate decorative usage from functional status before extending palette coverage there. Use seeded entries and state-specific probes for populated cards, enabled/disabled controls, keyboard navigation, validation failures, and optional hardware-driven views before calling the audit exhaustive. Also confirm results on real iPhone Safari/installed PWA.

### Populated staging feedback follow-up

- Applied palette roles to populated printer and analytics surfaces, camera surrounds, slicer printer art surroundings, toolbar descriptors, flushing matrix, saved drafts, assembly selection, model orientation advice, connected-device tiles, user-storage categories and filament placeholders. The model viewport stays dark; camera pixels, filament swatches, printer state colours and G-code rendering are not transformed.
- Gave model revision history and its three forms distinct columns that stack on narrow screens. Aligned printed-parts filters, wiring cards, MakerTags counts, project empty states and Settings panels with their surrounding content. Removed the redundant slicer intro only when the slicer is available; operational warnings still appear when unavailable.
- Chromium checked populated Connected Devices, Manage model with a long filename, Saved slicing drafts, and style fixtures at 320, 390, 768 and 1440 px. The fixture comparison used Original Dark, Plum Dark and Forest Light and checked that the model viewport and orange filament swatch were unchanged. Django verified that email badges still submit the selected address and preserve the Make Primary action. Live printer hardware and real iPhone Safari were not revalidated in this pass.
