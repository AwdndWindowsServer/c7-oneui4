#!/usr/bin/env python3
"""Minimal `lpunpack` for Android dynamic-partition ("super") images.

AOSP's `lpunpack` is not packaged for Debian/Ubuntu, so this reimplements the
parts we need: read the LP geometry + metadata header, walk the partition /
extent / block-device tables, and carve every logical partition out of the
super image as a standalone `<name>.img`.

Format reference: liblp/include/liblp/metadata_format.h

    LP_METADATA_GEOMETRY_MAGIC 0x616c4467   (4096-byte block)
    LP_METADATA_HEADER_MAGIC   0x414c5030   (each metadata slot)

The geometry normally sits at offset 0 and the first metadata slot at 4096, but
Samsung super images are not always laid out that way, so the geometry offset is
auto-detected (0, 4096, 8192, 1 MiB) and the metadata header is located by
scanning forward from the geometry when the usual slot offsets do not parse.

Usage:
    lpunpack.py super.img outdir/            # write one .img per partition
    lpunpack.py super.img outdir/ --list     # only print the table
    lpunpack.py super.img outdir/ --offset 4096

If the input is an Android *sparse* image, run `simg2img` first.
"""

import argparse
import os
import struct
import sys

GEOMETRY_MAGIC = 0x616C4467
HEADER_MAGIC = 0x414C5030
GEOMETRY_SIZE = 4096
SECTOR = 512


def u16(buf, off):
    return struct.unpack_from("<H", buf, off)[0]


def u32(buf, off):
    return struct.unpack_from("<I", buf, off)[0]


def u64(buf, off):
    return struct.unpack_from("<Q", buf, off)[0]


def read_geometry(fd, offset):
    fd.seek(offset)
    geo = fd.read(GEOMETRY_SIZE)
    if len(geo) < 52 or u32(geo, 0) != GEOMETRY_MAGIC:
        return None
    return {
        "offset": offset,
        "struct_size": u32(geo, 4),
        "metadata_max_size": u32(geo, 40),
        "metadata_slot_count": u32(geo, 44),
        "logical_block_size": u32(geo, 48),
    }


def find_geometry(fd, forced=None):
    candidates = [forced] if forced is not None else [0, GEOMETRY_SIZE, 2 * GEOMETRY_SIZE, 1024 * 1024]
    for cand in candidates:
        geo = read_geometry(fd, cand)
        if geo:
            print("LP geometry found at offset %d" % cand)
            return geo
    return None


def parse_slot(fd, base, geo):
    fd.seek(base)
    hdr = fd.read(256)
    if len(hdr) < 128 or u32(hdr, 0) != HEADER_MAGIC:
        return None
    header_size = u32(hdr, 8)
    tables_size = u32(hdr, 44)
    tables_off = base + header_size

    def desc(i):
        return (tables_off + u32(hdr, 80 + i * 12),
                u32(hdr, 84 + i * 12),
                u32(hdr, 88 + i * 12))

    fd.seek(tables_off)
    tables = fd.read(tables_size)
    if len(tables) != tables_size:
        return None

    def table(i):
        off, num, size = desc(i)
        rel = off - tables_off
        return tables[rel:rel + num * size], num, size

    p_tbl, p_num, p_size = table(0)
    e_tbl, e_num, e_size = table(1)
    _g_tbl, g_num, _g_size = table(2)
    b_tbl, b_num, b_size = table(3)

    partitions = []
    for i in range(p_num):
        ent = p_tbl[i * p_size:(i + 1) * p_size]
        partitions.append({
            "name": ent[:36].split(b"\0", 1)[0].decode("ascii", "replace"),
            "first": u32(ent, 40),
            "count": u32(ent, 44),
        })

    extents = []
    for i in range(e_num):
        ent = e_tbl[i * e_size:(i + 1) * e_size]
        extents.append({
            "num_sectors": u64(ent, 0),
            "target_type": u32(ent, 8),
            "target_data": u64(ent, 12),
            "target_source": u32(ent, 20),
        })

    devices = []
    for i in range(b_num):
        ent = b_tbl[i * b_size:(i + 1) * b_size]
        devices.append({
            "first_logical_sector": u64(ent, 0),
            "alignment": u32(ent, 8),
            "alignment_offset": u32(ent, 12),
            "size": u64(ent, 16),
            "name": ent[24:60].split(b"\0", 1)[0].decode("ascii", "replace"),
            "raw_hex": ent.hex(),
        })

    return {"base": base, "partitions": partitions, "extents": extents,
            "devices": devices, "groups": g_num}


def find_metadata(fd, geo):
    g = geo["offset"]
    slot = geo["metadata_max_size"]
    usual = [g + GEOMETRY_SIZE, g, g + 2 * GEOMETRY_SIZE]
    usual += [g + GEOMETRY_SIZE + i * slot for i in range(1, min(geo["metadata_slot_count"], 3))]
    for base in usual:
        meta = parse_slot(fd, base, geo)
        if meta:
            print("LP metadata header found at offset %d" % base)
            return meta

    # Fall back to scanning the first 32 MiB at 512-byte steps.
    print("usual metadata offsets did not parse, scanning 32 MiB...")
    window = 32 * 1024 * 1024
    fd.seek(0)
    blob = fd.read(window)
    needle = struct.pack("<I", HEADER_MAGIC)
    pos = blob.find(needle, GEOMETRY_SIZE)
    while pos >= 0:
        meta = parse_slot(fd, pos, geo)
        if meta:
            print("LP metadata header found by scan at offset %d" % pos)
            return meta
        pos = blob.find(needle, pos + 1)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("super_img")
    ap.add_argument("outdir")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--only", help="comma separated partition names")
    ap.add_argument("--offset", type=lambda v: int(v, 0), default=None,
                    help="byte offset of the LP geometry (auto-detected if omitted)")
    ap.add_argument("--shift", type=lambda v: int(v, 0), default=0,
                    help="bytes to add to every source offset (Samsung super prefix)")
    ap.add_argument("--dump", action="store_true",
                    help="print the raw block-device and extent tables, then stop")
    ap.add_argument("--probe-part", metavar="PART",
                    help="hexdump the first extent at several candidate offsets")
    args = ap.parse_args()

    only = set(args.only.split(",")) if args.only else None
    with open(args.super_img, "rb") as fd:
        geo = find_geometry(fd, args.offset)
        if geo is None:
            head = {}
            for off in (0, 4096, 4096 + 4096):
                fd.seek(off)
                head[off] = u32(fd.read(4), 0)
            raise SystemExit("no LP geometry (u32 @0/@4096/@8192 = %s)" %
                             " ".join("0x%08x" % v for v in head.values()))

        print("LP geometry: max_size=%d slots=%d logical_block=%d" %
              (geo["metadata_max_size"], geo["metadata_slot_count"], geo["logical_block_size"]))
        meta = find_metadata(fd, geo)
        if meta is None:
            raise SystemExit("no usable LP metadata header")

        print("%d partitions, %d extents, %d block devices, %d groups" % (
            len(meta["partitions"]), len(meta["extents"]), len(meta["devices"]), meta["groups"]))
        for d in meta["devices"]:
            print("  device %-24s %d sectors" % (d["name"], d["size"]))

        total = 0
        for p in meta["partitions"]:
            ext = meta["extents"][p["first"]:p["first"] + p["count"]]
            size = sum(e["num_sectors"] for e in ext) * SECTOR
            total += size
            print("  %-28s %12d bytes (%7.1f MiB) %d extent(s)" % (
                p["name"], size, size / 1024 ** 2, len(ext)))
        print("  total logical: %.2f GiB" % (total / 1024 ** 3))
        if args.list:
            return

        if args.dump:
            for i, d in enumerate(meta["devices"]):
                print("device[%d] size=%d name=%r" % (i, d["size"], d["name"]))
                print("  raw:", d["raw_hex"])
            print("extents:")
            for i, e in enumerate(meta["extents"]):
                print("  [%d] num_sectors=%d type=%d target_data=%d source=%d"
                      % (i, e["num_sectors"], e["target_type"], e["target_data"], e["target_source"]))
            return

        if args.probe_part:
            want = [x for x in meta["partitions"] if x["name"] == args.probe_part]
            if not want:
                raise SystemExit("no partition named %s" % args.probe_part)
            part = want[0]
            e = meta["extents"][part["first"]]
            src = meta["devices"][e["target_source"]]
            cands = [
                ("target_data*512", e["target_data"] * SECTOR),
                ("(fls+td)*512", (src["first_logical_sector"] + e["target_data"]) * SECTOR),
                ("td*512 -4096", e["target_data"] * SECTOR - 4096),
                ("td*512 +4096", e["target_data"] * SECTOR + 4096),
            ]
            with open(args.super_img, "rb") as fd:
                print("partition %s: %d sectors, target_data=%d, first_logical_sector=%d"
                      % (part["name"], e["num_sectors"], e["target_data"], src["first_logical_sector"]))
                for label, at in cands:
                    if at < 0:
                        continue
                    fd.seek(at)
                    head = fd.read(4096)
                    if len(head) < 2048:
                        print("%-18s @%d  <EOF>" % (label, at))
                        continue
                    ext4 = u16(head, 1080)
                    erofs = head[1024:1028].hex()
                    f2fs = head[1024:1028].hex()
                    print("%-18s @%-14d first16=%s ext4@1080=%04x bytes@1024=%s"
                          % (label, at, head[:16].hex(), ext4, erofs))
            return

        if args.list:
            return

        if args.dump:
            for i, d in enumerate(meta["devices"]):
                print("device[%d] size=%d name=%r" % (i, d["size"], d["name"]))
                print("  raw:", d["raw_hex"])
            print("extents:")
            for i, e in enumerate(meta["extents"]):
                print("  [%d] num_sectors=%d type=%d target_data=%d source=%d"
                      % (i, e["num_sectors"], e["target_type"], e["target_data"], e["target_source"]))
            return

        if args.find_fs:
            want = [x for x in meta["partitions"] if x["name"] == args.find_fs]
            if not want:
                raise SystemExit("no partition named %s" % args.find_fs)
            part = want[0]
            e = meta["extents"][part["first"]]
            src = meta["devices"][e["target_source"]]
            expect = args.shift + (src["first_logical_sector"] + e["target_data"]) * SECTOR
            print("partition %s: expected data start = %d (0x%x), %d sectors"
                  % (part["name"], expect, expect, e["num_sectors"]))
            MAGICS = (("ext4", 1080, b"\x53\xef"),
                      ("erofs", 1024, b"\xe0\xf5\xe1\xe2"),
                      ("f2fs", 1024, b"\x10\x20\xf5\xf2"))
            hits = []
            lo = max(0, expect - (64 << 20))
            hi = min(expect + (64 << 20), os.path.getsize(img))
            with open(img, "rb") as fd:
                cur = lo
                while cur < hi:
                    fd.seek(cur)
                    chunk = fd.read(4096 * 512)
                    if not chunk:
                        break
                    for name, rel, magic in MAGICS:
                        pos = chunk.find(magic)
                        while pos >= 0:
                            base = cur + pos - rel
                            if base >= 0 and base % 512 == 0:
                                hits.append((name, base))
                            pos = chunk.find(magic, pos + 1)
                    cur += len(chunk)
            for name, at in sorted(hits, key=lambda x: x[1])[:16]:
                print("  %-6s candidate at %d (delta from expected = %+d)" % (name, at, at - expect))
            if not hits:
                print("  no ext4/erofs/f2fs magic within +/-64 MiB of the expected start")
            return

        os.makedirs(args.outdir, exist_ok=True)
        for p in meta["partitions"]:
            if only and p["name"] not in only:
                continue
            ext = meta["extents"][p["first"]:p["first"] + p["count"]]
            path = os.path.join(args.outdir, p["name"] + ".img")
            written = 0
            with open(path, "wb") as out:
                for e in ext:
                    if e["target_type"] != 0:
                        print("  ! %s: extent type %d is not LINEAR" % (p["name"], e["target_type"]))
                    src = e["target_source"]
                    if src >= len(meta["devices"]):
                        raise SystemExit("extent references unknown device %d" % src)
                    off = args.shift + (meta["devices"][src]["first_logical_sector"] + e["target_data"]) * SECTOR
                    left = e["num_sectors"] * SECTOR
                    fd.seek(off)
                    while left:
                        chunk = fd.read(min(left, 1 << 20))
                        if not chunk:
                            raise SystemExit("unexpected EOF while reading %s" % p["name"])
                        out.write(chunk)
                        left -= len(chunk)
                    written += e["num_sectors"] * SECTOR
            print("  wrote %-28s %12d bytes -> %s" % (p["name"], written, path))


if __name__ == "__main__":
    main()
