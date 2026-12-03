"""Named input templates: the method-level part of a :class:`JobSpec` (no Qt).

A template keeps what describes *how* to compute (task, method, basis, solvent, resources,
extra keywords and blocks, IRC/NEB/MD settings) and leaves out what belongs to one
structure: charge, multiplicity, scan and constraint atoms, NEB end points, the IRC Hessian
file and the comment. User templates live in one JSON file next to the settings.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, fields, replace
from pathlib import Path

from orcanvas.inputgen.builder import JobSpec

#: JobSpec fields stored in a template
TEMPLATE_FIELDS: tuple[str, ...] = (
    "task", "method", "basis", "dispersion", "solvation", "solvent", "scf", "grid", "nprocs",
    "maxcore_mb", "nroots", "triplets", "tda", "extra_keywords", "extra_blocks",
    "irc_direction", "irc_maxiter", "neb_images", "neb_preopt_ends",
    "md_temperature_k", "md_timestep_fs", "md_steps", "md_thermostat", "md_timecon_fs", "md_dump_stride",
)
_TYPES = {f.name: f.type for f in fields(JobSpec)}
TEMPLATE_FILE_NAME = "input_templates.json"


@dataclass
class InputTemplate:
    name: str
    values: dict
    builtin: bool = False


def template_from_spec(name: str, spec: JobSpec) -> InputTemplate:
    return InputTemplate(name, {k: getattr(spec, k) for k in TEMPLATE_FIELDS})


def _coerce(key: str, value, default):
    """Value of the right type for ``key``, or ``default`` when it does not fit."""
    kind = type(default)
    if kind is bool:
        return value if isinstance(value, bool) else default
    if kind is int:
        return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else default
    if kind is float:
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else default
    if kind is str:
        return value if isinstance(value, str) else default
    return default


def apply_template(spec: JobSpec, template: InputTemplate) -> JobSpec:
    """``spec`` with the template's settings; structure-specific fields are kept from ``spec``."""
    base = JobSpec()
    changes = {}
    for key in TEMPLATE_FIELDS:
        if key in template.values:
            changes[key] = _coerce(key, template.values[key], getattr(base, key))
    return replace(spec, **changes)


def _t(name: str, **values) -> InputTemplate:
    return InputTemplate(name, values, builtin=True)


#: a few common starting points (names are translation keys, see strings_jobs)
BUILTIN_TEMPLATES: tuple[InputTemplate, ...] = (
    _t("tpl.builtin.xtb_opt", task="opt_freq", method="XTB", extra_keywords="", extra_blocks=""),
    _t("tpl.builtin.r2scan3c_optfreq", task="opt_freq", method="r2SCAN-3c", extra_keywords="", extra_blocks=""),
    _t("tpl.builtin.b3lyp_optfreq", task="opt_freq", method="B3LYP", basis="def2-SVP", dispersion="D3BJ",
       extra_keywords="", extra_blocks=""),
    _t("tpl.builtin.wb97mv_sp", task="sp", method="wB97M-V", basis="def2-TZVP", dispersion="auto",
       extra_keywords="", extra_blocks=""),
    _t("tpl.builtin.tddft", task="tddft", method="CAM-B3LYP", basis="def2-TZVP", dispersion="D3BJ", nroots=20,
       tda=False, extra_keywords="", extra_blocks=""),
    _t("tpl.builtin.nmr_couplings", task="nmr", method="PBE0", basis="def2-TZVP", dispersion="D3BJ",
       extra_keywords="", extra_blocks="%eprnmr\n  Nuclei = all H { shift, ssall }\n  Nuclei = all C { shift, ssall }\nend"),
)


def load_templates(path: str | Path) -> list[InputTemplate]:
    """User templates from ``path``; a missing or damaged file gives an empty list."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out: list[InputTemplate] = []
    for item in data.get("templates", []) if isinstance(data, dict) else []:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and isinstance(item.get("values"), dict):
            values = {k: v for k, v in item["values"].items() if k in TEMPLATE_FIELDS}
            out.append(InputTemplate(item["name"].strip() or "?", values))
    return out


def save_templates(path: str | Path, templates: list[InputTemplate]) -> None:
    """Write the user templates (built-ins are never stored); atomic replace."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {"version": 1, "templates": [{"name": t.name, "values": t.values} for t in templates if not t.builtin]}
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)
