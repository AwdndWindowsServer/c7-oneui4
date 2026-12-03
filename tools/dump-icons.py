#!/usr/bin/env python3
"""Pull the real launcher artwork out of a Samsung APK.

Modern One UI apps ship an *adaptive* icon:

    res/mipmap-anydpi-v26/ic_launcher.xml
        <adaptive-icon>
            <background android:drawable="@color/..." />
            <foreground android:drawable="@drawable/ic_launcher_foreground" />
        </adaptive-icon>

The XML is compiled binary, and the layers usually live in res/drawable-*dpi*
as .webp. So "just unzip res/mipmap*" gets you one 2 KB XML and nothing usable.

This script walks that chain with the tools that are already on a GitHub runner:

    aapt dump badging            -> application-icon-<dpi>:'<path>'
    aapt dump xmltree <apk> <p>  -> android:drawable(0x7f...)=@0x7f...
    aapt dump --values resources -> 0x7f... -> res/drawable-xxxhdpi-v4/x.webp

and extracts every resolved file, keeping the resource id in the file name so
the layers can be composed later.

Usage:
    python3 dump-icons.py --out icons D1.apk D2.apk ...
    python3 dump-icons.py --out icons --from-list apks.txt
"""

import argparse
import os
import re
import subprocess
import sys
import zipfile

ICON_LINE = re.compile(r"application-icon-(\d+):'([^']+)'")
RES_ID = re.compile(r"0x7f[0-9a-f]{6}")
PATH_LINE = re.compile(r'"((?:res|assets)/[^"]+)"')


def run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=180).stdout
    except Exception:
        return ""


def badging(apk):
    out = run(["aapt", "dump", "badging", apk])
    pkg = ""
    m = re.search(r"^package: name='([^']+)'", out, re.M)
    if m:
        pkg = m.group(1)
    icons = []
    for dpi, path in ICON_LINE.findall(out):
        icons.append((int(dpi), path))
    # legacy single icon attribute
    m = re.search(r"^application: [^\n]*icon='([^']+)'", out, re.M)
    if m and not icons:
        icons.append((0, m.group(1)))
    return pkg, icons


DPI_MAP = {"ldpi": 120, "mdpi": 160, "hdpi": 240, "xhdpi": 320,
           "xxhdpi": 480, "xxxhdpi": 640, "anydpi": 0, "nodpi": 0}


def dpi_rank(path):
    for key, val in DPI_MAP.items():
        if "-" + key in path:
            return val
    return 0


def resource_paths(apk):
    """map 0x7fxxxxxx -> [res paths, one per configuration], from resources.arsc"""
    out = run(["aapt", "dump", "--values", "resources", apk])
    table = {}
    current = None
    for line in out.splitlines():
        m = re.search(r"resource (0x7f[0-9a-f]{6})", line)
        if m:
            current = m.group(1).lower()
            continue
        if current:
            p = PATH_LINE.search(line)
            if p:
                table.setdefault(current, []).append(p.group(1))
    return table


def xml_layers(apk, path):
    """resource ids referenced by an adaptive-icon xml"""
    out = run(["aapt", "dump", "xmltree", apk, path])
    ids = []
    for line in out.splitlines():
        m = re.search(r"=@(0x7f[0-9a-f]{6})", line)
        if m:
            ids.append(m.group(1).lower())
        m = re.search(r"=@\?([0-9a-f]{8})", line)
        if m:
            ids.append("0x" + m.group(1).lower())
    return ids


def extract(apk, entry, dest):
    try:
        with zipfile.ZipFile(apk) as z:
            data = z.read(entry)
    except Exception:
        return 0
    with open(dest, "wb") as f:
        f.write(data)
    return len(data)


def handle(apk, outdir):
    name = os.path.basename(apk)[:-4] if apk.endswith(".apk") else os.path.basename(apk)
    pkg, icons = badging(apk)
    dest = os.path.join(outdir, name)
    os.makedirs(dest, exist_ok=True)
    print("== %s pkg=%s icons=%d" % (name, pkg or "?", len(icons)))
    got = 0
    first = True
    for dpi, path in sorted(icons, reverse=True):
        if path.endswith(".xml"):
            ids = xml_layers(apk, path)
            table = resource_paths(apk)
            for rid in ids:
                paths = table.get(rid) or []
                if not paths:
                    continue
                e = max(paths, key=dpi_rank)
                n = extract(apk, e, os.path.join(dest, "layer_%s_%s" % (rid[2:], os.path.basename(e))))
                got += 1 if n else 0
            # keep the xml itself for reference
            extract(apk, path, os.path.join(dest, "adaptive.xml"))
        else:
            n = extract(apk, path, os.path.join(dest, "icon_%d_%s" % (dpi, os.path.basename(path))))
            got += 1 if n else 0
        first = False
    if not got:
        # last resort: any launcher-looking image, biggest first
        try:
            with zipfile.ZipFile(apk) as z:
                cand = [i for i in z.infolist()
                        if re.search(r"res/(mipmap|drawable)[^/]*/.*launcher.*\.(png|webp)$", i.filename)]
                cand.sort(key=lambda i: -i.file_size)
                for i in cand[:6]:
                    if extract(apk, i.filename, os.path.join(dest, os.path.basename(i.filename))):
                        got += 1
        except Exception:
            pass
    print("   extracted %d files -> %s" % (got, dest))
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--from-list")
    ap.add_argument("apks", nargs="*")
    args = ap.parse_args()
    apks = list(args.apks)
    if args.from_list:
        with open(args.from_list) as f:
            apks += [l.strip() for l in f if l.strip()]
    os.makedirs(args.out, exist_ok=True)
    total = 0
    for apk in apks:
        total += handle(apk, args.out)
    print("total extracted: %d" % total)


if __name__ == "__main__":
    main()
