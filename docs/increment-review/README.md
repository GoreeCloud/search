# Incremental release qualification — December 4, 2026

Founder accepted recommendation to stop adding features and consolidate qualification. The feature baseline is c546d280f13d027fcb8c7d013fb5cdf3e836ee13 (both hosted CI checks successful; exact-source VPS build and 67 tests passed). Feature development PR #12 remains separate from frozen stabilization PR #11 and running private staging cbb28fb. Version remains 0.4.0-dev pending release acceptance; no tag or deployment.

## Consolidated feature scope

- Current-page website facets, local filtering, atomic bulk saving and text/JSON link export.
- Three-result comparison, saved-link search/order, temporary annotation categories and private notes excluded from exports.
- Separate offline calculator and text analyzer; exact percentage calculations shared across browser, CLI and MCP.
- Website discovery and reviewable site-specific query drafts.
- Explicitly opt-in, tab-only recent searches, bounded to 20 query/scope pairs, consent reset and pending-response cleanup.

No additional capabilities, storage, authentication, ingress, or external provider permissions in this consolidation. Approved Focus Lens and vendored UI tokens unchanged.

## CSS equivalence

Removed redundant earlier rules and grouped shared dialog/scroll/utility styles. Original 30,564 bytes / 335 lines; final sizes recorded in qualification log. Initial comparison exposed malformed grouped selectors; corrected and recaptured. In one disposable Chromium fixture session, swap exact baseline/candidate CSS via DevTools, compare geometry and every reported computed style property of visible DOM nodes, then capture matched viewport PNGs. All 16 states match computed style and geometry (3,753 node comparisons). Twelve PNGs are byte-identical; four differ only at small rounded-dialog edge regions: comparison mobile 12 pixels, saved mobile 4, offline mobile 3, settings dark 3. Original and candidate images retained for these differences. No horizontal overflow at 320, 390, or 1440 CSS pixels. This is a regression equivalence check, not independent visual fidelity certification or full visual design acceptance.

Reproduce from a clean candidate checkout, with the existing Python and Chromium tooling:
```sh
umask 077
W=$(mktemp -d)
export W
git show c546d280f13d027fcb8c7d013fb5cdf3e836ee13:web/app.css > "$W/baseline.css"
node tests/visual-consolidation.mjs
```
Use CHROME_FLATPAK=1 for the existing laptop Flatpak Chrome installation. Only the disposable synthetic fixture is used. Do not run against personal browser sessions. Review any reported pixel differences, even if computed styles match.

## Release gates

Run complete Python, arithmetic/unit/date/collection, browser, official SDK (hosted CI), static asset, deterministic package inventory and container shutdown qualification. Preserve isolated source and image identity. Remaining gates: approved authenticated live mobile route, human physical-device and assistive technology review, independent VFS acceptance, HTTP security and deadline qualification, full supply-chain/license review and current-generation off-host recovery, authoritative OpenCloud/task synchronization, protected source admission. No Stable claim until those gates are satisfied.
