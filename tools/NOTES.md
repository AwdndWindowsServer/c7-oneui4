# fetch-s25 pipeline notes

## What we learned about the S938Z super image

* bundle: `SM-S938Z_1_20250306133341_unbifkz97j_fac.zip` = 17,367,023,977 B
* AP tar member `super.img.lz4` = 12,356,096,633 B
* after `lz4 -d`: 13,695,076,984 B, **Android sparse v1.0**, blk 4096, total_blks 4,736,000, 221 chunks
* after `simg2img`: 19,398,656,000 B raw
* LP geometry is **not** at offset 0 — it sits at **4096**, metadata header at **12288**
* block device entry: `first_logical_sector=2048`, `alignment=4096`, `size=19398656000`
* 14 partitions, 7 extents (all LINEAR, source 0), total logical 12.76 GiB:
  system_a 8,330,194,944 / vendor_a 3,869,167,616 / product_a 1,330,024,448 /
  system_ext_a 129,105,920 / vendor_dlkm_a 29,696,000 / system_dlkm_a 7,479,296 /
  odm_a 1,097,728; every `*_b` is 0

## Parser quirks handled in tools/lpunpack.py

* geometry fields: AOSP puts `metadata_max_size/slot_count/logical_block_size` at 12/16/20,
  the S938Z image lines up at 40/44/48 — both are tried, the saner one wins
* metadata `tables_size`: 12 (AOSP) or 44 (S938Z)
* table descriptors: 20 (AOSP) or 80 (S938Z) into the header
* descriptor offsets: relative to the header, or absolute file offsets
* `tools/test-lpunpack.py` builds both layouts and asserts the extracted payload,
  so parser changes are validated locally instead of in CI

## Real metadata header (offset 12288, 256 B)

```
0x00 3050 4c41            magic 0x414c5030
0x04 0a00 0200            major 10, minor 2
0x08 0001 0000            header_size = 256
0x0c 32 bytes             header checksum (NOT tables_size)
0x2c 5004 0000            tables_size = 1104
0x50 0000 0000 0e00 0000 3400 0000   partitions:  off=0    num=14 size=52
0x5c d802 0000 0700 0000 1800 0000   extents:     off=728  num=7  size=24
0x68 8003 0000 0300 0000 3000 0000   groups:      off=896  num=3  size=48
0x74 1004 0000 0100 0000 4000 0000   block_devs:  off=1040 num=1  size=64
```

Descriptor offsets are relative to the **tables blob**, not to the metadata
start — that was the last piece the parser got wrong. Geometry @4096 has
metadata_max_size/slot_count/logical_block_size at 40/44/48 as expected.
