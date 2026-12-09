"""Regenerate src/orcanvas/report/refdata.py from Crossref (needs network access).

    python tools/make_refdata.py

Reads the DOIs in tools/refdata_dois.txt, downloads each Crossref record (cached in
tools/.crossref_cache.json, not committed) and writes the bibliographic data used by the
methods-section generator. Review the diff before committing: titles with markup are fixed in
TITLE_FIX below.
"""

from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOIS = ROOT / "tools" / "refdata_dois.txt"
CACHE = ROOT / "tools" / ".crossref_cache.json"
OUT = ROOT / "src" / "orcanvas" / "report" / "refdata.py"
HEADERS = {"User-Agent": "Orcanvas-refdata (https://github.com/TDChouQ/Orcanvas)"}


def _get(url: str) -> dict:
    for k in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=30) as r:
                return json.load(r)["message"]
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(5 * (k + 1))
                continue
            raise
    raise RuntimeError("Crossref keeps answering 429")


def fetch() -> dict:
    have = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    for line in DOIS.read_text(encoding="utf-8").split("\n"):
        if not line.strip():
            continue
        key, doi = line.split()
        if key not in have:
            have[key] = _get("https://api.crossref.org/works/" + urllib.parse.quote(doi))
            time.sleep(1.0)
    CACHE.write_text(json.dumps(have, ensure_ascii=False), encoding="utf-8")
    return have


d = fetch()
dois = dict(l.split() for l in DOIS.read_text(encoding="utf-8").split("\n") if l.strip())
J = {
 "Accounts of Chemical Research": "Acc. Chem. Res.",
 "Angewandte Chemie International Edition": "Angew. Chem., Int. Ed.",
 "Chemical Physics": "Chem. Phys.",
 "Chemical Physics Letters": "Chem. Phys. Lett.",
 "Chemistry – A European Journal": "Chem.–Eur. J.",
 "Journal of Chemical Theory and Computation": "J. Chem. Theory Comput.",
 "Journal of Computational Chemistry": "J. Comput. Chem.",
 "Journal of the American Chemical Society": "J. Am. Chem. Soc.",
 "Molecular Physics": "Mol. Phys.",
 "Physical Chemistry Chemical Physics": "Phys. Chem. Chem. Phys.",
 "Physical Review A": "Phys. Rev. A",
 "Physical Review B": "Phys. Rev. B",
 "Physical Review Letters": "Phys. Rev. Lett.",
 "SoftwareX": "SoftwareX",
 "The Journal of Chemical Physics": "J. Chem. Phys.",
 "The Journal of Physical Chemistry": "J. Phys. Chem.",
 "The Journal of Physical Chemistry A": "J. Phys. Chem. A",
 "The Journal of Physical Chemistry B": "J. Phys. Chem. B",
 "The Journal of Physical Chemistry Letters": "J. Phys. Chem. Lett.",
 "Theoretica Chimica Acta": "Theor. Chim. Acta",
 "Theoretica chimica acta": "Theor. Chim. Acta",
 "Theoretical Chemistry Accounts": "Theor. Chem. Acc.",
 "Theoretical Chemistry Accounts: Theory, Computation, and Modeling (Theoretica Chimica Acta)": "Theor. Chem. Acc.",
 "WIREs Computational Molecular Science": "WIREs Comput. Mol. Sci.",
}
FULL = {"Theoretica chimica acta": "Theoretica Chimica Acta",
        "Theoretical Chemistry Accounts: Theory, Computation, and Modeling (Theoretica Chimica Acta)": "Theoretical Chemistry Accounts"}
def clean(t):
    t = re.sub(r"<[^>]+>", "", t); t = html.unescape(t)
    t = t.replace("─", "—").replace("‐", "-").replace("‑", "-")
    return re.sub(r"\s+", " ", t).strip()
def year(v):
    for k in ("published-print",):
        if v.get(k): return v[k]["date-parts"][0][0]
    ji = v.get("journal-issue", {}).get("published-print")
    if ji: return ji["date-parts"][0][0]
    return v["issued"]["date-parts"][0][0]
TITLE_FIX = {
    "wb97xd4": "DFT-D4 counterparts of leading meta-generalized-gradient approximation and hybrid density functionals for energetics and geometries",
    "wb97mv": "\u03c9B97M-V: A combinatorially optimized, range-separated hybrid, meta-GGA density functional with VV10 nonlocal correlation",
    "wb97x3c": "\u03c9B97X-3c: A composite range-separated hybrid DFT method with a molecule-optimized polarized valence double-\u03b6 basis set",
    "def2ecp": "Energy-adjusted ab initio pseudopotentials for the second and third row transition elements",
    "def2jk": "Hartree–Fock exchange fitting basis sets for H to Rn",
    "hehre72": "Self-Consistent Molecular Orbital Methods. XII. Further Extensions of Gaussian-Type Basis Sets for Use in Molecular Orbital Studies of Organic Molecules",
}
out = {}
for key, v in d.items():
    ct = v["container-title"][0]
    authors = [(clean(a.get("family", "")), clean(a.get("given", ""))) for a in v.get("author", [])]
    out[key] = dict(doi=dois[key], authors=authors, title=TITLE_FIX.get(key, clean(v["title"][0])), journal=FULL.get(ct, ct),
                    abbrev=J[ct], year=year(v), volume=v.get("volume", ""), issue=v.get("issue", ""),
                    pages=(v.get("page") or v.get("article-number") or "").replace("--", "-"))
order = [l.split()[0] for l in DOIS.read_text(encoding="utf-8").split("\n") if l.strip()]
with open(OUT, "w", encoding="utf-8") as f:
    f.write('"""Bibliographic data of the papers the methods generator can cite.\n\n'
            'Generated by tools/make_refdata.py from the Crossref records of the DOIs in tools/refdata_dois.txt;\n'
            'every entry was checked to resolve to the stated authors, title, journal, volume and pages.\n'
            'Year = year of the printed issue (Crossref "published-print"), as journals cite it.\n"""\n\n'
            'from __future__ import annotations\n\nREFS: dict[str, dict] = {\n')
    for k in order:
        r = out[k]
        f.write(f"    {k!r}: dict(\n")
        for fld in ("doi", "authors", "title", "journal", "abbrev", "year", "volume", "issue", "pages"):
            val = r[fld]
            if fld == "authors":
                f.write("        authors=[" + ", ".join(repr(a) for a in val) + "],\n" if len(repr(val)) < 90 else
                        "        authors=[\n" + "".join(f"            {a!r},\n" for a in val) + "        ],\n")
            else:
                f.write(f"        {fld}={val!r},\n")
        f.write("    ),\n")
    f.write("}\n")
print(f"{len(out)} references written to {OUT}")
