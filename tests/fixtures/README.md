# Rendered UI regression fixtures

These fixtures preserve original rendered pixels in the recognition regions used
by the tests. Pixels outside those regions are black. The fixtures contain no
complete village layouts, player-name HUDs, account pickers, or login data.

`manifest.json` lists each image's dimensions, retained rectangles (left, top,
right, bottom in pixels), and SHA-256 digest. Most fixtures retain the original
1920 × 1080 coordinate space so position assertions still exercise the real
recognition geometry; the siege fixture is already a cropped troop-card strip.

The images cover Home and Builder resource bars, enabled and disabled popup
controls, event reward and chest screens, gold-only wall controls, siege cards,
reinforcement stacks, a regular research confirmation, and startup loading
anchors. Tests alter these observed pixels to exercise missing
anchors, occlusion, dimming, wrong currencies, unavailable prices, and multiple
possible controls.

All fixture tests run from the checkout. Missing images fail the suite rather
than silently skipping regressions. Game graphics remain the property of their
respective owners and are included only as small functional test regions.
