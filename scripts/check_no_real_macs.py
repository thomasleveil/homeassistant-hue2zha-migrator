"""Pre-commit guard: refuse a commit whose staged files contain a Zigbee MAC from a local real dump.

Usage: python scripts/check_no_real_macs.py [dumps/hue_dump_raw.json ...]
Only counts are printed, never the addresses themselves. Without a local dump, nothing is checked.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

MAC = re.compile(r"(?:[0-9a-f]{2}:){7}[0-9a-f]{2}")


def real_macs(paths: list[Path]) -> set[str]:
    out: set[str] = set()
    for p in paths:
        if p.exists():
            out |= set(MAC.findall(p.read_text(encoding="utf-8", errors="ignore").lower()))
    return out


def main(argv: list[str]) -> int:
    dumps = [Path(a) for a in argv] or [Path("dumps/hue_dump_raw.json")]
    macs = real_macs(dumps)
    if not macs:
        print("check_no_real_macs: no local dump, nothing to check")
        return 0
    files = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
                           capture_output=True, text=True, check=True).stdout.split()
    bad = []
    for f in files:
        blob = subprocess.run(["git", "show", f":{f}"], capture_output=True, check=False).stdout
        text = blob.decode("utf-8", errors="ignore").lower()
        n = sum(text.count(m) for m in macs)
        if n:
            bad.append((f, n))
    if bad:
        for f, n in bad:
            print(f"check_no_real_macs: {f}: {n} real address(es) found")
        return 1
    print(f"check_no_real_macs: {len(files)} staged file(s) clean against {len(macs)} real addresses")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
