"""Run a bounded public homepage sample, optionally retaining screenshot pairs."""
import argparse
import os
import csv
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SITES = """vite.dev www.python.org linear.app www.chat2l.com
www.wikipedia.org bettercampus.com suppio.ai react.dev
vuejs.org astro.build svelte.dev deno.com
rust-lang.org go.dev www.ruby-lang.org www.djangoproject.com
www.postgresql.org www.sqlite.org www.debian.org www.apache.org
www.w3.org www.wikimedia.org www.typescriptlang.org developer.mozilla.org
getbootstrap.com tailwindcss.com bun.sh nextjs.org
vercel.com github.com www.apple.com www.microsoft.com
www.docker.com www.netlify.com www.mozilla.org www.nasa.gov""".split()


def run(site):
    path = out / (site + ".json")
    try:
        cmd = [sys.executable, "-B", str(Path(__file__).with_name("evaluate.py")), site]
        options = "hydrate,video,behavior" if args.behavior else "hydrate,video"
        if site in args.native:
            options += ",wall"
        cmd.extend(["--options", options])
        if args.preview:
            cmd.extend(["--preview", str(out / site)])
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=args.timeout,
                              env={**os.environ, "NAVIGATION_TIMEOUT_MS": str(args.navigation * 1000)})
        if not proc.stdout.strip():
            raise ValueError(proc.stderr[-700:])
        d = json.loads(proc.stdout)
        b = d.get("behavior")
        h = b["live"]["hover"] if b else {}
        row = [site,d["design_verdict"],d["verdict"],d["elements"],d["changed_elements"],
               *([len(h),sum(bool(v) for v in h.values()),b["checked"]["rates"],b["checked"]["canvases"],
                  len(b["findings"])] if b else [""]*5),len(d["warnings"])]
    except (ValueError, subprocess.TimeoutExpired) as exc:
        d = {"error": str(exc)}
        row = [site,"ERROR","ERROR"] + [""]*8
    path.write_text(json.dumps(d, indent=2))
    print(*row, flush=True)
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--behavior", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--native", nargs="*", default=[])
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--timeout", type=int, default=160)
    parser.add_argument("--navigation", type=int, default=60)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    out = args.out
    out.mkdir(parents=True,exist_ok=False)
    with ThreadPoolExecutor(args.workers) as pool, (out/"results.csv").open("w") as f:
        writer = csv.writer(f)
        writer.writerow("site baseline extended elements changed hover_targets hover_effects rates moving_canvases findings warnings".split())
        for row in pool.map(run, sorted(SITES, key=lambda x: x not in {"www.docker.com", "www.netlify.com", "www.microsoft.com", "suppio.ai", "www.chat2l.com"})):
            writer.writerow(row)
            f.flush()
