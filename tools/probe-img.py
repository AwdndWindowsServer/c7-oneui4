#!/usr/bin/env python3
"""Print a short structural fingerprint of a disk image.

Answers the practical question "what did I just decompress?" without needing
`file(1)` to know about Android formats:

    probe-img.py super.img            # magic at 0 / 4096 / 1MiB, sparse header
    probe-img.py --at 4096 x.img      # start reading at a custom offset
"""

import argparse
import struct


def describe(head, at):
    magic = struct.unpack_from("<I", head, at)[0]
    out = ["@%-9d u32=0x%08x" % (at, magic)]
    if magic == 0xED26FF3A:
        major, minor, fhs, chs, blk, total_blks, total_chunks = struct.unpack_from(
            "<HHHHIII", head, at + 4)
        out.append("  android sparse v%d.%d blk=%d total_blks=%d chunks=%d hdr=%d/%d"
                   % (major, minor, blk, total_blks, total_chunks, fhs, chs))
    elif magic == 0x616C4467:
        mmax, slots, lblk = struct.unpack_from("<III", head, at + 40)
        out.append("  LP geometry metadata_max=%d slots=%d logical_blk=%d" % (mmax, slots, lblk))
    elif magic == 0x414C5030:
        major, minor = struct.unpack_from("<HH", head, at + 4)
        out.append("  LP metadata header v%d.%d" % (major, minor))
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--at", type=lambda v: int(v, 0), default=None,
                    help="offset to probe (default: a few standard ones)")
    args = ap.parse_args()

    with open(args.image, "rb") as f:
        head = f.read(2 * 1024 * 1024)

    print("file: %s (%d bytes read)" % (args.image, len(head)))
    offsets = [args.at] if args.at is not None else [0, 4096, 8192, 1024 * 1024]
    for at in offsets:
        if at + 8 > len(head):
            continue
        print(describe(head, at))
    if len(head) > 1082:
        print("@1080     u16=0x%04x%s" % (
            struct.unpack_from("<H", head, 1080)[0],
            " (ext4)" if struct.unpack_from("<H", head, 1080)[0] == 0xEF53 else ""))
    print("tail magic:")
    with open(args.image, "rb") as f:
        f.seek(-16, 2)
        print("  last 16 bytes:", f.read(16).hex())


if __name__ == "__main__":
    main()
