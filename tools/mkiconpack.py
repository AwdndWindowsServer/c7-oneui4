#!/usr/bin/env python3
"""Turn a folder of SVG icons into an Android icon-pack APK skeleton.

Layout produced:

    <out>/AndroidManifest.xml
    <out>/res/xml/appfilter.xml        (package -> drawable mapping)
    <out>/res/drawable/ic_<name>.xml   (optional vector placeholders)
    <out>/res/mipmap-{mdpi,hdpi,xhdpi,xxhdpi,xxxhdpi}/<name>.png
    <out>/res/values/strings.xml

The PNGs come from SVG via rsvg-convert; sizes follow the standard launcher
scale (48dp base, so 48/72/96/144/192 px).

Usage:
    python3 mkiconpack.py --svg icons-svg --out iconpack --map map.json
"""

import argparse
import json
import os
import shutil
import subprocess
import sys

DENSITIES = {
    "mdpi": 1.0,
    "hdpi": 1.5,
    "xhdpi": 2.0,
    "xxhdpi": 3.0,
    "xxxhdpi": 4.0,
}
BASE_DP = 48


MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="org.c7.iconpack.{slug}">
    <application android:label="@string/app_name" />
</manifest>
"""

STRINGS = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="app_name">{label}</string>
</resources>
"""


def render(svg, png, size):
    subprocess.run(
        ["rsvg-convert", "-w", str(size), "-h", str(size), "-o", png, svg],
        check=True,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--svg", required=True, help="directory with source SVGs")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--map", required=True, help="json: {drawable_name: svg_basename}")
    ap.add_argument("--slug", default="harmony")
    ap.add_argument("--label", default="HarmonyOS Icons")
    ap.add_argument("--appfilter", help="json: {package_name: drawable_name}")
    args = ap.parse_args()

    with open(args.map) as f:
        mapping = json.load(f)
    appfilter = {}
    if args.appfilter:
        with open(args.appfilter) as f:
            appfilter = json.load(f)

    os.makedirs(args.out, exist_ok=True)
    for d in DENSITIES:
        os.makedirs(os.path.join(args.out, "res", "mipmap-" + d), exist_ok=True)
    os.makedirs(os.path.join(args.out, "res", "xml"), exist_ok=True)
    os.makedirs(os.path.join(args.out, "res", "values"), exist_ok=True)

    missing = []
    written = 0
    for name, svg_name in sorted(mapping.items()):
        svg = os.path.join(args.svg, svg_name)
        if not os.path.exists(svg):
            missing.append(svg_name)
            continue
        for dens, scale in DENSITIES.items():
            size = int(round(BASE_DP * scale))
            png = os.path.join(args.out, "res", "mipmap-" + dens, name + ".png")
            try:
                render(svg, png, size)
                written += 1
            except subprocess.CalledProcessError as exc:
                print("render failed: %s (%s)" % (svg, exc), file=sys.stderr)

    rows = ['<?xml version="1.0" encoding="utf-8"?>', "<resources>"]
    for pkg, drawable in sorted(appfilter.items()):
        rows.append('    <item component="ComponentInfo{%s/%s}" drawable="%s" />'
                    % (pkg, "", drawable) if False else
                    '    <item component="ComponentInfo{%s}" drawable="%s" />' % (pkg, drawable))
    rows.append("</resources>")
    with open(os.path.join(args.out, "res", "xml", "appfilter.xml"), "w") as f:
        f.write("\n".join(rows) + "\n")

    with open(os.path.join(args.out, "AndroidManifest.xml"), "w") as f:
        f.write(MANIFEST.format(slug=args.slug))
    with open(os.path.join(args.out, "res", "values", "strings.xml"), "w") as f:
        f.write(STRINGS.format(label=args.label))

    print("rendered %d pngs, %d mappings, %d missing sources"
          % (written, len(mapping), len(missing)))
    if missing:
        print("missing:", ", ".join(missing[:10]))


if __name__ == "__main__":
    main()
