#!/usr/bin/env python3
"""Check whether an extracted Android partition image carries a known fs magic.

    fscheck.py system_a.img        # exit 0 if ext4 or erofs magic found

Useful because a wrong sector shift still produces a file of the right *size*,
just with garbage where the superblock should be — and `mount` then fails with
"wrong fs type", which says nothing about *why*.
"""

import struct
import sys

EXT4_MAGIC = 0xEF53        # u16 at 1080
EROFS_MAGIC = 0xE2E1F5E0   # u32 at 1024
SPARSE_MAGIC = 0xED26FF3A  # u32 at 0


def probe(path):
    try:
        with open(path, "rb") as f:
            head = f.read(2048)
    except OSError as exc:
        print("cannot read %s: %s" % (path, exc))
        return False
    if len(head) < 1082:
        print("%s: file too small (%d bytes)" % (path, len(head)))
        return False

    ext4 = struct.unpack_from("<H", head, 1080)[0]
    erofs = struct.unpack_from("<I", head, 1024)[0]
    sparse = struct.unpack_from("<I", head, 0)[0]
    print("%s: ext4@1080=0x%04x erofs@1024=0x%08x u32@0=0x%08x%s" % (
        path, ext4, erofs, sparse,
        " (still sparse!)" if sparse == SPARSE_MAGIC else ""))
    return ext4 == EXT4_MAGIC or erofs == EROFS_MAGIC


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    ok = probe(sys.argv[1])
    print("-> %s" % ("OK" if ok else "NOT a mountable ext4/erofs image"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
