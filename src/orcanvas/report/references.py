"""References: lookup by key or DOI, and formatting (ACS, GB/T 7714-2015, BibTeX, RIS)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from orcanvas.report.refdata import REFS


@dataclass
class Ref:
    """A journal article, or a plain-text reference when only ORCA's printed text is known."""

    key: str
    doi: str = ""
    authors: list[tuple[str, str]] = field(default_factory=list)   # (family, given)
    title: str = ""
    journal: str = ""
    abbrev: str = ""
    year: int | None = None
    volume: str = ""
    issue: str = ""
    pages: str = ""
    #: set for references known only as text (e.g. a basis-set citation printed by ORCA)
    raw: str = ""

    @property
    def checked(self) -> bool:
        """Bibliographic data from the Crossref record (not parsed from free text)."""
        return self.key in REFS


_BY_DOI = {v["doi"].lower(): k for k, v in REFS.items()}


def ref(key: str) -> Ref:
    d = REFS[key]
    return Ref(key=key, doi=d["doi"], authors=list(d["authors"]), title=d["title"], journal=d["journal"],
               abbrev=d["abbrev"], year=d["year"], volume=d["volume"], issue=d["issue"], pages=d["pages"])


def key_for_doi(doi: str) -> str | None:
    return _BY_DOI.get(doi.lower().strip())


def ref_from_orca(authors: str, title: str, source: str, doi: str) -> Ref:
    """A reference from ORCA's citation list whose DOI is not in :data:`REFS`."""
    known = key_for_doi(doi)
    if known:
        return ref(known)
    auth = []
    for part in authors.split(";"):
        part = part.strip()
        if part:
            fam, _, giv = part.partition(",")
            auth.append((fam.strip(), giv.strip()))
    r = Ref(key="doi:" + doi.lower(), doi=doi, authors=auth, title=title)
    m = re.match(r"^(.*?)\s+((?:19|20)\d\d)\s+([\w-]*)\s*(?:\(([^)]*)\))?\s*,?\s*(?:Art\. No\.\s*)?(.*)$", source)
    if m:
        r.abbrev = r.journal = m.group(1).strip()
        r.year, r.volume, r.issue, r.pages = int(m.group(2)), m.group(3), m.group(4) or "", m.group(5).strip()
    else:
        r.raw = f"{authors} {title}. {source}. DOI: {doi}"
    return r


def raw_ref(key: str, text: str) -> Ref:
    return Ref(key=key, raw=text)


# ---------------------------------------------------------------------------------------------- names
def _initials(given: str, *, dots: bool = True) -> str:
    """'Frank' -> 'F.', 'Jan-Michael' -> 'J.-M.', 'A. V.' -> 'A. V.' (GB/T: 'F', 'J M')."""
    parts = []
    for word in re.split(r"\s+", given.replace(".", ". ").strip()):
        if not word:
            continue
        sub = [s for s in word.split("-") if s]
        if dots:
            parts.append("-".join(s[0].upper() + "." for s in sub))
        else:
            parts.append(" ".join(s[0].upper() for s in sub))
    return " ".join(parts)


def _family_upper(family: str) -> str:
    return family.upper()


# ---------------------------------------------------------------------------------------------- ACS
def format_acs(r: Ref) -> str:
    """ACS style: Neese, F.; Wennmohs, F. Title. J. Chem. Phys. 2020, 152 (22), 224108. DOI: …"""
    if r.raw:
        return r.raw
    names = [f"{fam}, {_initials(giv)}".strip().rstrip(",") for fam, giv in r.authors]
    if len(names) > 10:
        names = names[:10] + ["et al."]
    text = "; ".join(names)
    title = r.title.rstrip(".")
    text += f" {title}." if text else f"{title}."
    vol = f", {r.volume}" if r.volume else ""
    iss = f" ({r.issue})" if r.issue else ""
    pages = f", {r.pages.replace('-', '–')}" if r.pages else ""
    text += f" {r.abbrev} {r.year}{vol}{iss}{pages}."
    if r.doi:
        text += f" DOI: {r.doi}."
    return text


# ---------------------------------------------------------------------------------------------- GB/T 7714
def format_gbt(r: Ref) -> str:
    """GB/T 7714-2015 (顺序编码制): NEESE F. Title[J]. Journal, 2025, 15(2): e70019. DOI:…"""
    if r.raw:
        return r.raw
    names = [f"{_family_upper(fam)} {_initials(giv, dots=False)}".strip() for fam, giv in r.authors]
    if len(names) > 3:
        names = names[:3] + ["et al"]
    text = ", ".join(names)
    title = r.title.rstrip(".")
    text += (". " if text else "") + f"{title}[J]. {r.journal or r.abbrev}, {r.year}"
    if r.volume:
        text += f", {r.volume}"
        if r.issue:
            text += f"({r.issue})"
    if r.pages:
        text += f": {r.pages}"
    text += "."
    if r.doi:
        text += f" DOI:{r.doi}."
    return text


# ---------------------------------------------------------------------------------------------- BibTeX / RIS
def _bib_key(r: Ref, used: set[str]) -> str:
    base = re.sub(r"[^A-Za-z]", "", (r.authors[0][0] if r.authors else "ref")) + str(r.year or "")
    key, n = base, 0
    while key in used:
        n += 1
        key = base + "abcdefghijklmnopqrstuvwxyz"[n - 1]
    used.add(key)
    return key


def _bib_escape(text: str) -> str:
    return text.replace("&", r"\&").replace("%", r"\%")


def to_bibtex(refs: list[Ref]) -> str:
    out, used = [], set()
    for r in refs:
        if r.raw:
            out.append(f"% not exported (no bibliographic data): {r.raw}")
            continue
        key = _bib_key(r, used)
        fields = [("author", " and ".join(f"{fam}, {giv}".strip(", ") for fam, giv in r.authors)),
                  ("title", "{" + _bib_escape(r.title) + "}"), ("journal", _bib_escape(r.journal or r.abbrev)),
                  ("year", str(r.year or "")), ("volume", r.volume), ("number", r.issue),
                  ("pages", r.pages.replace("-", "--")), ("doi", r.doi)]
        body = ",\n".join(f"  {k} = {{{v}}}" for k, v in fields if v)
        out.append(f"@article{{{key},\n{body}\n}}")
    return "\n\n".join(out) + "\n"


def to_ris(refs: list[Ref]) -> str:
    out = []
    for r in refs:
        if r.raw:
            out.append(f"TY  - GEN\nTI  - {r.raw}\nER  - ")
            continue
        lines = ["TY  - JOUR"] + [f"AU  - {fam}, {giv}".rstrip(", ") for fam, giv in r.authors]
        lines += [f"TI  - {r.title}", f"T2  - {r.journal or r.abbrev}", f"J2  - {r.abbrev}", f"PY  - {r.year}"]
        if r.volume:
            lines.append(f"VL  - {r.volume}")
        if r.issue:
            lines.append(f"IS  - {r.issue}")
        if r.pages:
            sp, _, ep = r.pages.partition("-")
            lines.append(f"SP  - {sp}")
            if ep:
                lines.append(f"EP  - {ep}")
        if r.doi:
            lines.append(f"DO  - {r.doi}")
        lines.append("ER  - ")
        out.append("\n".join(lines))
    return "\n".join(out) + "\n"
