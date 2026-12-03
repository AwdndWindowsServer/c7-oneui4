#!/usr/bin/env python3
"""Minimal `lpunpack` for Android dynamic-partition ("super") images.

AOSP's `lpunpack` is not packaged for Debian/Ubuntu, so this reimplements the
parts we need: read the LP geometry + metadata header, walk the partition /
extent / block-device tables, and carve every logical partition out of the
super image as a standalone `<name>.img`.

Format reference: liblp/include/liblp/metadata_format.h

    LP_METADATA_GEOMETRY_MAGIC 0x616c4467  (4096 bytes at offset 0)
    LP_METADATA_HEADER_MAGIC   0x414c5030  (each metadata slot)

Usage:
    lpunpack.py super.img outdir/            # write one .img per partition
    lpunpack.py super.img outdir/ --list     # only print the table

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
BLOCK = 4096


def u32(buf, off):
    return struct.unpack_from("<I", buf, off)[0]


def u16(buf, off):
    return struct.unpack_from("<H", buf, off)[0]


def u64(buf, off):
    return struct.unpack_from("<Q", buf, off)[0]


def read_geometry(fd, offset=0):
    fd.seek(offset)
    geo = fd.read(GEOMETRY_SIZE)
    if len(geo) < 52:
        raise SystemExit("file too small for LP geometry")
    if u32(geo, 0) != GEOMETRY_MAGIC:
        raise SystemExit("not an LP super image (geometry magic 0x%08x)" % u32(geo, 0))
    struct_size = u32(geo, 4)
    return {
        "struct_size": struct_size,
        "metadata_max_size": u32(geo, 40),
        "metadata_slot_count": u32(geo, 44),
        "logical_block_size": u32(geo, 48),
    }


def read_metadata(fd, geo, offset=0):
    slot_size = geo["metadata_max_size"]
    last_err = None
    for slot in range(max(1, geo["metadata_slot_count"])):
        base = (offset if offset else GEOMETRY_SIZE) + slot * slot_size
        fd.seek(base)
        hdr = fd.read(256)
        if len(hdr) < 128:
            last_err = "short metadata slot %d" % slot
            continue
        if u32(hdr, 0) != HEADER_MAGIC:
            last_err = "bad header magic in slot %d (0x%08x)" % (slot, u32(hdr, 0))
            continue
        header_size = u32(hdr, 8)
        tables_size = u32(hdr, 44)
        tables_off = base + header_size

        def table(idx):
            off = u32(hdr, 80 + idx * 12)
            num = u32(hdr, 84 + idx * 12)
            size = u32(hdr, 88 + idx * 12)
            return tables_off + off, num, size

        p_off, p_num, p_size = table(0)
        e_off, e_num, e_size = table(1)
        _g_off, g_num, g_size = table(2)
        b_off, b_num, b_size = table(3)

        fd.seek(tables_off)
        tables = fd.read(tables_size)
        if len(tables) != tables_size:
            last_err = "truncated tables in slot %d" % slot
            continue

        def slice_of(off, num, size):
            rel = off - tables_off
            return tables[rel:rel + num * size], size

        p_tbl, _ = slice_of(p_off, p_num, p_size)
        e_tbl, _ = slice_of(e_off, e_num, e_size)
        b_tbl, _ = slice_of(b_off, b_num, b_size)

        partitions = []
        for i in range(p_num):
            ent = p_tbl[i * p_size:(i + 1) * p_size]
            name = ent[:36].split(b"\0", 1)[0].decode("ascii", "replace")
            first = u32(ent, 40)
            count = u32(ent, 44)
            partitions.append({"name": name, "first": first, "count": count})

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
                "size": u64(ent, 24),
                "name": ent[32:68].split(b"\0", 1)[0].decode("ascii", "replace"),
            })

        return {"slot": slot, "partitions": partitions, "extents": extents,
                "devices": devices, "groups": g_num}
    raise SystemExit("no usable LP metadata (%s)" % last_err)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("super_img")
    ap.add_argument("outdir")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--only", help="comma separated partition names")
    ap.add_argument("--offset", type=lambda v: int(v, 0), default=None,
                    help="byte offset of the LP geometry (auto-detected if omitted)")
    args = ap.parse_args()

    only = set(args.only.split(",")) if args.only else None
    with open(args.super_img, "rb") as fd:
        if args.offset is not None:
            geo = read_geometry(fd, args.offset)
        else:
            geo = None
            for cand in (0, GEOMETRY_SIZE, 2 * GEOMETRY_SIZE, 1024 * 1024):
                try:
                    geo = read_geometry(fd, cand)
                except SystemExit:
                    continue
                print("LP geometry found at offset %d" % cand)
                break
            if geo is None:
                raise SystemExit("no LP geometry at offset 0/4096/8192/1MiB")
        meta = read_metadata(fd, geo, args.offset or 0)

        print("LP geometry: max_size=%d slots=%d block=%d" % (
            geo["metadata_max_size"], geo["metadata_slot_count"], geo["logical_block_size"]))
        print("using metadata slot %d, %d partitions, %d extents, %d block devices, %d groups" % (
            meta["slot"], len(meta["partitions"]), len(meta["extents"]),
            len(meta["devices"]), meta["groups"]))
        for d in meta["devices"]:
            print("  device %-24s size=%d sectors" % (d["name"], d["size"]))

        total = 0
        for p in meta["partitions"]:
            ext = meta["extents"][p["first"]:p["first"] + p["count"]]
            size = sum(e["num_sectors"] for e in ext) * SECTOR
            total += size
            print("  %-28s %12d bytes (%7.1f MiB)  %d extent(s)" % (
                p["name"], size, size / 1024 ** 2, len(ext)))
        print("  total logical: %.2f GiB" % (total / 1024 ** 3))
        if args.list:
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
                        print("  ! %s: extent type %d is not LINEAR, skipped offset" % (
                            p["name"], e["target_type"]))
                    src = e["target_source"]
                    if src >= len(meta["devices"]):
                        raise SystemExit("extent references unknown device %d" % src)
                    off = meta["devices"][src]["first_logical_sector"] * SECTOR + e["target_data"] * SECTOR
                    nbytes = e["num_sectors"] * SECTOR
                    fd.seek(off)
                    left = nbytes
                    while left:
                        chunk = fd.read(min(left, 1 << 20))
                        if not chunk:
                            raise SystemExit("unexpected EOF while reading %s" % p["name"])
                        out.write(chunk)
                        left -= len(chunk)
                    written += nbytes
            print("  wrote %-28s %12d bytes -> %s" % (p["name"], written, path))


if __name__ == "__main__":
    main()
