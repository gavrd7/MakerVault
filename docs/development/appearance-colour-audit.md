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
- This is not a claim that every possible state has been rendered. For the next visual review include seeded records, error and disabled states, long scrollable dialogs, dropdowns, terminal illustrations and copy/selection, installed slicer and advanced preview overlays, real Safari/PWA, and keyboard and forced-colour modes. Review any remaining purple/blue literal by its role, not by global replacement. No colour-mode switch is exposed by this pass.
