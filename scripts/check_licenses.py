"""License gate: every installed dependency must use an OSI-approved license.

Reads `pip-licenses --format=json --with-license-file --no-license-path` output (stdin or --input),
normalizes each license to a family, and exits 1 if any package is not on the allowlist.

Usage: pip-licenses --format=json | python scripts/check_licenses.py --out security/license-check.md
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Families -> regexes over the license metadata / classifier text (all OSI-approved).
FAMILIES: list[tuple[str, re.Pattern[str]]] = [
    ("Apache-2.0", re.compile(r"apache", re.I)),
    ("MIT", re.compile(r"\bmit\b|expat", re.I)),
    ("BSD-3-Clause", re.compile(r"bsd[- ]?3|bsd 3-clause|new bsd|modified bsd|revised bsd", re.I)),
    ("BSD-2-Clause", re.compile(r"bsd[- ]?2|simplified bsd|freebsd", re.I)),
    ("BSD", re.compile(r"\bbsd\b", re.I)),
    ("PSF-2.0", re.compile(r"python software foundation|\bpsf\b", re.I)),
    ("MPL-2.0", re.compile(r"mozilla public license|\bmpl\b", re.I)),
    ("ISC", re.compile(r"\bisc\b", re.I)),
    ("LGPL", re.compile(r"\blgpl|lesser general public", re.I)),
    ("Unlicense", re.compile(r"unlicense", re.I)),
    ("Zlib", re.compile(r"\bzlib\b", re.I)),
    ("HPND", re.compile(r"historical permission|\bhpnd\b", re.I)),
    ("CC0-1.0", re.compile(r"\bcc0\b", re.I)),
]
# Manually verified exceptions where metadata is UNKNOWN/blank (package -> verified license + source).
VERIFIED: dict[str, str] = {}
NOTES: dict[str, str] = {
    "scipy": "BSD-3-Clause; Windows wheel bundles libgfortran (GPL-3.0 WITH GCC-exception-3.1, OSI) and OpenBLAS (BSD-3-Clause)",
    "torch": "Composite SPDX expression; all components OSI-approved (BSL-1.0 = Boost Software License)",
}
DENY = re.compile(r"proprietary|commercial|non-commercial|research license|all rights reserved|\bsspl\b|\bbusl\b|elastic license", re.I)


def classify(pkg: dict) -> tuple[str, str]:
    name = pkg.get("Name", "")
    text = " ".join(str(pkg.get(k, "")) for k in ("License", "LicenseText"))[:4000]
    if name.lower() in VERIFIED:
        return VERIFIED[name.lower()], "ok (manually verified)"
    short = str(pkg.get("License", ""))
    if len(short) < 200 and DENY.search(short):  # full license texts mention "commercial" etc. in boilerplate
        return str(pkg.get("License")), "REJECT"
    fams = [f for f, rx in FAMILIES if rx.search(text)]
    if not fams:
        return str(pkg.get("License", "UNKNOWN"))[:60], "REJECT"
    # prefer the more specific family when both a specific and generic match exist
    if "BSD" in fams and len(fams) > 1:
        fams.remove("BSD")
    return " AND ".join(dict.fromkeys(fams[:3])), "ok"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    raw = Path(args.input).read_text(encoding="utf-8") if args.input else sys.stdin.read()
    pkgs = json.loads(raw)
    rows = []
    bad = 0
    for p in sorted(pkgs, key=lambda x: x["Name"].lower()):
        fam, verdict = classify(p)
        bad += verdict == "REJECT"
        note = NOTES.get(p["Name"].lower())
        fam = (fam.replace("\n", " ")[:60] + (f" ({note})" if note else "")).replace("|", "/")
        rows.append(f"| {p['Name']} | {p['Version']} | {fam} | {verdict} |")
    md = "\n".join(
        [
            "# License check",
            "",
            f"Packages: {len(rows)} · rejected: {bad}",
            "",
            "| Package | Version | License family | Verdict |",
            "|---|---|---|---|",
            *rows,
            "",
        ]
    )
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")
    print(f"license check: {len(rows)} packages, {bad} rejected")
    for r in rows:
        if r.endswith("REJECT |"):
            print("  " + r)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
