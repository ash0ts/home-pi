# Home Pi illustrated guide

**[Open the guide](index.html)** · **[Read or print the PDF](household.pdf)**

**Setting up a Pi for the first time?** Start with [the phone setup](../phone-setup.md)
or [the installation guide](../setup.md). These illustrations cover everyday
household tasks. For phone reading and projector playback, use the
[personal Library guide](../../modules/anime/README.md#one-bookmark).

On GitHub, open the PDF or download `index.html` and open it in a browser.
The guide works offline, even when the Pi is down. All readings, names,
screens and outcomes are examples. Nothing connects to your devices.

Choose a topic, then switch between the two views to see what changes.
Tap or click any drawing (or use **Enlarge**) to open it at the detail to inspect. Pan to see the
rest. On a keyboard, **Skip to the current task** moves focus to the heading
without changing the view. Use the left and right arrows to step through
views. Inside the enlarged drawing, the arrow keys pan and Escape returns
to **Enlarge**.
Without JavaScript, both views appear together. Each printed page covers one task.

For quick help, save the PDF to your phone's local storage and open page 7
with Wi-Fi and mobile data off. The [standard Homer card](../household.md#put-everyday-actions-first)
can offer the PDF for download while the Pi is available.

![A hand taps the Home Assistant lamp control while the switch remains accessible.](art/lamp-1.svg)

## Pick a task

The links below open individual drawings. Each pair uses the same example.

| Task | First view | Second view |
| --- | --- | --- |
| Your home network | [Find the Pi](art/home-1.svg) | [Try filtering on one phone](art/home-2.svg) |
| Home from anywhere | [Open Home](art/access-1.svg) | [Check an owner-only link](art/access-2.svg) |
| Guest Wi-Fi | [Match the name](art/guests-1.svg) | [Check isolation](art/guests-2.svg) |
| Bedside light | [Tap once](art/lamp-1.svg) | [Look at the lamp](art/lamp-2.svg) |
| Water sensor | [Find the sensor](art/leak-1.svg) | [Read a wet notice](art/leak-2.svg) |
| Household handbook | [File a manual](art/files-1.svg) | [Open it offline](art/files-2.svg) |
| Sites won’t open | [Compare devices](art/dns-1.svg) | [Restore the saved setting](art/dns-2.svg) |
| Missing check-ins | [Check-ins arrive](art/watch-1.svg) | [The receiver raises an alert](art/watch-2.svg) |
| Lost phone | [Identify the phone](art/lost-1.svg) | [Keep the Pi connected](art/lost-2.svg) |
| Space and backups | [Within limits](art/check-1.svg) | [Low space and a late backup](art/check-2.svg) |
| Restore a file | [Find the full backup](art/backup-1.svg) | [Inspect a separate copy](art/backup-2.svg) |
| Optional apps | [Add Reading](art/extend-1.svg) | [Keep its files after removal](art/extend-2.svg) |

## For the owner

Open **Technical notes** below any drawing for the related settings, commands
and implementation files. Leave the notes open as you change topics. Source
links work inside the checkout. The rest of the guide travels as a single HTML file.

Try the [maintenance example](index.html#check). In **Technical notes**, move
the sliders, then uncheck service coverage. Exactly 20% free and 36 hours old
meet those two limits. An incomplete backup still needs attention. These
controls change only the sample verdict. They cannot establish recovery.

## Edit and rebuild

- Each [numbered JSON file](figures) describes one topic. Keep its ID stable
  so bookmarks keep working. For example, `#lamp` opens the first view and
  `#lamp-2` opens the second. Edit the steps, captions and technical notes
  together. Link to the canonical implementation relative to this directory.
- Edit the two [SVG drawings](art) at 1200 × 675. Keep the object in place,
  label the change in words and update the title and description. Use anonymous
  examples. Never put a real Wi-Fi code, URL with a token or home address here.
  For each state, set `detail` to the point `[x, y]` in the drawing that
  **Enlarge** should center on small screens. Keep the action legible in
  the caption even when the drawing is small.
- [The reader](manual.html.in), [styles](guide.css) and [controls](guide.js)
  are separate from the drawings. If the disk or backup rules change, update
  the two maintenance drawings, the example verdict, [notes](figures/10-check.json)
  and [boundary checks](print.cjs) together.

Run from the checkout root with Python 3.11+ and the
`teenage-engineering-visualizations` skill (built with version 1.1.0).
The builder uses its renderer, tokens, IBM Plex fonts and validators.
Use `--skill PATH` if the skill is outside `~/.codex/skills`.

```sh
python3 -B docs/guide/build.py
python3 -B docs/guide/build.py --pdf
python3 -B docs/guide/build.py --check
```

The first command rebuilds the HTML with structural checks. The second
also runs the skill’s browser checks, tests the reader, exports the PDF
and records the source and export hashes in [exports.json](exports.json).
It uses the skill’s Node and Playwright dependencies, local Chromium and
temporary loopback previews. No authoring tools are needed on the Pi.
The last command is the read-only CI check. It uses only Python's standard
library to check drawing pairs, source links and hashes against the last
full build. It cannot judge what the drawings teach. Review both exports,
including keyboard use, a narrow phone view and page breaks. If you reorder
topics, keep the Wi-Fi help page in the [Homer example](../household/homer.example.yml)
and [household instructions](../household.md) in sync.
Keep the generated HTML, PDF and hashes with the sources. The embedded fonts’
SIL Open Font License notices are in the HTML.
