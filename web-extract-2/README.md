# On-demand design check

Install Python 3.12 and run these commands from the extracted directory.

    python -m pip install -r requirements.txt
    python -m playwright install chromium
    python -B evaluate.py vite.dev

Provide a hostname or a complete public HTTP(S) URL. The command fetches the page, holds captured responses in memory, opens a separate offline Chromium context, measures both designs and prints a JSON report. No site archive, screenshots or measurements are written by default. Playwright uses temporary browser profiles. This is not a secure deletion guarantee. Memory scales with loaded assets, including video. Use only trusted public pages, never private data or arbitrary user-submitted URLs on a server.

    python -B evaluate.py https://vite.dev/ --design
    python -B evaluate.py vite.dev --preview screenshots

--design adds the live element measurements to stdout, suitable for a downstream consumer. --preview explicitly writes pairs of PNGs to a new folder. The first screenshot precedes the scroll scan. The following screenshots are overlapping viewport samples. Preview capture may affect timing.

    from evaluate import evaluate
    result = evaluate("vite.dev", include_design=True)
    elements = result["live_design"]["nodes"]

Exit codes are 0 for PASS, 1 for FAIL or a command error, 2 for REVIEW or incorrect usage. Check that stdout contains a JSON verdict. The design comparison ignores recognized overlays and motion phases. It checks rendered font names, styles, geometry and media on the main document. Missing evidence triggers review. Matching elements do not establish working navigation or identical canvas artwork. It visits one URL per call. The 1440 × 900 viewport, limited scrolling, browser environment and loading conditions affect coverage.

Use --options with comma-separated settings. Defaults are hydrate,video,behavior for readiness and direct MP4 capture. Other settings include wall for native timing, finish for finite transitions, and prefetch for suppressing speculative script and stylesheet requests. No saved site configuration is required. A system chromium executable is preferred. Set CHROMIUM to override it.

Run python -B -m unittest test_design for the comparison checks. Set VIDEO_FIXTURE to a local silent MP4 of at least two seconds to include the optional video test.

## Behavior diagnostics and motion

Hover probes, canvas color averages and missing script, stylesheet or font requests are enabled by default. Findings in behavior.findings never change the design verdict. Omit them with --options hydrate,video or benchmark.py --no-behavior. Playback rate is part of the design comparison, alongside animation duration, easing and keyframes. A real rate change still fails even when supplemental diagnostics are off.

Coverage notes record shadow trees and uninspectable canvases reported at matching paths on both sides. A one-sided gap, unresolved font evidence or missing media can still trigger REVIEW. A PASS applies only to the measured content. A one-sided JS movement observation alone is diagnostic.

When only a generated Chromium font prefix changes, matching nonempty sets of captured and replayed font file hashes allow the same suffix to pass. This is page-level evidence, not proof of the face used for each glyph. Inconclusive generated names trigger review.

- After measuring each page, hover up to six distinct, visible, labeled links or controls in the first viewport. Compare changed computed properties on each control and up to seven descendants after 350 ms of browser time plus the evaluator's settling wait. Hover comparison accepts up to 0.01 opacity or alpha difference and two RGB levels per channel, and uses the existing transform tolerance. The pointer leaves between samples. Hover can cause site requests, including prefetches. No clicks, typing or form submissions are scripted. Empty hover results mean no change observed in this sample. Popups and animations have already been normalized here.
- Compare Web Animations API playback rates and video playback rates. The original design comparator already checks keyframe fingerprints and timing metadata. A matching rate alone cannot demonstrate that playback works.
- For moving canvases, average sampled alpha and alpha-weighted RGB channels across frames. A gap above 45 on a 0–255 channel is recorded as a diagnostic. This heuristic tolerates many changes of phase but can miss different artwork with the same average or flag legitimate scene changes.
- Report offline script, stylesheet and font requests without a recorded response. Some may be speculative. Other network misses remain in the network counters.

Run the 36-homepage benchmark from this directory with:

    python -B benchmark.py /path/to/new-results-directory

Four concurrent workers use a 160-second per-site process timeout. This benchmark explicitly writes a JSON report per site and results.csv. ERROR means no usable verdict. The baseline and extended columns should always agree. This is a within-run comparison, not a second run of a historical executable. A pass covers the sampled page and controls only. It does not certify scrolling trajectories, all animation frames, menus, click behavior, mobile layouts or a user's logged-in browser state.

## Rendered layout verification

The JSON diagnostics array retains nonblocking differences. A changed margin is nonblocking only when the element and every measured descendant have the same recorded rectangles on both sides. A missing or moved descendant prevents that exception. This is scoped to the measured viewport and does not imply identical responsive behavior. Other placement and styling checks remain active.

Positive opacity values within 0.01 and positive SVG stroke widths within 0.01 CSS px are treated as negligible interpolation differences. This tolerance also applies to static values in those ranges. It never excuses a transition to zero. Font identity, radius, content and media checks still apply. A difference in animation phase can still be flagged when a script changes properties outside the normalized animation checks.

To repeat the 36-site comparison with screenshots and longer navigation limits, use a new directory:

    python -B benchmark.py results-with-previews --preview --navigation 150 --timeout 340 --workers 5 --native www.microsoft.com www.netlify.com

The --native list selects wall-clock timing for sites that stall under clock control. The navigation and process limits above are in seconds. Preview captures affect timing. Each completed preview report includes live and offline scroll offsets and the measured rectangles of differing elements. Screenshots are taken during scrolling, before final design measurement and hover tests. Layout can change between those steps. The regular on-demand evaluator stores no screenshots unless --preview is requested.

A fingerprint present on only one side of a media or CSS asset comparison triggers REVIEW when no blocking differences remain. Two available fingerprints that disagree still count as a difference. Missing elements, changed sources, and live-loaded assets that fail to load offline are still blocking.

Motion sampling also runs before the final measurement while transforms and opacity are visible. Only samples at unchanged scroll offsets are compared for this purpose. The existing transform freeze can now recognize motion seen earlier in the visit. Opacity differences are diagnostic when both renders exhibited opacity changes. Static differences remain blocking. A sample is not a timeline, and effects that only run between samples can still be missed.

A style observer also tracks changes to inline opacity or --opacity between samples. A fade must vary on both sides for frame opacity to be ignored. A transparent frame can still be measured if the fade was observed. This does not certify identical motion trajectories.

For transforms, the inspector records original rectangles before freezing moving elements. If only one side showed movement, the comparator restores the measured positions for that subtree to avoid comparing a frozen frame with an untouched one. This does not resolve every changing carousel slide, dynamically replaced component or media loading state.
