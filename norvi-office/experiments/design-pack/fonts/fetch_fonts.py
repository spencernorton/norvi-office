#!/usr/bin/env python3
"""Download the bundled fonts into a directory, verifying pinned checksums.

    python3 fetch_fonts.py OUTDIR

Fonts are never committed to the repository; this script is the only source
of the binaries. It refuses any file whose SHA-256 differs from
fonts.lock.json. Standard library only.
"""
import hashlib
import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def fetch(url):
    with urllib.request.urlopen(url, timeout=60) as response:  # nosec: https, pinned hash
        return response.read()


def verify(name, blob, expected):
    actual = hashlib.sha256(blob).hexdigest()
    if actual != expected:
        raise SystemExit("checksum mismatch for %s: %s != %s" % (name, actual, expected))


def main(out):
    lock = json.loads((HERE / "fonts.lock.json").read_text())
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for family in lock["families"]:
        archive = None
        if "archive" in family:
            blob = fetch(family["archive"]["url"])
            verify(family["family"] + " archive", blob, family["archive"]["sha256"])
            archive = zipfile.ZipFile(io.BytesIO(blob))
        for entry in family["files"]:
            if entry.get("from_archive"):
                member = next(n for n in archive.namelist() if n.endswith("/" + entry["name"]) or n == entry["name"])
                blob = archive.read(member)
            else:
                blob = fetch(entry["url"])
            verify(entry["name"], blob, entry["sha256"])
            (out / entry["name"]).write_bytes(blob)
            print("ok", entry["name"])


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
