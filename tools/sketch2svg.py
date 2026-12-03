#!/usr/bin/env python3
"""Convert the symbolMasters of a Sketch file into standalone SVG files.

The HarmonyOS icon set ships as a .sketch document whose icons are pure vector
shape layers (no bitmaps).  This walks every page, turns each symbolMaster into
one SVG sized to its own frame, and writes <outdir>/<layer-name>.svg.

Only the layer types that actually appear in icon documents are handled:
group / shapeGroup / shapePath / oval / rectangle / triangle.
"""

import json
import os
import sys
import zipfile

NUM = "{:.4f}".format


def num(v):
    s = NUM(float(v))
    s = s.rstrip("0").rstrip(".")
    return s if s not in ("", "-0") else "0"


def color_of(style, key="fills"):
    for f in (style or {}).get(key) or []:
        if not f.get("isEnabled", True):
            continue
        c = f.get("color") or {}
        r = round(c.get("red", 0) * 255)
        g = round(c.get("green", 0) * 255)
        b = round(c.get("blue", 0) * 255)
        a = c.get("alpha", 1)
        if a >= 1:
            return "#%02x%02x%02x" % (r, g, b), 1.0
        return "#%02x%02x%02x" % (r, g, b), float(a)
    return None, 0.0


def _pt(value):
    """Sketch stores a point either as {'x':..,'y':..} or as the string '{x, y}'."""
    if isinstance(value, dict):
        return float(value.get("x", 0)), float(value.get("y", 0))
    if isinstance(value, str):
        s = value.strip().strip("{}")
        xs, ys = (s.split(",") + ["0"])[:2]
        return float(xs), float(ys)
    return 0.0, 0.0


def path_d(layer, ox, oy):
    """Build an SVG path 'd' for a shapePath layer, translated by (ox, oy)."""
    fr = layer.get("frame") or {}
    fx, fy = fr.get("x", 0), fr.get("y", 0)
    fw, fh = fr.get("width", 0), fr.get("height", 0)
    pts = layer.get("points") or []
    if not pts:
        return None

    def ab(p, key):
        # normalized point -> absolute user-space coordinate
        px, py = _pt(p.get(key))
        x = fx + px * fw + ox
        y = fy + py * fh + oy
        return x, y

    def pt(p):
        return ab(p, "point")

    segments = []
    x0, y0 = pt(pts[0])
    segments.append("M%s %s" % (num(x0), num(y0)))
    n = len(pts)
    for i in range(n - 1 if not layer.get("isClosed") else n):
        a = pts[i]
        b = pts[(i + 1) % n]
        ax, ay = pt(a)
        bx, by = pt(b)
        if a.get("hasCurveFrom") or b.get("hasCurveTo"):
            c1 = ab(a, "curveFrom") if a.get("hasCurveFrom") else (ax, ay)
            c2 = ab(b, "curveTo") if b.get("hasCurveTo") else (bx, by)
            segments.append("C%s %s %s %s %s %s" % (
                num(c1[0]), num(c1[1]), num(c2[0]), num(c2[1]), num(bx), num(by)))
        else:
            segments.append("L%s %s" % (num(bx), num(by)))
    if layer.get("isClosed"):
        segments.append("Z")
    return " ".join(segments)


def shape_of(layer, ox, oy):
    fr = layer.get("frame") or {}
    fx, fy = fr.get("x", 0) + ox, fr.get("y", 0) + oy
    w, h = fr.get("width", 0), fr.get("height", 0)
    cls = layer.get("_class")
    if cls == "oval":
        return "M%s %s a%s %s 0 1 0 %s 0 a%s %s 0 1 0 %s 0 Z" % (
            num(fx + w / 2), num(fy), num(w / 2), num(h / 2), num(w),
            num(w / 2), num(h / 2), num(-w))
    if cls == "rectangle":
        r = 0
        for p in layer.get("points") or []:
            r = p.get("cornerRadius", 0) or 0
        return "M%s %s h%s a%s %s 0 0 1 %s %s v%s a%s %s 0 0 1 %s %s h%s a%s %s 0 0 1 %s %s v%s a%s %s 0 0 1 %s %s Z" % (
            num(fx + r), num(fy), num(w - 2 * r), num(r), num(r), num(r), num(r),
            num(h - 2 * r), num(r), num(r), num(-r), num(r), num(-(w - 2 * r)),
            num(r), num(r), num(-r), num(r), num(-(h - 2 * r)), num(r), num(r),
            num(r), num(-r))
    if cls == "triangle":
        return "M%s %s L%s %s L%s %s Z" % (num(fx + w / 2), num(fy), num(fx + w), num(fy + h), num(fx), num(fy + h))
    return path_d(layer, ox, oy)


def render(layers, ox, oy, out, opacity=1.0):
    for layer in layers or []:
        if layer.get("isVisible") is False:
            continue
        cls = layer.get("_class")
        fr = layer.get("frame") or {}
        style = layer.get("style") or {}

        if cls in ("group", "symbolMaster", "artboard", "shapeGroup"):
            child_op = opacity
            for ov in style.get("contextSettings") or []:
                pass
            fill, alpha = color_of(style, "fills")
            if cls == "shapeGroup" or cls == "group" and fill:
                # all children of a filled group share one fill; use even-odd so
                # that outlines punched inside each other become real holes
                d = []
                for ch in layer.get("layers") or []:
                    if ch.get("isVisible") is False:
                        continue
                    dd = shape_of(ch, ox + fr.get("x", 0), oy + fr.get("y", 0))
                    if dd:
                        d.append(dd)
                if d and fill:
                    stroke, sa = color_of(style, "borders")
                    attrs = 'fill="%s" fill-rule="evenodd"' % fill
                    if alpha < 1:
                        attrs += ' fill-opacity="%s"' % num(alpha)
                    if stroke:
                        attrs += ' stroke="%s" stroke-width="%s"' % (stroke, num(style["borders"][0].get("thickness", 1)))
                    out.append("<path %s d=\"%s\"/>" % (attrs, " ".join(d)))
                    continue
            # group without own fill: recurse into children
            render(layer.get("layers") or [], ox + fr.get("x", 0), oy + fr.get("y", 0), out, child_op)
            continue

        if cls in ("shapePath", "oval", "rectangle", "triangle"):
            d = shape_of(layer, ox, oy)
            if not d:
                continue
            fill, alpha = color_of(style, "fills")
            if not fill:
                continue
            attrs = 'fill="%s" fill-rule="evenodd"' % fill
            if alpha < 1:
                attrs += ' fill-opacity="%s"' % num(alpha)
            out.append("<path %s d=\"%s\"/>" % (attrs, d))


def svg_for(master):
    fr = master.get("frame") or {}
    w = fr.get("width") or 24
    h = fr.get("height") or 24
    body = []
    render(master.get("layers") or [], 0, 0, body)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<svg xmlns="http://www.w3.org/2000/svg" width="%s" height="%s" viewBox="0 0 %s %s">\n%s\n</svg>\n'
            % (num(w), num(h), num(w), num(h), "\n".join(body)))


def main():
    src, outdir = sys.argv[1], sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    z = zipfile.ZipFile(src)
    doc = json.loads(z.read("document.json"))
    count = 0
    for p in doc.get("pages", []):
        pid = p["_ref"].split("/")[-1]
        try:
            page = json.loads(z.read("pages/%s.json" % pid))
        except KeyError:
            continue
        for layer in page.get("layers", []):
            if layer.get("_class") != "symbolMaster":
                continue
            name = (layer.get("name") or "").strip().replace("/", "_")
            if not name:
                continue
            with open(os.path.join(outdir, name + ".svg"), "w") as fh:
                fh.write(svg_for(layer))
            count += 1
    print("wrote %d svg files to %s" % (count, outdir))


if __name__ == "__main__":
    main()
