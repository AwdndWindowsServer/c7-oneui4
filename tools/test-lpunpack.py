#!/usr/bin/env python3
"""Build a synthetic LP (logical partition) super image and check lpunpack.

The point is to validate our parser against a layout we control, instead of
burning a 15-minute CI download to find out that an offset is off by 4096.

Two layouts are covered:

    standard  geometry @0      metadata @4096
    samsung   geometry @4096   metadata @12288     (what the S25 image looks like)

Each image carries one partition ("system_a") whose data starts at
(first_logical_sector + target_data) * 512 and begins with an ext4 superblock
signature.

Usage:
    python3 test-lpunpack.py            # runs both layouts, exits non-zero on failure
"""

import os
import struct
import subprocess
import sys
import tempfile

SECTOR = 512
LP_GEOMETRY_MAGIC = 0x616C4467
LP_METADATA_MAGIC = 0x414C5030
EXT4_MAGIC = 0xEF53


def geometry(meta_max=65536, slots=3, lb=4096):
    g = bytearray(52)
    struct.pack_into("<I", g, 0, LP_GEOMETRY_MAGIC)
    struct.pack_into("<I", g, 4, 52)             # struct_size
    struct.pack_into("<I", g, 8, 0)              # checksum (not verified)
    struct.pack_into("<I", g, 12, meta_max)
    struct.pack_into("<I", g, 16, slots)
    struct.pack_into("<I", g, 20, lb)
    return bytes(g)


def metadata(part_name, fls, target_data, num_sectors, dev_name="super", style="aosp"):
    p_size, e_size, g_size, b_size = 52, 24, 48, 64
    part_tbl = bytearray(p_size)
    part_tbl[:len(part_name)] = part_name.encode()
    struct.pack_into("<I", part_tbl, 36, 0)       # attributes
    struct.pack_into("<I", part_tbl, 40, 0)       # first_extent_index
    struct.pack_into("<I", part_tbl, 44, 1)       # num_extents
    struct.pack_into("<I", part_tbl, 48, 0)       # group_index

    ext_tbl = bytearray(e_size)
    struct.pack_into("<Q", ext_tbl, 0, num_sectors)
    struct.pack_into("<I", ext_tbl, 8, 0)         # LINEAR
    struct.pack_into("<Q", ext_tbl, 12, target_data)
    struct.pack_into("<I", ext_tbl, 20, 0)        # target_source

    grp_tbl = bytearray(g_size)
    grp_tbl[:14] = b"default".ljust(14, b"\0")
    struct.pack_into("<I", grp_tbl, 36, 0)

    dev_tbl = bytearray(b_size)
    struct.pack_into("<Q", dev_tbl, 0, fls)
    struct.pack_into("<I", dev_tbl, 8, 4096)
    struct.pack_into("<I", dev_tbl, 12, 0)
    struct.pack_into("<Q", dev_tbl, 16, 0)        # size, 0 = "derive from file"
    dev_tbl[24:24 + len(dev_name)] = dev_name.encode()

    tables = bytes(part_tbl) + bytes(ext_tbl) + bytes(grp_tbl) + bytes(dev_tbl)

    if style == "real":
        # what the S938Z image actually looks like: header_size 256, tables_size
        # at 44, descriptors at 80, descriptor offsets relative to the tables
        hs = 256
        header = bytearray(hs)
        struct.pack_into("<I", header, 0, LP_METADATA_MAGIC)
        struct.pack_into("<H", header, 4, 10)
        struct.pack_into("<H", header, 6, 2)
        struct.pack_into("<I", header, 8, hs)
        struct.pack_into("<I", header, 44, len(tables))
        off = 0
        for i, (num, size) in enumerate(((1, p_size), (1, e_size), (1, g_size), (1, b_size))):
            base = 80 + i * 12
            struct.pack_into("<I", header, base, off)
            struct.pack_into("<I", header, base + 4, num)
            struct.pack_into("<I", header, base + 8, size)
            off += num * size
        return bytes(header) + tables

    header = bytearray(80 + 4 * 12)
    struct.pack_into("<I", header, 0, LP_METADATA_MAGIC)
    struct.pack_into("<H", header, 4, 10)         # major
    struct.pack_into("<H", header, 6, 0)          # minor
    struct.pack_into("<I", header, 8, 128)        # header + 4 descriptors
    struct.pack_into("<I", header, 12, len(tables))
    # AOSP puts the four descriptors right after tables_size, at offset 20
    off = 128
    for i, (num, size) in enumerate(((1, p_size), (1, e_size), (1, g_size), (1, b_size))):
        base = 20 + i * 12
        struct.pack_into("<I", header, base, off)
        struct.pack_into("<I", header, base + 4, num)
        struct.pack_into("<I", header, base + 8, size)
        off += num * size
    return bytes(header) + tables


def build(path, geo_off, meta_off, fls=2048, target_data=2048, num_sectors=1024, style="aosp"):
    data_at = target_data * SECTOR   # first_logical_sector is NOT added (S938Z)
    total = data_at + num_sectors * SECTOR + 64 * 1024
    with open(path, "wb") as f:
        f.truncate(total)
        f.seek(geo_off)
        f.write(geometry())
        f.seek(meta_off)
        f.write(metadata("system_a", fls, target_data, num_sectors, style=style))
        f.seek(data_at)
        blk = bytearray(4096)
        struct.pack_into("<H", blk, 1080, EXT4_MAGIC)
        blk[0:8] = b"SYNTHETC"
        f.write(blk)
    return data_at


def run(args, cwd=None):
    return subprocess.run([sys.executable, "lpunpack.py"] + args,
                          capture_output=True, text=True, cwd=cwd)


def check_case(name, geo_off, meta_off, style="aosp"):
    tmp = tempfile.mkdtemp()
    img = os.path.join(tmp, "super.img")
    out = os.path.join(tmp, "out")
    data_at = build(img, geo_off, meta_off, style=style)
    here = os.path.dirname(os.path.abspath(__file__))

    r = run([img, out, "--offset", str(geo_off)], cwd=here)
    if r.returncode != 0:
        print("[FAIL] %s: lpunpack exited %d\n%s%s" % (name, r.returncode, r.stdout, r.stderr))
        return False
    if "system_a" not in r.stdout:
        print("[FAIL] %s: partition not listed\n%s" % (name, r.stdout))
        return False

    img_out = os.path.join(out, "system_a.img")
    if not os.path.exists(img_out):
        print("[FAIL] %s: system_a.img not written" % name)
        return False
    with open(img_out, "rb") as f:
        head = f.read(2048)
    if struct.unpack_from("<H", head, 1080)[0] != EXT4_MAGIC:
        print("[FAIL] %s: extracted data does not start at the expected offset "
              "(payload begins %r)" % (name, head[:16]))
        return False
    if head[0:8] != b"SYNTHETC":
        print("[FAIL] %s: payload mismatch %r" % (name, head[:8]))
        return False

    # --dump and --probe-part should both work
    for extra in (["--dump"], ["--probe-part", "system_a"]):
        r2 = run([img, out, "--offset", str(geo_off)] + extra, cwd=here)
        if r2.returncode != 0:
            print("[FAIL] %s %s: exited %d\n%s" % (name, extra[0], r2.returncode, r2.stderr))
            return False
    print("[ ok ] %-10s geometry@%-6d metadata@%-6d payload@%d" % (name, geo_off, meta_off, data_at))
    return True


def main():
    ok = True
    ok &= check_case("standard", 0, 4096)
    ok &= check_case("samsung", 4096, 12288)
    ok &= check_case("real", 4096, 12288, style="real")
    print("ALL PASSED" if ok else "SOME CASES FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
