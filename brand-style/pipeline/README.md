# Portable section library

Open [the section editor](../output/shared/library.html) in a current Chromium browser. Select a site and region. The FAQ opens first. Expand a row to change its values. Download HTML exports a standalone document including edits. Changing sections or resetting discards unsaved edits. Artwork and app-generated strings require separate review even after replacing the editable text.

## Edit external sources

In each numbered section, edit values.json for text, links and repeated items, palette.css for color variables and structure.html for the HTML and repeated markup. runtime.html.gz holds the captured styles, media, scripts, renderer and application bootstrap. Leave it intact. The neutral FAQ starter is a separate example.

Run these from brand-style. The first command rebuilds one portable file, and the second rebuilds all extracted sections. Both commands use only Python's standard library.

```sh
python3 pipeline/variables.py output/shared/chat2l.com/chunks/07
python3 pipeline/variables.py
```

Open the regenerated index.html offline. For a live preview, run `python3 pipeline/variables.py --serve 8765` and open [the local section list](http://127.0.0.1:8765/). Refresh after editing. The server reads the three files on every request. It serves only the chosen section routes. Stop it with Ctrl+C.

To refresh both the portable files and editor from the three local captures, run the following command with the project environment. This step does not fetch websites.

```sh
python3 pipeline/run.py --stage build https://chat2l.com https://filterfinch.com https://bettercampus.com
```

Keep each list name and matching row keys. Append a row by copying an existing object, updating its strings, and removing duplicate nonempty IDs. Retain the variant number where present. Arrays can use odd or even lengths. Native components may require their initial hierarchy and retain original values for hydration. Edit values rather than changing the structure of those components. The reference markup and data are separate from that bootstrap.

Re-extracting with all or chunks regenerates source files. Back up edits first. Use build for local edits. The editor's Download HTML button saves its current preview, without writing back to the source files.

Run `python3 pipeline/test_sources.py` to check round trips and try edits on temporary FAQ copies.

## Run

From brand-style, install requirements.txt and Chromium for Playwright. Use a disposable browser and only trusted public sources. Exported application code runs locally. The browser comparison clicks visible switches, menu buttons, and disclosures on the public homepage.

```sh
python3 -m pip install -r requirements.txt
python3 -m playwright install chromium
python3 pipeline/run.py https://chat2l.com https://filterfinch.com https://bettercampus.com
python3 pipeline/test_library.py
```

The same CLI accepts --stage capture, chunks, verify or library. Archive edited exports before regenerating. Paths are keyed by hostname. This version targets homepages with semantic structure and an initial server-rendered document. Cloudflare credentials are unnecessary for this path.

## Architecture and limits

- sections.py selects regions from the rendered DOM, skipping empty fixed overlays and descending through wrappers. variables.py binds named fields, detects repeated siblings and renders loops. The CSS palette covers hex values in stylesheet declarations. Images, inline styles, other color formats and application logic can retain constants.
- The FAQ uses native details elements. The helpers in sections.py measure and replay direct JavaScript height and opacity animations if a native CSS transition alone would lose them.
- The native hydration path in sections.py targets the captured Next.js server component format. It selects a region before hydration. Interactive application exports still include framework code and may contain unrelated strings in shared payloads. React can replace local edits on re-render. Duplicating a card does not invent new application state.
- A controller in sections.py adapts the two linked feed demos on FilterFinch. Arbitrary new site scripts may require additional adapters. Same-origin assets and supported inline sprites are captured. Server searches, authentication, destinations elsewhere on the site, third-party services and external media are outside the offline guarantee.
- The test reports compare selected layout and style properties, headings, hover, disclosures and supported local control states. They do not prove all interactions or all viewport sizes. 390px is a narrow Chromium viewport, not a physical phone. Normal motion is used throughout.


## Four stages

Run `python3 pipeline/run.py https://knowt.com/` from brand-style. A single URL writes its editor inside the hostname folder. Multiple URLs rebuild the shared editor. The command exits with a review message when checks differ. Inspect both widths even if only one appears in the exit message.

1. `capture.py` opens Chromium, scrolls the page at two widths and embeds available resources into page.html. For layouts without a main element, rendered.html also preserves sections as they appear in view. tracks.json contains bounded samples of changing SVG and style attributes. Original page JavaScript and recorded playback have different capabilities.
2. `sections.py` discovers DOM roots during capture and isolates the markup, styles and supported behavior for each export. A static export does not inherit arbitrary application handlers. Recorded tracks replay a short interval on a loop. A changing subtree can fall back to a visible snapshot. Check remote video and slow state changes manually.
3. `variables.py` separates editable values, palette and repeated structures. Rebuild with the standard library. The other stages use Playwright.
4. `verify.py` compares the live page and offline exports at 390 and 1512 CSS pixels. See reference-WIDTH.json and chunks/test-WIDTH.json. It checks styles, sizes, images, sampled motion, playback, hover and supported controls. Brief samples can miss slow activity. A moving link under the pointer can differ between runs. Empty references and unverified hovers need review. The live page can change between capture and verification.

The four stages run locally without model calls. The older top-level sections.py is a separate FilterFinch experiment. Run the pipeline directory's run.py for general extraction.

## Editing grouped text

Inline links and emphasis inside a sentence share one plain-text field. The original captured markup is used when that field is unchanged. Replacing it removes the inline formatting. Independent controls and navigation destinations retain separate fields. Run `python3 pipeline/test_copy.py` to check this behavior offline.

When repeated rows share a skeleton, the renderer applies saved per-position attributes such as generated IDs, initial state and responsive classes from the runtime. Reordering copy does not move those positional styles. Replacing a row can drop original inline formatting. Different DOM layouts still use separate variants.

## Whole-page media check

Run `python3 pipeline/run.py --stage whole https://example.com/` to produce page.html and media.json without identifying or exporting sections. Test page.html with the browser offline. Capture observes media requests at two widths, loads deferred image sources, and embeds a URL lookup for later JavaScript assignments. Standard MP4, QuickTime and WebM clips are remuxed as video only using imageio-ffmpeg. The manifest lists saved resources and unresolved observed media. A clean manifest cannot establish that every interaction or scroll path was exercised. Live streams, custom fetch loaders and protected content are outside the replay guarantee.
