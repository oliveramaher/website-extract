"""Measure live design and compare it with the corresponding replay."""

import json
import re
from collections import Counter
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError

PROBE = Path(__file__).with_name("inspect.js").read_text()
MARK = "data-replay-font-probe"


def rendered_fonts(page, doc):
    session = page.context.new_cdp_session(page)
    paths = doc.pop("fontPaths")
    try:
        session.send("DOM.enable")
        session.send("CSS.enable")
        root = session.send("DOM.getDocument")["root"]["nodeId"]
        ids = session.send(
            "DOM.querySelectorAll", {"nodeId": root, "selector": f"[{MARK}]"}
        )["nodeIds"]
        if len(ids) != len(paths):
            doc["warnings"].append("Text nodes changed while reading fonts")
        for node_id in ids:
            try:
                attrs = session.send("DOM.getAttributes", {"nodeId": node_id})[
                    "attributes"
                ]
                path = paths[int(attrs[attrs.index(MARK) + 1])]
                info = session.send("CSS.getPlatformFontsForNode", {"nodeId": node_id})[
                    "fonts"
                ]
                used = sorted(
                    {
                        f["postScriptName"] or f["familyName"]
                        for f in info
                        if f["glyphCount"]
                    }
                )
                if used:
                    doc["nodes"][path]["renderedFonts"] = used
                elif doc["nodes"][path].get("text") and doc["nodes"][path][
                    "tag"
                ] not in ("svg", "text", "tspan"):
                    doc["warnings"].append(path + " font undetermined")
            except (PlaywrightError, IndexError, KeyError, ValueError) as err:
                doc["warnings"].append(f"Font inspection failed: {str(err)[:90]}")
    finally:
        session.detach()
        page.evaluate(
            """()=>document.querySelectorAll('[data-replay-font-probe]').forEach(e=>e.removeAttribute('data-replay-font-probe'))"""
        )


def measure(page, *, advance=None, selectors=(), archive=None, extra=False):
    page.evaluate(PROBE, {"selectors": list(selectors), "extra": extra})
    for ms in (170, 270):
        (advance or page.wait_for_timeout)(ms)
        page.evaluate("()=>window.__designProbe.sample()")
    page.evaluate("()=>window.__designProbe.freeze()")
    doc = page.evaluate("()=>window.__designProbe.snapshot()")
    rendered_fonts(page, doc)
    if archive is not None:
        doc["fontFiles"] = sorted({v["blob"] for v in archive.values()
                                   if v.get("type") == "font" and 200 <= v["status"] < 300})
        urls = {}
        for k, v in archive.items():
            if k.startswith("GET ") and 200 <= v["status"] < 300:
                urls.setdefault(k.split(" ")[1], set()).add(v["blob"])
        for path, n in doc["nodes"].items():
            media = n.get("media", {})
            if media.get("src") in urls:
                media["hashes"] = sorted(urls[media["src"]])
            poster = media.get("poster")
            if poster in urls:
                media["posterHashes"] = sorted(urls[poster])
                if media.get("preload") == "none" and media.get("loaded") is False:
                    # A browser intentionally showing a poster provides no playback evidence.
                    doc.setdefault("posterOnly", []).append(path)
                    warning = path + " media not loaded"
                    if warning in doc["warnings"]:
                        doc["warnings"].remove(warning)
            for group in ("paint", "before", "after"):
                for prop in ("backgroundImage", "maskImage"):
                    value = n.get(group, {}).get(prop, "")
                    for url in re.findall(r'url\("([^"]+)"\)', value or ""):
                        if url in urls:
                            n.setdefault("resourceHashes", {})[url] = sorted(urls[url])
    return doc


def save(doc, path):
    Path(path).write_text(json.dumps(doc, indent=1, ensure_ascii=False))


def close(a, b, prop):
    if a == b:
        return True
    if prop == "transform" and isinstance(a, str) and isinstance(b, str):

        def translation(css):
            if css == "none":
                return (0, 0)
            m = re.fullmatch(r"matrix\(1, 0, 0, 1, ([-.0-9]+), ([-.0-9]+)\)", css)
            return tuple(map(float, m.groups())) if m else None

        u, v = translation(a), translation(b)
        if u and v:
            return all(abs(x - y) <= 2 for x, y in zip(u, v))
    if prop == "rect":
        return len(a) == len(b) and all(abs(x - y) <= 2 for x, y in zip(a, b))
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    # Only simple RGB colors and pixel lengths receive tolerances.
    rgb = r"rgba?\((\d+), (\d+), (\d+)(?:, ([.\d]+))?\)"
    x, y = re.fullmatch(rgb, a), re.fullmatch(rgb, b)
    if x and y:
        return x[4] == y[4] and all(abs(int(x[i]) - int(y[i])) <= 2 for i in (1, 2, 3))
    if re.fullmatch(r"-?[\d.]+px", a) and re.fullmatch(r"-?[\d.]+px", b):
        tol = 2 if prop.startswith(("margin", "padding")) or prop.endswith("Gap") else 0
        return abs(float(a[:-2]) - float(b[:-2])) <= tol
    return False


def classify_asset_evidence(differences, warnings, diagnostics):
    """Missing fingerprints leave identity unknown. Keep actual media changes blocking."""
    blocking = []
    for delta in differences:
        if (delta["category"] in ("media", "resourceHashes")
                and (delta["category"] == "resourceHashes" or delta["property"] in ("hashes", "posterHashes"))
                and (delta["original"] is None or delta["replay"] is None)):
            reason = "asset fingerprint unavailable"
            warnings.append(delta["element"] + " " + reason)
            diagnostics.append({**delta, "reason": reason})
        else:
            blocking.append(delta)
    return blocking


def compare(live, replay):
    nodes, other = live["nodes"], replay["nodes"]
    # Identical inspection limits are coverage notes. A one-sided gap still
    # requires review, as do missing assets and unresolved font identity.
    left, right = set(live["warnings"]), set(replay["warnings"])
    coverage = {w for w in left & right if w.endswith((" shadow tree", " canvas not inspectable"))}
    warnings = sorted((left | right) - coverage)
    differences = []
    diagnostics = []
    # Compare either two normalized boxes or two original boxes. Never mix them.
    nodes, other = nodes.copy(), other.copy()
    unilateral = {p for p in nodes.keys() & other.keys()
                  if bool(nodes[p].get("jsTransform")) != bool(other[p].get("jsTransform"))}
    for side in (nodes, other):
        for path, node in side.items():
            raw = node.get("rawBox")
            if raw and any(path == p or path.startswith(p + "/") for p in unilateral):
                side[path] = {**node, "rect": raw["rect"],
                              "paint": {**node["paint"], "transform": raw["transform"]}}
    # Mark changed subtrees once. A missing box is not evidence of equal layout.
    moved = set()
    for path in nodes.keys() | other.keys():
        rect = nodes.get(path, {}).get("rect")
        if not rect or rect != other.get(path, {}).get("rect"):
            while path and path not in moved:
                moved.add(path)
                path = path.rpartition("/")[0]

    # Chromium can generate a different PostScript prefix in each browser.
    same_fonts = bool(live.get("fontFiles")) and live["fontFiles"] == replay.get("fontFiles")

    def font_names(names):
        return sorted(re.sub(r"^font[0-9a-f]{16}(?=_|$)", "font", n) for n in names)

    def changed(path, group, prop, a, b):
        reason = None
        if group in ("jsTransform", "jsOpacity"):
            reason = "movement observed in only one sampling window"
        elif group == "paint" and prop == "opacity" and nodes[path].get("jsOpacity") and other[path].get("jsOpacity"):
            reason = "opacity varied in both renders"
        elif group == "renderedFonts" and a and b and font_names(a) == font_names(b):
            reason = "generated font identifiers differ"
            if not same_fonts:
                warnings.append("Generated font identifiers could not be verified against matching font files")
        elif group == "layout" and prop in ("marginLeft", "marginRight", "marginTop", "marginBottom") and path not in moved:
            reason = "unchanged element and descendant boxes"
        elif group in ("paint", "vector") and isinstance(a, str) and isinstance(b, str):
            if prop == "opacity" and all(re.fullmatch(r"[0-9]+(?:[.][0-9]+)?", v) for v in (a,b)):
                if min(float(a),float(b)) > 0 and abs(float(a)-float(b)) <= 0.010001:
                    reason = "opacity within 0.01"
            if prop == "strokeWidth" and all(re.fullmatch(r"[0-9]+(?:[.][0-9]+)?px", v) for v in (a,b)):
                if min(float(a[:-2]),float(b[:-2])) > 0 and abs(float(a[:-2])-float(b[:-2])) <= 0.010001:
                    reason = "stroke within 0.01px"
        (diagnostics if reason else differences).append(
            {
                **({"reason": reason} if reason else {}),
                "live_rect": nodes.get(path, {}).get("rect"),
                "offline_rect": other.get(path, {}).get("rect"),
                "element": path,
                "category": group,
                "property": prop,
                "original": a,
                "replay": b,
            }
        )

    for field in ("url", "viewport"):
        if live[field] != replay[field]:
            changed("document", "identity", field, live[field], replay[field])
    if not nodes or not any(
        x.get("text") or "media" in x or "vector" in x for x in nodes.values()
    ):
        warnings.append("Empty or insufficient reference")
    if re.search(
        r"^(just a moment|client challenge|access denied|403 forbidden)",
        live.get("title", ""),
        re.IGNORECASE,
    ):
        warnings.append("Possible access challenge")
    for path in sorted(nodes.keys() | other.keys()):
        if path not in nodes or path not in other:
            changed(path, "structure", "presence", path in nodes, path in other)
            continue
        x, y = nodes[path], other[path]
        for field in sorted(x.keys() | y.keys()):
            if field in ("canvases", "rawBox"):
                continue  # Supplemental checks in behavior.extend
            a, b = x.get(field), y.get(field)
            if a == b:
                continue
            # A reference image which never loaded is inconclusive. The reverse is a failure.
            if (
                field == "media"
                and a
                and b
                and a.get("loaded") is False
                and b.get("loaded") is True
            ):
                a = {
                    k: v for k, v in a.items() if k not in ("loaded", "size", "hashes")
                }
                b = {
                    k: v for k, v in b.items() if k not in ("loaded", "size", "hashes")
                }
            if (
                field == "canvas"
                and a
                and b
                and (
                    a.get("signature") in ("blank", "unreadable")
                    or (
                        b.get("signature") == "moving"
                        and a.get("signature") != "moving"
                    )
                )
            ):
                warnings.append(
                    path + " insufficient live canvas frames to compare motion"
                )
                a, b = ({"size": v.get("size")} for v in (a, b))
            if isinstance(a, dict) and isinstance(b, dict):
                for k in sorted(a.keys() | b.keys()):
                    if not close(a.get(k), b.get(k), k):
                        changed(path, field, k, a.get(k), b.get(k))
            elif not close(a, b, field):
                changed(path, field, field, a, b)
    differences = classify_asset_evidence(differences, warnings, diagnostics)
    warnings = sorted(set(warnings))
    total = len(nodes.keys() | other.keys())
    bad = len({x["element"] for x in differences if x["element"] != "document"})
    return {
        "verdict": "FAIL" if differences else "REVIEW" if warnings else "PASS",
        "elements": total,
        "changed_elements": bad,
        "matching_element_pct": round(100 * (total - bad) / total, 4)
        if total
        else None,
        "categories": dict(Counter(x["category"] for x in differences)),
        "ignored_popups": [x["removed"] for x in (live, replay)],
        "motion": [len(x["motion"]) for x in (live, replay)],
        "poster_only": [len(x.get("posterOnly", [])) for x in (live, replay)],
        "warnings": warnings,
        "coverage_notes": sorted(coverage),
        "differences": differences,
        "diagnostics": diagnostics,
    }


def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Check two rendered design snapshots. Exit 0 PASS, 1 FAIL, 2 REVIEW."
    )
    parser.add_argument("live", type=Path)
    parser.add_argument("offline", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = compare(
        json.loads(args.live.read_text()), json.loads(args.offline.read_text())
    )
    if args.output:
        save(result, args.output)
    print(json.dumps(result, indent=2))
    return {"PASS": 0, "FAIL": 1, "REVIEW": 2}[result["verdict"]]


if __name__ == "__main__":
    raise SystemExit(main())
