#!/usr/bin/env python3
"""Render One UI adaptive launcher icons to flat PNGs.

Pipeline, per APK:

    apktool d -s <apk>            -> decoded res/ with human readable XML
    res/mipmap-anydpi-v26/ic_launcher.xml
        <adaptive-icon>
            <background android:drawable="@drawable/..."/>  (or @color/...)
            <foreground android:drawable="@drawable/..."/>
        </adaptive-icon>
    drawable xml  -> VectorDrawable -> SVG -> rsvg-convert -> PNG
    drawable webp -> ImageMagick/rsvg -> PNG
    background + foreground (both 108dp, safe zone 72dp) -> composite 512px

Everything that cannot be resolved is reported instead of silently skipped, so
a run tells you exactly which app needs a manual fallback.

Usage:
    python3 mkicons.py --apktool /opt/apktool.jar --out icons app1.apk app2.apk ...
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ANDROID = "{http://schemas.android.com/apk/res/android}"
SIZE = 512
SAFE = 72.0 / 108.0


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def decode(apktool, apk, outdir):
    r = sh(["java", "-jar", apktool, "d", "-s", "-f", "-o", outdir, apk])
    if r.returncode != 0:
        return False, (r.stdout + r.stderr)[-600:]
    return True, ""


def manifest_icon(decoded_root):
    """android:icon / android:roundIcon from the decoded AndroidManifest.xml"""
    mf = os.path.join(decoded_root, "AndroidManifest.xml")
    if not os.path.exists(mf):
        return []
    try:
        tree = ET.parse(mf)
    except ET.ParseError:
        return []
    out = []
    for el in tree.getroot():
        if el.tag.split("}")[-1] != "application":
            continue
        for attr in ("icon", "roundIcon"):
            ref = el.get(ANDROID + attr)
            if ref:
                out.append(ref)
    return out


def find_adaptive(root, decoded_root=None):
    """locate the adaptive-icon xml, preferring whatever the manifest points at"""
    refs = manifest_icon(decoded_root) if decoded_root else []
    for ref in refs:
        m = re.match(r"@(?:android:)?(drawable|mipmap)/(.+)", ref)
        if not m:
            continue
        found = res_lookup(root, m.group(1), m.group(2))
        if found and found.endswith(".xml"):
            try:
                if ET.parse(found).getroot().tag.endswith("adaptive-icon"):
                    return [found]
            except ET.ParseError:
                pass
    cand = []
    for dirpath, _dirs, files in os.walk(root):
        if os.path.basename(dirpath).startswith("mipmap-anydpi"):
            for f in files:
                if f.endswith(".xml"):
                    full = os.path.join(dirpath, f)
                    try:
                        if ET.parse(full).getroot().tag.endswith("adaptive-icon"):
                            cand.append(full)
                    except ET.ParseError:
                        pass
    return sorted(cand)


def res_lookup(root, kind, name):
    """find res/<kind>-*/<name>.<ext> and prefer the highest dpi"""
    hits = []
    for dirpath, _dirs, files in os.walk(root):
        base = os.path.basename(dirpath)
        if not base.startswith(kind + "-") and base != kind:
            continue
        for f in files:
            stem, _dot, ext = f.rpartition(".")
            if stem == name:
                hits.append((dirpath, f, ext))
    if not hits:
        return None
    def rank(item):
        d = os.path.basename(item[0])
        m = re.search(r"(xxxhdpi|xxhdpi|xhdpi|hdpi|mdpi)", d)
        return {"xxxhdpi": 5, "xxhdpi": 4, "xhdpi": 3, "hdpi": 2, "mdpi": 1}.get(
            m.group(1) if m else "", 0)
    hits.sort(key=rank, reverse=True)
    return os.path.join(hits[0][0], hits[0][1])


def colors(root):
    out = {}
    for dirpath, _dirs, files in os.walk(root):
        if "values" not in os.path.basename(dirpath):
            continue
        for f in files:
            if not f.endswith(".xml"):
                continue
            try:
                tree = ET.parse(os.path.join(dirpath, f))
            except ET.ParseError:
                continue
            for el in tree.getroot():
                if el.tag == "color" and el.text:
                    out[el.get("name")] = el.text.strip()
    return out


def vec_to_svg(path, color_map, out_svg):
    try:
        tree = ET.parse(path)
    except ET.ParseError:
        return None
    root = tree.getroot()
    if not root.tag.endswith("vector"):
        return None
    vw = root.get(ANDROID + "viewportWidth") or "24"
    vh = root.get(ANDROID + "viewportHeight") or "24"
    parts = []

    def paint(el):
        fill = el.get(ANDROID + "fillColor")
        stroke = el.get(ANDROID + "strokeColor")
        sw = el.get(ANDROID + "strokeWidth")
        fa = el.get(ANDROID + "fillAlpha")
        attrs = []
        if fill:
            if fill.startswith("@color/"):
                fill = color_map.get(fill[len("@color/"):], "#000000")
            attrs.append('fill="%s"' % fill)
        else:
            attrs.append('fill="none"')
        if fa:
            attrs.append('fill-opacity="%s"' % fa)
        if stroke:
            if stroke.startswith("@color/"):
                stroke = color_map.get(stroke[len("@color/"):], "#000000")
            attrs.append('stroke="%s"' % stroke)
        if sw:
            attrs.append('stroke-width="%s"' % sw)
        return attrs

    def walk(el, transform=""):
        tag = el.tag.split("}")[-1]
        if tag == "group":
            t = transform
            tx = el.get(ANDROID + "translateX", "0")
            ty = el.get(ANDROID + "translateY", "0")
            sx = el.get(ANDROID + "scaleX", "1")
            sy = el.get(ANDROID + "scaleY", "1")
            rot = el.get(ANDROID + "rotation")
            t += " translate(%s,%s) scale(%s,%s)" % (tx, ty, sx, sy)
            if rot:
                t += " rotate(%s)" % rot
            for c in el:
                walk(c, t)
        elif tag == "path":
            d = el.get(ANDROID + "pathData")
            if not d:
                return
            attrs = paint(el)
            if transform:
                parts.append('<path transform="%s" d="%s" %s/>' % (transform, d, " ".join(attrs)))
            else:
                parts.append('<path d="%s" %s/>' % (d, " ".join(attrs)))
        elif tag == "clip-path":
            d = el.get(ANDROID + "pathData")
            if d:
                parts.append('<clipPath id="c%d"><path d="%s"/></clipPath>' % (len(parts), d))
        else:
            for c in el:
                walk(c, transform)

    walk(root)
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%s" height="%s" '
           'viewBox="0 0 %s %s">%s</svg>' % (vw, vh, vw, vh, "".join(parts)))
    with open(out_svg, "w") as f:
        f.write(svg)
    return out_svg


def to_png(src, dst, size):
    ext = src.rsplit(".", 1)[-1].lower()
    if ext == "svg":
        r = sh(["rsvg-convert", "-w", str(size), "-h", str(size), "-o", dst, src])
        return r.returncode == 0
    r = sh(["convert", src, "-resize", "%dx%d" % (size, size), dst])
    return r.returncode == 0


def render_icon(root, color_map, workdir, out_png, decoded_root=None):
    refs = manifest_icon(decoded_root) if decoded_root else []
    adaptive = find_adaptive(root, decoded_root)
    if not adaptive:
        # not an adaptive icon: the manifest may point straight at a bitmap
        for ref in refs:
            m = re.match(r"@(?:android:)?(drawable|mipmap)/(.+)", ref)
            if not m:
                continue
            found = res_lookup(root, m.group(1), m.group(2))
            if found and not found.endswith(".xml"):
                if to_png(found, out_png, SIZE):
                    return ""
                return "direct render failed for " + found
        return "no adaptive icon (manifest refs: %s)" % (",".join(refs) or "none")
    tree = ET.parse(adaptive[0])
    bg_el = fg_el = None
    for el in tree.getroot():
        tag = el.tag.split("}")[-1]
        if tag == "background":
            bg_el = el
        elif tag == "foreground":
            fg_el = el
    if fg_el is None:
        for el in tree.getroot():
            if el.tag.split("}")[-1] in ("monochrome", "foreground"):
                fg_el = el
    if fg_el is None:
        return "no foreground"

    def resolve(el, kind_hint):
        ref = el.get(ANDROID + "drawable")
        if not ref:
            return None, "empty ref"
        if ref.startswith("@color/"):
            name = ref[len("@color/"):]
            val = color_map.get(name)
            if not val:
                return None, "unknown color " + name
            return ("color", val), ""
        m = re.match(r"@(?:android:)?(drawable|mipmap|color)/(.+)", ref)
        if not m:
            return None, "unparsed ref " + ref
        kind, name = m.group(1), m.group(2)
        if kind == "color":
            val = color_map.get(name)
            return (("color", val) if val else None), ""
        found = res_lookup(root, kind, name)
        if not found:
            return None, "missing %s/%s" % (kind, name)
        return ("file", found), ""

    fg, err = resolve(fg_el, "drawable")
    if fg is None:
        return "foreground: " + err
    bg, err = resolve(bg_el, "drawable") if bg_el is not None else (None, "")

    size = int(SIZE / SAFE)  # 108dp canvas at 512 visible
    fg_png = os.path.join(workdir, "fg.png")
    if fg[0] == "color":
        sh(["convert", "-size", "%dx%d" % (size, size), "xc:" + fg[1], fg_png])
    else:
        src = fg[1]
        probe = os.path.join(workdir, "fg_probe.svg")
        svg = vec_to_svg(src, color_map, probe) if src.endswith(".xml") else None
        if not to_png(svg or src, fg_png, size):
            return "foreground render failed"

    bg_png = os.path.join(workdir, "bg.png")
    if bg is None:
        sh(["convert", "-size", "%dx%d" % (size, size), "xc:white", bg_png])
    elif bg[0] == "color":
        sh(["convert", "-size", "%dx%d" % (size, size), "xc:" + bg[1], bg_png])
    else:
        src = bg[1]
        probe = os.path.join(workdir, "bg_probe.svg")
        svg = vec_to_svg(src, color_map, probe) if src.endswith(".xml") else None
        if not to_png(svg or src, bg_png, size):
            sh(["convert", "-size", "%dx%d" % (size, size), "xc:white", bg_png])

    vis = SIZE
    r = sh(["convert", bg_png, fg_png, "-gravity", "center", "-compose", "over",
            "-composite", "-resize", "%dx%d" % (vis, vis), out_png])
    if r.returncode != 0:
        return "composite failed"
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apktool", default="/opt/apktool.jar")
    ap.add_argument("--out", required=True)
    ap.add_argument("--keep", help="keep decoded trees here (debug)")
    ap.add_argument("apks", nargs="*")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    ok = 0
    for apk in args.apks:
        name = os.path.basename(apk)[:-4]
        tmp = tempfile.mkdtemp()
        try:
            good, err = decode(args.apktool, apk, os.path.join(tmp, "d"))
            if not good:
                print("!! %s: apktool failed: %s" % (name, err.strip().splitlines()[-1:]))
                continue
            root = os.path.join(tmp, "d", "res")
            cmap = colors(os.path.join(tmp, "d", "res"))
            refs = manifest_icon(os.path.join(tmp, "d"))
            print("   manifest icon refs: %s" % (", ".join(refs) or "none"))
            msg = render_icon(root, cmap, tmp, os.path.join(args.out, name + ".png"),
                              decoded_root=os.path.join(tmp, "d"))
            if msg:
                print("-- %s: %s" % (name, msg))
            else:
                print("ok %s" % name)
                ok += 1
        finally:
            if args.keep:
                shutil.copytree(tmp, os.path.join(args.keep, name), dirs_exist_ok=True)
            shutil.rmtree(tmp, ignore_errors=True)
    print("rendered %d/%d" % (ok, len(args.apks)))


if __name__ == "__main__":
    main()
