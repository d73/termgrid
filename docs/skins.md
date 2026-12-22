# Desktop skins

Open Settings → Appearance → Theme packs (or Browse themes). Under **Look & Feel**,
choose Graphite, Linen, Lagoon, Blueprint or Iris. Each preset applies immediately
and uses its own colors in day and night modes. Choose **Default** to clear the
selection while keeping saved files.

Under **Your Themes**, click **Select** to apply a saved theme. The browser remembers
your choice. Click **×** and confirm to remove a theme from the local folder.
Removing the active theme returns to Default.

TermGrid supplies the active pack to embedded chat. Standalone aiChat keeps
its own selection. The host and chat validate the CSS independently. Terminal
colors can change, but the user's terminal font and cell size stay unchanged.

## Background images

Choose **Edit Current Theme** to open the current CSS in a DTU workspace tab.
Switch tabs to keep working without discarding your draft. Standalone aiChat
and Team Builder open the same editor in a full-window dialog.

Choose a sample screen and background panel. Click Choose image or drop
a PNG, JPEG, GIF or WebP file into the editor. The selected panel determines
where the image appears. Fill crops to cover, Fit shows the full picture,
Stretch matches the panel dimensions, and Tile repeats the image.
Adjust opacity and blur separately for each panel. Remove image restores
the underlying theme. The image stays local and is embedded in exported CSS.

Choose **Save CSS As ...** and enter a new name. The copy appears in **Your Themes**
and the original stays active. Use **Open CSS** to edit an external file.
Enter an existing user theme name and confirm to replace it. Replacing the active theme updates it immediately.
The complete file, including encoded images, must fit in 10 MiB.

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
