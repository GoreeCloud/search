# Search visual correction candidate — December 4, 2026

Disposition: original screen rejected by founder; corrected candidate awaiting owner visual approval. Not a Stable/VFS pass.

The actual previous screen exhibited an oversized generic slogan, repeated outlined utility controls, raw visible filter form, weak hierarchy and unproductive vertical space. The correction is a continuous neutral search workspace, compact identity, a single primary search field, flat scope tabs, integrated Advanced/Filters disclosure, visible explicit external-search consent, compact utility glyphs, and flat result lists rather than repeated cards. Mobile utilities use original GC UI glyphs while retaining accessible names and targets. Dialogs retain their functional security and interaction purpose.

Existing published GC UI 1.0.0 token file is byte-identical to gc-ui 31513cd3fd72c760b4540cd864fd0e0d87446d95. Inline search, sun, settings and help glyphs are copied from that revision's src/icons.js. The original review used the prior Search identity. A subsequent owner rejection of that mark prompted the Focus Lens candidate from central brand-assets PR #53, pinned to fc3d6929de1da31b17cc51e924cfe76c37505470. The original identity remains preserved centrally until approval. No new palette or font; no production keys, new access, automatic search or API changes. Source corrections stay within the visual stabilization scope.

## Actual Chromium renders (synthetic loopback fixture)

- [Light desktop, 1440 × 900](home-light-desktop.png)
- [Dark desktop, 1440 × 900](home-dark-desktop.png)
- [Light mobile, 390 × 844](home-light-mobile.png)
- [Expanded filters, desktop](filters-desktop.png)
- [Results desktop](results-light-desktop.png)
- [Results mobile](results-light-mobile.png)
- [Settings mobile](settings-mobile.png)
- [Result options mobile](result-options-mobile.png)
- [Dark results desktop](results-dark-desktop.png)
- [Narrow results, 320 × 568](results-light-narrow.png)

These are real application screenshots, not generated concepts. The first render review revealed excessive mobile toolbar wrapping, empty results divider, weak dark placeholder contrast and cramped result filtering; corrected and recaptured. All seventeen captured states and viewports had no horizontal overflow. Existing browser smoke at 320 CSS px, consent behavior, five named dialogs, keyboard shortcuts and contrast checks passed, with an additional keyboard-operated filter disclosure check. Full manual screen-reader, native phone and owner-approved reference fidelity remain unqualified. No claim of complete visual acceptance. A second visual correction uses a 20-result synthetic fixture with longer titles and snippets. Results appear before the optional source/filter/sort/layout controls; native Result options disclosure is keyboard-operable. Desktop actions align beside result content. Compact header and a deliberate three-column scope layout at 320 CSS pixels avoid cramped labels. Final actual narrow capture reviewed. Owner-approved VFS reference, independent review and physical-device checks remain required.

## Reproduction

From the reviewed Search source, run PYTHONPATH=. python3 -B -u tests/browser_fixture.py in a terminal. Open the printed loopback port in Chrome. Only synthetic fixture results and a disposable key are used. Stop with Ctrl+C. Do not use live credentials or private queries. Browser suite: CHROME_FLATPAK=1 node tests/browser-smoke.mjs.

## Secondary surfaces, third correction

All five dialogs use consistent flat sections, restrained primary actions and concise truthful privacy copy. Saved links retain explicit import/export and temporary collection behavior; fixed narrow Remove button wrapping. Metadata-only media gallery uses compact inspection affordances rather than empty thumbnail panels; no remote media fetch, fake playback or new network permissions. Corrected the dark Open original action's foreground/background contrast and added browser assertions in both appearances (4.5:1 minimum). Reduced metadata row spacing at 320 CSS pixels, retaining scrollable dialog content and all actions. Capture/recapture was performed in Chromium with synthetic data; browser suite and 66 Python tests passed. Earlier and current render evidence do not constitute founder-approved references or VFS acceptance.

- [access-narrow](access-narrow.png)
- [shortcuts-narrow](shortcuts-narrow.png)
- [saved-empty-mobile](saved-empty-mobile.png)
- [saved-populated-mobile](saved-populated-mobile.png)
- [video-gallery-mobile](video-gallery-mobile.png)
- [video-detail-narrow](video-detail-narrow.png)
- [video-detail-dark-desktop](video-detail-dark-desktop.png)

## Identity correction

The previous overlapping diamond/lens was rejected by the founder. The private review build now uses the Focus Lens candidate with existing navy and light brand colors, one clear lens and handle, and unchanged wordmark typography. Three exact candidate vectors are distributed in web/brand; the monochrome source is retained in the central candidate folder. Current captures use the proposed mark, not a new approved identity.

Focus Lens validation: existing pinned sharp renderer produced 16, 32, 48, 64, 128, 192, 256 and 512 px images with retained high-contrast foreground; measured solid foreground/background contrast 16.05:1. All 17 synthetic Chromium states recaptured. Browser regression and 66 Python tests passed. Active USB phone preview returned favicon bytes identical to the proposed source. These are rendering and technical checks, not founder approval.

## Founder approval and test distinction — December 4

Founder explicitly approved the displayed Focus Lens icon and reported the mobile interface looks better. Brand master PR #53 merged at c4744e5bf7dfcb41289a8752a1667f40b05107ba; all three shipped SVGs match. This is not complete application visual or release approval. Previous 17 captures remain exact evidence of the visual candidate before the test-only label. The local browser fixture now explicitly identifies sample results; it cannot perform actual web search. Actual private staging separately returned 20 results (web partial, library OK) for the approved public synthetic query. No new credentials, ingress, live provider or production permission changes.
