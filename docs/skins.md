# Desktop skins

Open Settings → Appearance → Theme packs (or Browse themes). Select Graphite, Linen,
Lagoon, Blueprint or Iris for a live preview. Choose Skin and Palette separately
to mix them. Apply saves the choice in this browser. Cancel or close the preview
to return to the saved appearance. Restore default clears the selection and
keeps installed files. The saved appearance list also switches to older CSS packs.

Export CSS downloads the two selected components in one portable file. Use
Preview CSS and Install to keep multiple combinations under different filenames
in the local theme folder. Older versions of DTU cannot read the new skin properties.
The five presets are built in and work without importing files. A preset uses its
own colors in both day and night modes.

TermGrid supplies the active pack to embedded chat. Standalone aiChat keeps
its own selection. The host and chat validate the CSS independently. Terminal
colors can change, but the user's terminal font and cell size stay unchanged.

## Background images

Choose Open Theme Editor from Theme packs. In DTU it opens a workspace tab.
Switch tabs to keep working without discarding your draft. Standalone aiChat
and Team Builder open the same editor in a full-window dialog.

Choose a sample screen and background panel. Click Choose image or drop
a PNG, JPEG, GIF or WebP file into the editor. The selected panel determines
where the image appears. Fill crops to cover, Fit shows the full picture,
Stretch matches the panel dimensions, and Tile repeats the image.
Adjust opacity and blur separately for each panel. Remove image restores
the underlying theme. The image stays local and is embedded in exported CSS.

Use Save CSS before closing the editor. Reopen the file with Open CSS to
edit the original images, or use Preview CSS and Install in Theme packs to
apply it. The complete file, including encoded images, must fit in 10 MiB.
Default, Aurora and Midnight Lake are examples in the editor's theme menu.

## Authoring

Edit an exported file in the offline theme editor. The skin section is separate
from the palette. The following values are in addition to the original color,
gradient and embedded image properties.

| Target | Properties and allowed values |
| --- | --- |
| `.ui-theme` | `--ui-corner` 0–12px, `--ui-panel` 0–20px, `--ui-sans` font, `--ui-shadow` and `--ui-lift` shadow |
| `.ui-heading`, `.msg-text` | `font-family` font |
| `.ui-field`, `.ui-pill` | `border-radius` 0–20px |
| `.chat-bubble`, `.message.self .chat-bubble`, `.job-card` | `border-radius` 0–20px, `padding` 4–14px, `border-width` 0–2px, `box-shadow` shadow |

Use whole pixels including the px suffix. Font choices are workspace, system,
serif and mono. Shadow choices are none, soft and raised. DTU resolves these
names to local fonts and fixed effects. Avoid position, display, external URLs,
arbitrary selectors and scripts. They are rejected by the compiler.

Edit the catalogue in TermGrid/static/design/theme-packs.js. Run
`node scripts/sync-design.cjs` from TermGrid to regenerate the offline editors
and the aiChat runtime. Test with `python -m tests.browser_theme_roles`
using Playwright and Chromium.
