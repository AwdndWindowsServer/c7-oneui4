#!/usr/bin/env python3
"""Query/download a Samsung firmware bundle straight from the official FUS.

Thin wrapper around the vendored `samloader` package (GPL-3.0+, nlscc), with
two conveniences the upstream CLI lacks: a stdlib-only progress meter (no tqdm)
and a `--info` mode that only reports the bundle name and byte size.

    samfetch.py info  -m SM-S938Z -r SBM -v S938ZSCU1AYC1/S938ZQBM1AYC1/S938ZSCU1AYC1
    samfetch.py fetch -m ... -r ... -v ... -o /path/fw.zip [-R]
"""

import argparse
import os
import sys
import time
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from samloader import fusclient, request  # noqa: E402


def info(client, fw, model, region):
    req = request.binaryinform(fw, model, region, client.nonce)
    resp = client.makereq("NF_DownloadBinaryInform.do", req)
    root = ET.fromstring(resp)
    status = int(root.find("./FUSBody/Results/Status").text)
    if status != 200:
        raise SystemExit("BinaryInform returned %d for %s" % (status, fw))
    filename = root.find("./FUSBody/Put/BINARY_NAME/Data").text
    size = int(root.find("./FUSBody/Put/BINARY_BYTE_SIZE/Data").text)
    path = root.find("./FUSBody/Put/MODEL_PATH/Data").text
    desc = root.find("./FUSBody/Put/DESCRIPTION/Data")
    lastmod = root.find("./FUSBody/Put/LAST_MODIFIED/Data")
    return path, filename, size, (desc.text if desc is not None else ""), (lastmod.text if lastmod is not None else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["info", "fetch"])
    ap.add_argument("-m", "--model", required=True)
    ap.add_argument("-r", "--region", required=True)
    ap.add_argument("-v", "--version", required=True, help="PDA/CSC/... triple, e.g. PDA/CSC/PDA")
    ap.add_argument("-o", "--out", help="output file (fetch)")
    ap.add_argument("-R", "--resume", action="store_true")
    args = ap.parse_args()

    client = fusclient.FUSClient()
    path, filename, size, desc, lastmod = info(client, args.version, args.model, args.region)
    print("bundle      : %s" % filename)
    print("size        : %d bytes (%.2f GiB)" % (size, size / 1024 ** 3))
    print("description : %s" % desc)
    print("last modif. : %s" % lastmod)
    print("model path  : %s" % path)
    if args.cmd == "info":
        return

    out = args.out or filename
    done = os.path.getsize(out) if (args.resume and os.path.exists(out)) else 0
    if done == size:
        print("already downloaded")
        return
    client.makereq("NF_DownloadBinaryInitForMass.do", request.binaryinit(filename, client.nonce))
    r = client.downloadfile(path + filename, done)
    mode = "ab" if done else "wb"
    t0 = time.time()
    last = t0
    with open(out, mode) as fd:
        for chunk in r.iter_content(chunk_size=0x40000):
            if not chunk:
                continue
            fd.write(chunk)
            fd.flush()
            done += len(chunk)
            now = time.time()
            if now - last >= 30:
                last = now
                rate = done / max(now - t0, 1) / 1024
                pct = 100.0 * done / size
                print("  %.1f%%  %.0f MiB / %.0f MiB  %.0f KiB/s" % (
                    pct, done / 1024 ** 2, size / 1024 ** 2, rate), flush=True)
    print("done: %d bytes" % done)


if __name__ == "__main__":
    main()
