# Editable Chromium capture

`interactive.py` is standalone. It uses synchronous Playwright with the same Python environment as Web Extract 2. Install with `python -m pip install -r requirements.txt` and `python -m playwright install chromium`. Commands below run from the directory containing the script. Use new output directory names on every run. No model or API key is required.

Use trusted public sites and non-sensitive demo data only. Live actions really execute on the origin. Do not enter credentials or record personal sessions. This tool is for local use, not a public URL processing service. Archives can contain sensitive URLs, headers, form text, response bodies, screenshots, and executable code. Password-field filtering and stripping Set-Cookie are not comprehensive redaction. Only open trusted captures and edit files.

## No action input

```sh
python interactive.py capture www.python.org python-site
python interactive.py replay python-site python-preview --open
```

By default a base capture scans up to 50 viewport steps for lazy assets, returns to the top, then saves the base view. Use `--no-scroll` for the untouched initial viewport. For action captures the scan is opt-in via `--scroll`. The replay runs the same scan if enabled. Motion is left enabled. Close the replay tab to finish an interactive session.

## Playwright callback

```python
from interactive import capture, replay

def search(page):
    page.locator("#searchInput").press_sequentially("Astrophysics", delay=80)
    page.locator(".suggestion-link").first.wait_for()

capture("www.wikipedia.org", "wiki", search)
replay("wiki", "take-1", video=True, cursor=True,
       inspect=lambda page: print(page.locator(".suggestion-link").count()))
```

The callback runs once on the live page. A main-document listener records user-like clicks, moves, text input, selection, common navigation keys, and scrolling with relative timing. Consecutive single-character insertions become one editable typing step. The callback itself is never executed offline. Arbitrary Python, direct DOM writes, programmatic navigation, conditional waits and frame interactions cannot be reconstructed from user events. Prefer explicit steps for repeatable workflows. The optional `inspect(page)` hook receives the offline page after playback for assertions or further local interaction.

## Editable steps

Pass a list instead of a function or supply a JSON array with `--actions path.json` on either command. On capture the script executes that exact list and saves it. On replay the supplied list replaces the recorded timeline. An empty list skips all recorded actions.

```json
[
  {"action":"type","selector":"#searchInput","value":"Astrophysics","delay_ms":80},
  {"action":"visible","selector":".suggestion-link >> nth=0"},
  {"action":"wait","ms":1200}
]
```

- Target a unique Playwright selector for click, hover, fill, type, select, press, visible and optionally scroll. Use `value` for fill, type and select, and `key` for press or keyboard-only key. Type clears the target first.
- Move takes viewport x, y and optional steps. Down and up press or release the primary mouse button. Scroll takes y and optionally x. Use multiple positions for animated scrolling.
- Wait takes ms. Goto takes an absolute url. Each step accepts before_ms. Speed scales delays and move interpolation, leaving website animation clocks unchanged.
- Replay can start from the same unmodified archive as often as needed. For example, `python interactive.py replay wiki take-2 --speed 1.5 --video --cursor --component '#search-form'`. Video captures the replay session including initial loading and any auto-scroll. Cursor adds a visible pointer. Component exports the selected element's current markup, root computed styles, bounds and a preview. Its HTML depends on the page's styles, assets and scripts.

## Files and edits

- `archive.json` indexes each response's numeric id, URL, method, range, body hash, resource type, headers, status and content blob under `assets/`. Use the MIME type to identify raw files. Repeated matching requests play in request-start order and reuse the last response after exhaustion.
- `actions.json` and `edits.json` are editable defaults. Use separate files to keep originals unchanged. The Python arguments `actions=` and `edits=` take parsed data.
- `base.json` and optional `final.json` contain rendered node selectors, text snippets, geometry, image sources and selected computed styles. Matching PNGs show the viewport.
- `capture.json` and `replay.json` record available diagnostics. Check errors, failed or pending requests, unloaded media, missed requests, and unmatched edits. Completion means the timeline finished, not that every visual detail or behavior matched.

Example edits for a demo app where the answer POST has response ID 2:

```json
{
  "elements": {
    "h1": {"text":"New headline"},
    "#notice": {"hide":true},
    "#send": {"style":{"background-color":"#4338ca"}}
  },
  "responses": {
    "2": {"match_any_body":true, "json":{"reply":"Here is a different answer."}}
  }
}
```

Element keys are CSS selectors. Text replaces child content, so target leaf elements. Use src for an archived URL or data URL. Styles take string values and CSS property names. Rules are applied again when the DOM changes. Overlapping or conflicting rules can interfere with application rendering. Response overrides can provide json, text, or a file path relative to the working directory, with optional content_type. Use file to substitute images, scripts, fonts or CSS. Request matching includes the entire URL. For a changed prompt in a POST body, match_any_body allows one fallback per method, URL and range after exact matches. A new search query in a URL requires its own capture or a specifically implemented mock. No live API is consulted during replay.

## Limits

This is a recording of one browser path, not an independent backend or a generated React project. Only completed HTTP responses can be stored. WebSockets, infinite event streams, service workers, login state, cache-dependent flows, redirects during interactions, media range variants, browser permissions, multiple tabs, frames, shadow roots and nondeterministic requests can limit fidelity. Offline routing blocks unrecorded HTTP requests and closes WebSockets. The application still executes its own scripts. A browser context is not a security sandbox for hostile archives.

Run `python -m unittest -v test_interactive` to test against a temporary loopback HTTP server that shuts down before each replay.
