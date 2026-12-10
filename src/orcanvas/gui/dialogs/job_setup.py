"""Calculation setup dialog: build an ORCA 6.1 input from a form, preview it, save or run it."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from orcanvas.core.molecule import Molecule
from orcanvas.gui.i18n import tr
from orcanvas.inputgen import (
    Constraint,
    JobSpec,
    ScanCoordinate,
    auxiliary_files,
    build_input,
    followup_name,
    validate,
)
from orcanvas.inputgen.builder import (
    FOLLOWUP_LINK,
    FOLLOWUP_MARK,
    FOLLOWUP_TASKS,
    FREQ_TASKS,
    gpu_errors,
    gsolv_errors,
    is_dlpno_method,
    is_pno2026_preset,
    is_surff_method,
    pno2026_errors,
)
from orcanvas.inputgen.catalog import (
    BASIS_SETS,
    CONSTRAINT_TASKS,
    DISPERSION,
    INTEGRAL_APPROXIMATIONS,
    INTEGRATION_GRIDS,
    IRC_DIRECTIONS,
    MD_THERMOSTATS,
    METHOD_BY_KEYWORD,
    METHODS,
    OPT_CONVERGENCE,
    OPT_CONVERGENCE_TASKS,
    PNO_PRESETS,
    SCF_CONVERGENCE,
    SCF_SOLVERS,
    SOLVATION_MODELS,
    SOLVENTS,
    TASKS,
)
from orcanvas.inputgen.from_input import spec_from_input_text
from orcanvas.inputgen.versions import available, default_auxjk, target_major
from orcanvas.inputgen.multiscale import MODES as MS_MODES
from orcanvas.inputgen.multiscale import (
    QM2_METHODS,
    format_user_ranges,
    parse_user_ranges,
)
from orcanvas.inputgen.templates import (
    BUILTIN_TEMPLATES,
    TEMPLATE_FIELDS,
    InputTemplate,
    apply_template,
    load_templates,
    save_templates,
    template_from_spec,
)
from orcanvas.io.textenc import read_text
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.remote import RemoteProfile
from orcanvas.runtime.tools import suggest_safe_basename, validate_input_basename


def manual_text_issues(text: str, *, orca_version: str = "") -> list:
    """Basic checks of an input typed by hand: a ! line, a structure, closed % blocks."""
    from orcanvas.inputgen.blocks import split_blocks
    from orcanvas.inputgen.builder import Issue
    from orcanvas.inputgen.versions import needs_orca7, target_major

    issues = []
    lines = [ln.split("#", 1)[0].strip() for ln in text.splitlines()]
    if not any(ln.startswith("!") for ln in lines):
        issues.append(Issue("error", "manual_no_keywords"))
    star = [i for i, ln in enumerate(lines) if ln.startswith("*")]
    if not star:
        issues.append(Issue("error", "manual_no_structure"))
    else:
        head = "\n".join(ln for ln in text.splitlines()[:star[0]] if not ln.strip().startswith(("!", "#")))
        for b in split_blocks(head)[0]:
            if not b.closed:
                issues.append(Issue("error", "blocks_unclosed", {"name": b.name}))
        kind = lines[star[0]].lstrip("*").split()[:1]
        if kind and kind[0].lower() in ("xyz", "int", "gzmt") and len(star) < 2:
            issues.append(Issue("error", "manual_structure_open"))
    if target_major(orca_version) < 7:
        orca7_words = needs_orca7(text)
        if orca7_words:
            issues.append(Issue("warning", "orca7_syntax_on_orca6", {"words": ", ".join(orca7_words)}))
    from orcanvas.inputgen.versions import is_range_separated
    from orcanvas.runtime.remote import input_uses_gpu

    if input_uses_gpu(text):
        # a range-separated hybrid on the GPU ends normally with energies several Eh off; the method may
        # also be named in %method (``functional wB97X`` works in ORCA 7.0.0)
        from orcanvas.inputgen.builder import gpu_errors

        words = [w for ln in lines if ln.startswith("!") for w in ln[1:].split()]
        words += re.findall(r"^\s*functional\s+(\S+)", "\n".join(lines), re.I | re.M)
        bad = next((w for w in words if is_range_separated(w)), None)
        if bad is not None:
            issues.append(Issue("error", "gpu_range_separated", {"method": bad}))
        elif not any(not gpu_errors(w, "7.0.0") for w in words):
            # the form offers the GPU only for checked methods; here none of the words is one
            issues.append(Issue("warning", "gpu_text_unverified"))
    issues.append(Issue("info", "manual_mode"))
    return issues


#: Spec fields remembered between dialog openings (per session).
_LAST_SPEC: JobSpec | None = None


class JobSetupDialog(QDialog):
    """Form + live preview. Emits :attr:`run_requested` with ``(path, install_id)``."""

    run_requested = Signal(str, str)
    remote_requested = Signal(str)

    def __init__(
        self,
        molecule: Molecule,
        *,
        default_dir: Path,
        default_stem: str,
        charge: int = 0,
        multiplicity: int = 1,
        selected_atoms: Callable[[], list[int]] | None = None,
        can_run: bool = True,
        resources=None,
        templates_path: Path | None = None,
        initial_spec: JobSpec | None = None,
        initial_notes: list | None = None,
        index_base: int = 0,
        orca_installs: Sequence[OrcaInstall] = (),
        default_orca: str = "",
        last_orca: str = "",
        remote_profiles: Sequence[RemoteProfile] = (),
        initial_remote: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("job.title"))
        self.resize(1080, 720)
        self._fit_to_screen()
        self._mol = molecule
        self._resources = resources
        self._default_dir = default_dir
        self._default_stem = default_stem
        self._selected_atoms = selected_atoms or (lambda: [])
        self._orca_installs: list[OrcaInstall] = list(orca_installs)
        self._remote_profiles: list[RemoteProfile] = list(remote_profiles)
        self._resolved_orca_version: str = "7"
        #: number of the first atom as the user sees it (Settings → atom numbering), used by every
        #: atom-number field of this dialog; the spec and the input always count from 0 as ORCA does
        self._base = 1 if index_base == 1 else 0
        self._building = False
        self._auxjk_custom = False
        self._gpu_was_on = False
        self._integral_before_gpu = ""

        self._templates_path = templates_path
        self._user_templates: list[InputTemplate] = load_templates(templates_path) if templates_path else []
        if initial_spec is not None:          # opened on an .inp: its own settings
            spec = initial_spec
        else:
            spec = _LAST_SPEC or JobSpec()
            spec.charge, spec.multiplicity = charge, multiplicity

        root = QVBoxLayout(self)
        tpl_row = QHBoxLayout()
        tpl_row.addWidget(QLabel(tr("tpl.label")))
        self.combo_tpl = QComboBox()
        self.combo_tpl.setMinimumWidth(260)
        tpl_row.addWidget(self.combo_tpl, 1)
        self.btn_tpl_save = QPushButton(tr("tpl.save"))
        self.btn_tpl_delete = QPushButton(tr("tpl.delete"))
        self.btn_read_inp = QPushButton(tr("tpl.read_inp"))
        self.btn_read_inp.setToolTip(tr("tpl.read_inp_tip"))
        for b in (self.btn_tpl_save, self.btn_tpl_delete, self.btn_read_inp):
            tpl_row.addWidget(b)
        root.addLayout(tpl_row)

        orca_row = QHBoxLayout()
        self.lbl_run_with = QLabel(tr("job.orca.run_with"))
        self.combo_orca = QComboBox()
        self.combo_orca.setMinimumWidth(220)
        self.lbl_target_version = QLabel(tr("job.orca.target_version"))
        self.combo_target_version = QComboBox()
        self.combo_target_version.addItem(tr("job.orca.target_6"), "6")
        self.combo_target_version.addItem(tr("job.orca.target_7"), "7")
        self.combo_target_version.setCurrentIndex(self.combo_target_version.findData("7"))
        orca_row.addWidget(self.lbl_run_with)
        orca_row.addWidget(self.combo_orca)
        orca_row.addWidget(self.lbl_target_version)
        orca_row.addWidget(self.combo_target_version)
        orca_row.addStretch(1)
        root.addLayout(orca_row)
        self._populate_orca_combo(default_orca=default_orca, last_orca=last_orca, initial_remote=initial_remote)

        split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split, 1)

        # ---------------------------------------------------------------- form
        form_host = QWidget()
        form_col = QVBoxLayout(form_host)
        form_col.setContentsMargins(0, 0, 6, 0)
        basic = QGroupBox(tr("job.group.basic"))
        f = QFormLayout(basic)
        self.combo_task = QComboBox()
        for key in TASKS:
            self.combo_task.addItem(tr(f"job.task.{key}"), key)
        f.addRow(tr("job.task"), self.combo_task)
        self.combo_method = QComboBox()
        self.combo_method.setEditable(True)
        for m in METHODS:
            self.combo_method.addItem(m.keyword)
        f.addRow(tr("job.method"), self.combo_method)
        self.lbl_pno_preset = QLabel(tr("job.pno_preset"))
        self.combo_pno_preset = QComboBox()
        for p in PNO_PRESETS:
            self.combo_pno_preset.addItem(tr("job.pno_preset.default") if not p else p, p)
        f.addRow(self.lbl_pno_preset, self.combo_pno_preset)
        self.chk_topology_mol = QCheckBox(tr("job.surff.topology_mol"))
        self.chk_topology_mol.setToolTip(tr("job.surff.topology_mol_tip"))
        f.addRow(self.chk_topology_mol)
        self.combo_basis = QComboBox()
        self.combo_basis.setEditable(True)
        self.combo_basis.addItems(BASIS_SETS)
        f.addRow(tr("job.basis"), self.combo_basis)
        self.combo_disp = QComboBox()
        for d in DISPERSION:
            self.combo_disp.addItem(tr(f"job.disp.{d}") if d in ("auto", "none") else d, d)
        f.addRow(tr("job.dispersion"), self.combo_disp)
        solv_row = QHBoxLayout()
        self.combo_solv = QComboBox()
        for s in SOLVATION_MODELS:
            self.combo_solv.addItem(tr("job.solv.none") if s == "none" else s, s)
        self.combo_solvent = QComboBox()
        self.combo_solvent.setEditable(True)
        self.combo_solvent.addItems(SOLVENTS)
        self.chk_gsolv = QCheckBox(tr("job.gsolv"))
        solv_row.addWidget(self.combo_solv)
        solv_row.addWidget(self.combo_solvent, 1)
        solv_row.addWidget(self.chk_gsolv)
        f.addRow(tr("job.solvation"), solv_row)
        cm_row = QHBoxLayout()
        self.spin_charge = QSpinBox()
        self.spin_charge.setRange(-20, 20)
        self.spin_mult = QSpinBox()
        self.spin_mult.setRange(1, 15)
        cm_row.addWidget(QLabel(tr("job.charge")))
        cm_row.addWidget(self.spin_charge)
        cm_row.addSpacing(12)
        cm_row.addWidget(QLabel(tr("job.multiplicity")))
        cm_row.addWidget(self.spin_mult)
        cm_row.addStretch(1)
        f.addRow(cm_row)
        form_col.addWidget(basic)

        adv = QGroupBox(tr("job.group.advanced"))
        a = QFormLayout(adv)
        self.combo_scf = QComboBox()
        for s in SCF_CONVERGENCE:
            self.combo_scf.addItem(tr("job.default") if s == "default" else s, s)
        a.addRow(tr("job.scf"), self.combo_scf)
        self.combo_scf_solver = QComboBox()
        for s in SCF_SOLVERS:
            self.combo_scf_solver.addItem(tr("job.scf_solver.default") if not s else s, s)
        a.addRow(tr("job.scf_solver"), self.combo_scf_solver)
        self.combo_integral = QComboBox()
        for approx in INTEGRAL_APPROXIMATIONS:
            self.combo_integral.addItem(tr("job.default") if not approx else approx, approx)
        a.addRow(tr("job.integral"), self.combo_integral)
        self.chk_use_gpu = QCheckBox(tr("job.gpu.use"))
        a.addRow(self.chk_use_gpu)
        self.lbl_gpu_warn = QLabel(tr("iss.gpu_note"))
        self.lbl_gpu_warn.setWordWrap(True)
        self.lbl_gpu_warn.setStyleSheet("color:#b45309")
        self.lbl_gpu_warn.setVisible(False)
        a.addRow(self.lbl_gpu_warn)
        self.lbl_auxjk = QLabel(tr("job.gpu.auxjk"))
        self.combo_auxjk = QComboBox()
        self.combo_auxjk.setEditable(True)
        self.combo_auxjk.addItems(["def2/JK", "def2/JKsmall"])
        self.combo_auxjk.setToolTip(tr("job.gpu.auxjk_tip"))
        a.addRow(self.lbl_auxjk, self.combo_auxjk)
        self.combo_grid = QComboBox()
        for g in INTEGRATION_GRIDS:
            self.combo_grid.addItem(tr("job.default") if g == "default" else g, g)
        a.addRow(tr("job.grid"), self.combo_grid)
        self.combo_optconv = QComboBox()
        for c in OPT_CONVERGENCE:
            self.combo_optconv.addItem(tr("job.default") if c == "default" else c, c)
        self.combo_optconv.setToolTip(tr("job.opt_conv_tip"))
        a.addRow(tr("job.opt_conv"), self.combo_optconv)
        res_row = QHBoxLayout()
        self.spin_nprocs = QSpinBox()
        self.spin_nprocs.setRange(1, 512)
        self.spin_maxcore = QSpinBox()
        self.spin_maxcore.setRange(100, 1_000_000)
        self.spin_maxcore.setSingleStep(500)
        self.spin_maxcore.setSuffix(" MB")
        res_row.addWidget(QLabel(tr("job.nprocs")))
        res_row.addWidget(self.spin_nprocs)
        res_row.addSpacing(12)
        res_row.addWidget(QLabel(tr("job.maxcore")))
        res_row.addWidget(self.spin_maxcore)
        res_row.addStretch(1)
        a.addRow(res_row)
        self.edit_extra = QLineEdit()
        self.edit_extra.setPlaceholderText(tr("job.extra_placeholder"))
        a.addRow(tr("job.extra"), self.edit_extra)
        self.edit_blocks = QPlainTextEdit()
        mono_small = QFont("Consolas")
        mono_small.setStyleHint(QFont.StyleHint.Monospace)
        self.edit_blocks.setFont(mono_small)
        self.edit_blocks.setPlaceholderText(tr("job.extra_blocks_placeholder"))
        self.edit_blocks.setToolTip(tr("job.extra_blocks_tip"))
        self.edit_blocks.setFixedHeight(92)
        self.edit_blocks.setTabChangesFocus(True)
        a.addRow(tr("job.extra_blocks"), self.edit_blocks)
        self.edit_title = QLineEdit()
        a.addRow(tr("job.comment"), self.edit_title)
        form_col.addWidget(adv)

        self.grp_tddft = QGroupBox(tr("job.group.tddft"))
        t = QFormLayout(self.grp_tddft)
        self.spin_nroots = QSpinBox()
        self.spin_nroots.setRange(1, 100)
        t.addRow(tr("job.nroots"), self.spin_nroots)
        self.chk_triplets = QCheckBox(tr("job.triplets"))
        self.chk_tda = QCheckBox(tr("job.tda"))
        t.addRow(self.chk_triplets)
        t.addRow(self.chk_tda)
        form_col.addWidget(self.grp_tddft)

        # --- IRC
        self.grp_irc = QGroupBox(tr("job.group.irc"))
        ir = QFormLayout(self.grp_irc)
        self.combo_irc_dir = QComboBox()
        for d in IRC_DIRECTIONS:
            self.combo_irc_dir.addItem(tr(f"job.irc.dir.{d}"), d)
        ir.addRow(tr("job.irc.direction"), self.combo_irc_dir)
        self.spin_irc_iter = QSpinBox()
        self.spin_irc_iter.setRange(5, 1000)
        ir.addRow(tr("job.irc.maxiter"), self.spin_irc_iter)
        hrow = QHBoxLayout()
        self.edit_irc_hess = QLineEdit()
        self.edit_irc_hess.setPlaceholderText(tr("job.irc.hess_compute"))
        self.btn_irc_hess = QPushButton(tr("job.browse"))
        self.btn_irc_hess_clear = QPushButton(tr("job.clear"))
        hrow.addWidget(self.edit_irc_hess, 1)
        hrow.addWidget(self.btn_irc_hess)
        hrow.addWidget(self.btn_irc_hess_clear)
        form_col.addWidget(self.grp_irc)
        # initial Hessian (IRC and OptTS)
        self.grp_hess = QGroupBox(tr("job.group.hess"))
        hl = QFormLayout(self.grp_hess)
        hl.addRow(tr("job.irc.hessian"), hrow)
        form_col.addWidget(self.grp_hess)

        # thermochemistry conditions of frequency runs
        self.grp_thermo = QGroupBox(tr("job.group.thermo"))
        th = QFormLayout(self.grp_thermo)
        self.spin_thermo_t = QDoubleSpinBox()
        self.spin_thermo_t.setRange(1.0, 5000.0)
        self.spin_thermo_t.setDecimals(2)
        self.spin_thermo_t.setValue(298.15)
        self.spin_thermo_t.setSuffix(" K")
        self.spin_thermo_p = QDoubleSpinBox()
        self.spin_thermo_p.setRange(0.001, 1000.0)
        self.spin_thermo_p.setDecimals(3)
        self.spin_thermo_p.setValue(1.0)
        self.spin_thermo_p.setSuffix(" atm")
        th.addRow(tr("job.thermo.temp"), self.spin_thermo_t)
        th.addRow(tr("job.thermo.pressure"), self.spin_thermo_p)
        form_col.addWidget(self.grp_thermo)

        # a follow-up single point on the optimised structure ($new_job)
        self.grp_followup = QGroupBox(tr("job.group.followup"))
        fu = QFormLayout(self.grp_followup)
        self.edit_followup = QLineEdit()
        self.edit_followup.setPlaceholderText(tr("job.followup.placeholder"))
        self.edit_followup.setToolTip(tr("job.followup.tip"))
        fu.addRow(tr("job.followup.keywords"), self.edit_followup)
        form_col.addWidget(self.grp_followup)

        # --- NEB / DHS-TS
        self.grp_neb = QGroupBox(tr("job.group.neb"))
        nb = QFormLayout(self.grp_neb)
        self.lbl_neb_start = QLabel(tr("job.neb.start_is_current"))
        self.lbl_neb_start.setWordWrap(True)
        nb.addRow(self.lbl_neb_start)
        prow = QHBoxLayout()
        self.lbl_neb_product = QLabel(tr("job.neb.none"))
        self.btn_neb_product = QPushButton(tr("job.neb.choose"))
        prow.addWidget(self.lbl_neb_product, 1)
        prow.addWidget(self.btn_neb_product)
        nb.addRow(tr("job.neb.product"), prow)
        trow = QHBoxLayout()
        self.lbl_neb_ts = QLabel(tr("job.neb.none_optional"))
        self.btn_neb_ts = QPushButton(tr("job.neb.choose"))
        self.btn_neb_ts_clear = QPushButton(tr("job.clear"))
        trow.addWidget(self.lbl_neb_ts, 1)
        trow.addWidget(self.btn_neb_ts)
        trow.addWidget(self.btn_neb_ts_clear)
        self.lbl_neb_ts_label = QLabel(tr("job.neb.ts_guess"))
        nb.addRow(self.lbl_neb_ts_label, trow)
        self.spin_neb_images = QSpinBox()
        self.spin_neb_images.setRange(3, 50)
        self.lbl_neb_images = QLabel(tr("job.neb.images"))
        nb.addRow(self.lbl_neb_images, self.spin_neb_images)
        self.chk_neb_preopt = QCheckBox(tr("job.neb.preopt"))
        nb.addRow(self.chk_neb_preopt)
        self.chk_dhs_preopt = QCheckBox(tr("job.dhs.preopt"))
        nb.addRow(self.chk_dhs_preopt)
        form_col.addWidget(self.grp_neb)
        self._neb_product: Molecule | None = spec.neb_product
        self._neb_ts: Molecule | None = spec.neb_ts_guess

        # --- MD
        self.grp_md = QGroupBox(tr("job.group.md"))
        md = QFormLayout(self.grp_md)
        self.spin_md_temp = QDoubleSpinBox()
        self.spin_md_temp.setRange(1.0, 5000.0)
        self.spin_md_temp.setDecimals(1)
        self.spin_md_temp.setSuffix(" K")
        md.addRow(tr("job.md.temperature"), self.spin_md_temp)
        self.spin_md_dt = QDoubleSpinBox()
        self.spin_md_dt.setRange(0.05, 5.0)
        self.spin_md_dt.setDecimals(2)
        self.spin_md_dt.setSingleStep(0.25)
        self.spin_md_dt.setSuffix(" fs")
        md.addRow(tr("job.md.timestep"), self.spin_md_dt)
        self.spin_md_steps = QSpinBox()
        self.spin_md_steps.setRange(1, 10_000_000)
        self.spin_md_steps.setSingleStep(1000)
        md.addRow(tr("job.md.steps"), self.spin_md_steps)
        self.combo_md_thermo = QComboBox()
        for t in MD_THERMOSTATS:
            self.combo_md_thermo.addItem(tr(f"job.md.thermo.{t}"), t)
        md.addRow(tr("job.md.thermostat"), self.combo_md_thermo)
        self.spin_md_tau = QDoubleSpinBox()
        self.spin_md_tau.setRange(1.0, 10000.0)
        self.spin_md_tau.setDecimals(1)
        self.spin_md_tau.setSuffix(" fs")
        md.addRow(tr("job.md.timecon"), self.spin_md_tau)
        self.spin_md_stride = QSpinBox()
        self.spin_md_stride.setRange(1, 100000)
        md.addRow(tr("job.md.stride"), self.spin_md_stride)
        self.lbl_md_total = QLabel("")
        md.addRow(self.lbl_md_total)
        form_col.addWidget(self.grp_md)

        self.grp_scan = QGroupBox(tr("job.group.scan"))
        sc = QVBoxLayout(self.grp_scan)
        self.scan_table = QTableWidget(0, 4)
        self.scan_table.setHorizontalHeaderLabels(
            [tr("job.scan.atoms"), tr("job.scan.start"), tr("job.scan.end"), tr("job.scan.steps")]
        )
        self.scan_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.scan_table.setMaximumHeight(120)
        sc.addWidget(self.scan_table)
        sc_btns = QHBoxLayout()
        self.btn_scan_add = QPushButton(tr("job.scan.add_selected"))
        self.btn_scan_del = QPushButton(tr("job.remove"))
        sc_btns.addWidget(self.btn_scan_add)
        sc_btns.addWidget(self.btn_scan_del)
        sc.addLayout(sc_btns)
        form_col.addWidget(self.grp_scan)

        # --- multiscale: QM/QM2 (ONIOM) and QM/MM
        self.grp_ms = QGroupBox(tr("job.group.ms"))
        msl = QFormLayout(self.grp_ms)
        self.combo_ms = QComboBox()
        for key in MS_MODES:
            self.combo_ms.addItem(tr(f"job.ms.mode.{key or 'none'}"), key)
        msl.addRow(tr("job.ms.mode"), self.combo_ms)
        q2row = QHBoxLayout()
        self.combo_qm2 = QComboBox()
        for key in QM2_METHODS:
            self.combo_qm2.addItem(tr("job.ms.qm2.custom") if key == "CUSTOM" else key, key)
        self.edit_qm2_method = QLineEdit()
        self.edit_qm2_method.setPlaceholderText(tr("job.ms.qm2.method_ph"))
        self.edit_qm2_basis = QLineEdit()
        self.edit_qm2_basis.setPlaceholderText(tr("job.ms.qm2.basis_ph"))
        q2row.addWidget(self.combo_qm2)
        q2row.addWidget(self.edit_qm2_method, 1)
        q2row.addWidget(self.edit_qm2_basis, 1)
        self.lbl_qm2 = QLabel(tr("job.ms.qm2"))
        msl.addRow(self.lbl_qm2, q2row)
        qrow = QHBoxLayout()
        self.edit_qm_atoms = QLineEdit()
        self.edit_qm_atoms.setPlaceholderText(tr("job.ms.atoms_ph", example=self._example_ranges()))
        self.btn_qm_sel = QPushButton(tr("job.ms.use_selection"))
        qrow.addWidget(self.edit_qm_atoms, 1)
        qrow.addWidget(self.btn_qm_sel)
        msl.addRow(tr("job.ms.qm_atoms"), qrow)
        q2arow = QHBoxLayout()
        self.edit_qm2_atoms = QLineEdit()
        self.edit_qm2_atoms.setPlaceholderText(tr("job.ms.qm2_atoms_ph"))
        self.btn_qm2_sel = QPushButton(tr("job.ms.use_selection"))
        q2arow.addWidget(self.edit_qm2_atoms, 1)
        q2arow.addWidget(self.btn_qm2_sel)
        self.lbl_qm2_atoms = QLabel(tr("job.ms.qm2_atoms"))
        msl.addRow(self.lbl_qm2_atoms, q2arow)
        arow = QHBoxLayout()
        self.edit_active_atoms = QLineEdit()
        self.edit_active_atoms.setPlaceholderText(tr("job.ms.active_ph"))
        self.btn_active_sel = QPushButton(tr("job.ms.use_selection"))
        arow.addWidget(self.edit_active_atoms, 1)
        arow.addWidget(self.btn_active_sel)
        msl.addRow(tr("job.ms.active_atoms"), arow)
        trow = QHBoxLayout()
        self.chk_total = QCheckBox(tr("job.ms.total"))
        self.chk_total.setToolTip(tr("job.ms.total_tip"))
        self.spin_charge_total = QSpinBox()
        self.spin_charge_total.setRange(-50, 50)
        self.spin_mult_total = QSpinBox()
        self.spin_mult_total.setRange(1, 15)
        trow.addWidget(self.chk_total)
        trow.addWidget(self.spin_charge_total)
        trow.addWidget(self.spin_mult_total)
        trow.addStretch(1)
        msl.addRow(trow)
        frow = QHBoxLayout()
        self.edit_ff = QLineEdit()
        self.edit_ff.setPlaceholderText(tr("job.ms.ff_ph"))
        self.edit_ff.setToolTip(tr("job.ms.ff_tip"))
        self.btn_ff = QPushButton(tr("job.browse"))
        frow.addWidget(self.edit_ff, 1)
        frow.addWidget(self.btn_ff)
        msl.addRow(tr("job.ms.ff"), frow)
        self.combo_embed = QComboBox()
        self.combo_embed.addItem(tr("job.ms.embed.electrostatic"), "")
        self.combo_embed.addItem(tr("job.ms.embed.mechanical"), "mechanical")
        msl.addRow(tr("job.ms.embedding"), self.combo_embed)
        self.lbl_ms = QLabel("")
        self.lbl_ms.setWordWrap(True)
        self.lbl_ms.setStyleSheet("color:#475569")
        msl.addRow(self.lbl_ms)
        form_col.addWidget(self.grp_ms)

        self.grp_cons = QGroupBox(tr("job.group.constraints"))
        cs = QVBoxLayout(self.grp_cons)
        self.lbl_cons = QLabel("")
        self.lbl_cons.setWordWrap(True)
        cs.addWidget(self.lbl_cons)
        cs_btns = QHBoxLayout()
        self.btn_cons_add = QPushButton(tr("job.cons.add_selected"))
        self.btn_cons_clear = QPushButton(tr("job.cons.clear"))
        cs_btns.addWidget(self.btn_cons_add)
        cs_btns.addWidget(self.btn_cons_clear)
        cs.addLayout(cs_btns)
        form_col.addWidget(self.grp_cons)
        form_col.addStretch(1)
        # the form is taller than many screens (1032 px usable on a 1080p laptop): scroll it, keep the
        # preview and the buttons in view
        self._form_scroll = QScrollArea()
        self._form_scroll.setWidgetResizable(True)
        self._form_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._form_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._form_scroll.setWidget(form_host)
        self._form_scroll.setMinimumWidth(form_host.minimumSizeHint().width()
                                          + self._form_scroll.verticalScrollBar().sizeHint().width() + 4)
        split.addWidget(self._form_scroll)

        # ---------------------------------------------------------------- preview
        prev_host = QWidget()
        pv = QVBoxLayout(prev_host)
        pv.setContentsMargins(6, 0, 0, 0)
        pv_head = QHBoxLayout()
        pv_head.addWidget(QLabel(tr("job.preview")))
        pv_head.addStretch(1)
        self.chk_edit_text = QCheckBox(tr("job.edit_text"))
        self.chk_edit_text.setToolTip(tr("job.edit_text_tip"))
        pv_head.addWidget(self.chk_edit_text)
        pv.addLayout(pv_head)
        self.lbl_orca_version = QLabel("")
        self.lbl_orca_version.setStyleSheet("color:#334155;")
        pv.addWidget(self.lbl_orca_version)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.preview.setFont(mono)
        pv.addWidget(self.preview, 1)
        self.lbl_issues = QLabel("")
        self.lbl_issues.setWordWrap(True)
        self.lbl_issues.setTextFormat(Qt.TextFormat.RichText)
        pv.addWidget(self.lbl_issues)
        self.lbl_notes = QLabel("")
        self.lbl_notes.setWordWrap(True)
        self.lbl_notes.setStyleSheet("color:#475569")
        pv.addWidget(self.lbl_notes)
        self._form_host = form_host
        split.addWidget(prev_host)
        split.setSizes([480, 600])

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.btn_save = QPushButton(tr("job.save"))
        self.btn_run = QPushButton(tr("job.save_run"))
        self.btn_run.setVisible(can_run)
        self.btn_remote = QPushButton(tr("job.save_remote"))
        self.btn_remote.setToolTip(tr("job.save_remote_tip"))
        self.btn_remote.setVisible(can_run)
        self.btn_close = QPushButton(tr("job.close"))
        btns.addWidget(self.btn_save)
        btns.addWidget(self.btn_run)
        btns.addWidget(self.btn_remote)
        btns.addWidget(self.btn_close)
        root.addLayout(btns)

        self._constraints: list[Constraint] = list(spec.constraints)
        #: tooltips the SURFF rule replaces and gives back (the dynamic ones are set again on each refresh)
        self._base_tooltips = {id(c): c.toolTip() for c in (self.combo_scf, self.combo_scf_solver, self.combo_integral,
                                                              self.combo_grid, self.combo_optconv, self.combo_auxjk)}
        self._load_spec(spec)

        for w in (self.combo_task, self.combo_pno_preset, self.combo_disp, self.combo_solv, self.combo_scf,
                  self.combo_scf_solver, self.combo_integral, self.combo_grid, self.combo_optconv, self.combo_orca,
                  self.combo_target_version):
            w.currentIndexChanged.connect(self._refresh)
        self.edit_blocks.textChanged.connect(self._refresh)
        self.chk_edit_text.toggled.connect(self._on_edit_text)
        self._fill_templates()
        self.combo_tpl.activated.connect(self._on_template)
        self.combo_tpl.currentIndexChanged.connect(self._update_template_buttons)
        self.btn_tpl_save.clicked.connect(self._save_template)
        self.btn_tpl_delete.clicked.connect(self._delete_template)
        self.btn_read_inp.clicked.connect(self._read_inp)
        if initial_notes:
            self._show_notes(initial_notes)
        for w in (self.combo_method, self.combo_solvent):
            w.currentTextChanged.connect(self._refresh)
        self.combo_basis.currentTextChanged.connect(self._on_basis_changed)
        self.chk_use_gpu.toggled.connect(self._refresh)
        self.chk_gsolv.toggled.connect(self._refresh)
        self.chk_topology_mol.toggled.connect(self._refresh)
        self.combo_auxjk.currentTextChanged.connect(self._on_auxjk_changed)
        for w in (self.spin_charge, self.spin_mult, self.spin_nprocs, self.spin_maxcore, self.spin_nroots):
            w.valueChanged.connect(self._refresh)
        for w in (self.chk_triplets, self.chk_tda):
            w.toggled.connect(self._refresh)
        for w in (self.edit_extra, self.edit_title, self.edit_irc_hess, self.edit_followup):
            w.textChanged.connect(self._refresh)
        for w in (self.spin_thermo_t, self.spin_thermo_p):
            w.valueChanged.connect(self._refresh)
        for w in (self.combo_irc_dir, self.combo_md_thermo):
            w.currentIndexChanged.connect(self._refresh)
        for w in (self.spin_irc_iter, self.spin_neb_images, self.spin_md_temp, self.spin_md_dt, self.spin_md_steps,
                  self.spin_md_tau, self.spin_md_stride):
            w.valueChanged.connect(self._refresh)
        self.chk_neb_preopt.toggled.connect(self._refresh)
        self.chk_dhs_preopt.toggled.connect(self._refresh)
        self.btn_irc_hess.clicked.connect(self._choose_hessian)
        self.btn_irc_hess_clear.clicked.connect(lambda: self.edit_irc_hess.clear())
        self.btn_neb_product.clicked.connect(lambda: self._choose_structure("product"))
        self.btn_neb_ts.clicked.connect(lambda: self._choose_structure("ts"))
        self.btn_neb_ts_clear.clicked.connect(lambda: self.set_neb_structure("ts", None))
        self.scan_table.itemChanged.connect(self._refresh)
        self.btn_scan_add.clicked.connect(self._add_scan_from_selection)
        self.btn_scan_del.clicked.connect(self._remove_scan_row)
        self.btn_cons_add.clicked.connect(self._add_constraint_from_selection)
        self.btn_cons_clear.clicked.connect(self._clear_constraints)
        for w in (self.combo_ms, self.combo_qm2, self.combo_embed):
            w.currentIndexChanged.connect(self._refresh)
        for w in (self.edit_qm2_method, self.edit_qm2_basis, self.edit_qm_atoms, self.edit_qm2_atoms,
                  self.edit_active_atoms, self.edit_ff):
            w.textChanged.connect(self._refresh)
        for w in (self.spin_charge_total, self.spin_mult_total):
            w.valueChanged.connect(self._refresh)
        self.chk_total.toggled.connect(self._refresh)
        self.btn_qm_sel.clicked.connect(lambda: self._atoms_from_selection(self.edit_qm_atoms))
        self.btn_active_sel.clicked.connect(lambda: self._atoms_from_selection(self.edit_active_atoms))
        self.btn_qm2_sel.clicked.connect(lambda: self._atoms_from_selection(self.edit_qm2_atoms))
        self.btn_ff.clicked.connect(self._choose_ff)
        self.btn_save.clicked.connect(lambda: self._save(run=False))
        self.btn_run.clicked.connect(lambda: self._save(run=True))
        self.btn_remote.clicked.connect(lambda: self._save(run=False, remote=True))
        self.btn_close.clicked.connect(self.reject)
        self._refresh()

    # ------------------------------------------------------------------ ORCA target selection
    def _fit_to_screen(self) -> None:
        """Default size 1180 x 860, but never larger than the screen's usable area."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        self.resize(min(1180, max(600, avail.width() - 40)), min(860, max(480, avail.height() - 60)))

    def _populate_orca_combo(self, *, default_orca: str = "", last_orca: str = "", initial_remote: str = "") -> None:
        self.combo_orca.clear()
        unknown = tr("job.orca.version_unknown")
        for inst in self._orca_installs:
            name = inst.name.strip() or tr("settings.orca.unnamed")
            ver = inst.version.strip() or unknown
            self.combo_orca.addItem(f"{name} ({ver})", f"local:{inst.id}")
        for prof in self._remote_profiles:
            ver = prof.orca_version.strip() or unknown
            self.combo_orca.addItem(tr("job.orca.remote_item", name=prof.name, ver=ver), f"remote:{prof.id}")

        sel_idx = -1
        if initial_remote:
            for i in range(self.combo_orca.count()):
                data = str(self.combo_orca.itemData(i) or "")
                if data.startswith("remote:"):
                    item_id = data.split(":", 1)[1]
                    prof = next((p for p in self._remote_profiles if p.id == item_id), None)
                    if prof is not None and (prof.id == initial_remote or prof.name == initial_remote):
                        sel_idx = i
                        break
        if sel_idx < 0 and last_orca:
            sel_idx = self.combo_orca.findData(f"local:{last_orca}")
        if sel_idx < 0 and default_orca:
            sel_idx = self.combo_orca.findData(f"local:{default_orca}")
        if sel_idx < 0 and self.combo_orca.count() > 0:
            sel_idx = 0
        if sel_idx >= 0:
            self.combo_orca.setCurrentIndex(sel_idx)

    @property
    def selected_orca_id(self) -> str:
        """Selected local ORCA installation id, or ``""`` when none or a remote server is selected."""
        if self.combo_orca.count() > 0:
            data = str(self.combo_orca.currentData() or "")
            if data.startswith("local:"):
                return data.split(":", 1)[1]
        return ""

    @property
    def selected_remote_profile(self) -> RemoteProfile | None:
        """Selected remote server profile, or None when a local install / manual target is active."""
        if self.combo_orca.count() > 0:
            data = str(self.combo_orca.currentData() or "")
            if data.startswith("remote:"):
                rid = data.split(":", 1)[1]
                return next((p for p in self._remote_profiles if p.id == rid), None)
        return None

    @property
    def selected_remote_name(self) -> str:
        prof = self.selected_remote_profile
        return prof.name if prof is not None else ""

    @property
    def target_orca_version(self) -> str:
        return self._resolved_orca_version

    def _update_orca_target_ui(self) -> None:
        has_choices = self.combo_orca.count() > 0
        self.lbl_run_with.setVisible(has_choices)
        self.combo_orca.setVisible(has_choices)

        if not has_choices:
            show_target = True
            ver = str(self.combo_target_version.currentData() or "7")
            label = tr("job.orca.written_for", v=ver)
        else:
            data = str(self.combo_orca.currentData() or "")
            detected = ""
            if data.startswith("local:"):
                lid = data.split(":", 1)[1]
                inst = next((i for i in self._orca_installs if i.id == lid), None)
                detected = inst.version.strip() if inst is not None else ""
            elif data.startswith("remote:"):
                rid = data.split(":", 1)[1]
                prof = next((p for p in self._remote_profiles if p.id == rid), None)
                detected = prof.orca_version.strip() if prof is not None else ""
            if detected:
                show_target = False
                ver = detected
                label = tr("job.orca.written_for", v=ver)
            else:
                show_target = True
                ver = str(self.combo_target_version.currentData() or "7")
                label = tr("job.orca.written_for_unknown", v=ver)

        self.lbl_target_version.setVisible(show_target)
        self.combo_target_version.setVisible(show_target)
        self.combo_target_version.setEnabled(show_target)
        self.lbl_orca_version.setText(label)
        self._resolved_orca_version = ver

    # ------------------------------------------------------------------ spec <-> form
    def _load_spec(self, spec: JobSpec) -> None:
        self._building = True
        try:
            self.combo_task.setCurrentIndex(max(0, self.combo_task.findData(spec.task)))
            self.combo_method.setCurrentText(spec.method)
            self.combo_pno_preset.setCurrentIndex(max(0, self.combo_pno_preset.findData(spec.pno_preset)))
            self.chk_topology_mol.setChecked(spec.topology_from_mol)
            self.combo_basis.setCurrentText(spec.basis)
            self.combo_disp.setCurrentIndex(max(0, self.combo_disp.findData(spec.dispersion)))
            self.combo_solv.setCurrentIndex(max(0, self.combo_solv.findData(spec.solvation)))
            self.combo_solvent.setCurrentText(spec.solvent)
            self.chk_gsolv.setChecked(spec.gsolv)
            self.spin_charge.setValue(spec.charge)
            self.spin_mult.setValue(spec.multiplicity)
            self.combo_scf.setCurrentIndex(max(0, self.combo_scf.findData(spec.scf)))
            self.combo_scf_solver.setCurrentIndex(max(0, self.combo_scf_solver.findData(spec.scf_solver)))
            self.combo_integral.setCurrentIndex(max(0, self.combo_integral.findData(spec.integral)))
            self._integral_before_gpu = spec.integral
            self._gpu_was_on = False
            self.chk_use_gpu.setChecked(spec.use_gpu)
            default_jk = default_auxjk(spec.basis)
            auxjk = spec.auxjk.strip()
            self.combo_auxjk.setCurrentText(auxjk or default_jk)
            self._auxjk_custom = bool(auxjk) and auxjk != default_jk
            self.combo_grid.setCurrentIndex(max(0, self.combo_grid.findData(spec.grid)))
            self.combo_optconv.setCurrentIndex(max(0, self.combo_optconv.findData(spec.opt_convergence)))
            self.edit_blocks.setPlainText(spec.extra_blocks)
            self.spin_nprocs.setValue(spec.nprocs)
            self.spin_maxcore.setValue(spec.maxcore_mb)
            self.spin_nroots.setValue(spec.nroots)
            self.chk_triplets.setChecked(spec.triplets)
            self.chk_tda.setChecked(spec.tda)
            self.edit_extra.setText(spec.extra_keywords)
            self.edit_title.setText(spec.title)
            self.combo_irc_dir.setCurrentIndex(max(0, self.combo_irc_dir.findData(spec.irc_direction)))
            self.spin_irc_iter.setValue(spec.irc_maxiter)
            self.edit_irc_hess.setText(spec.irc_hess_file or self._default_hess())
            self.spin_thermo_t.setValue(spec.freq_temperature)
            self.spin_thermo_p.setValue(spec.freq_pressure)
            self.edit_followup.setText(spec.followup)
            self._trailing = spec.trailing
            self.spin_neb_images.setValue(spec.neb_images)
            self.chk_neb_preopt.setChecked(spec.neb_preopt_ends)
            self.chk_dhs_preopt.setChecked(spec.dhs_preopt_ends)
            self.spin_md_temp.setValue(spec.md_temperature_k)
            self.spin_md_dt.setValue(spec.md_timestep_fs)
            self.spin_md_steps.setValue(spec.md_steps)
            self.combo_md_thermo.setCurrentIndex(max(0, self.combo_md_thermo.findData(spec.md_thermostat)))
            self.spin_md_tau.setValue(spec.md_timecon_fs)
            self.spin_md_stride.setValue(spec.md_dump_stride)
            self.combo_ms.setCurrentIndex(max(0, self.combo_ms.findData(spec.multiscale)))
            self.combo_qm2.setCurrentIndex(max(0, self.combo_qm2.findData(spec.qm2_method.upper())))
            self.edit_qm2_method.setText(spec.qm2_custom_method)
            self.edit_qm2_basis.setText(spec.qm2_custom_basis)
            self.edit_qm_atoms.setText(format_user_ranges(spec.qm_atoms, self._base))
            self.edit_active_atoms.setText(format_user_ranges(spec.active_atoms, self._base))
            self.edit_qm2_atoms.setText(format_user_ranges(spec.qm2_atoms, self._base))
            self.chk_total.setChecked(spec.charge_total is not None or spec.mult_total is not None)
            self.spin_charge_total.setValue(spec.charge_total if spec.charge_total is not None else spec.charge)
            self.spin_mult_total.setValue(spec.mult_total if spec.mult_total is not None else spec.multiplicity)
            self.edit_ff.setText(spec.ff_file)
            self.combo_embed.setCurrentIndex(max(0, self.combo_embed.findData(spec.embedding)))
            self.scan_table.setRowCount(0)
            for scn in spec.scans:
                self._append_scan_row(scn)
            self._constraints = list(spec.constraints)
            if spec.neb_product is not None or spec.neb_ts_guess is not None:
                self._neb_product, self._neb_ts = spec.neb_product, spec.neb_ts_guess
            if self._neb_product is not None and self.lbl_neb_product.text() == tr("job.neb.none"):
                self.lbl_neb_product.setText(
                    tr("job.neb.loaded", name=tr("job.neb.product"), n=self._neb_product.natoms)
                )
            if self._neb_ts is not None and self.lbl_neb_ts.text() == tr("job.neb.none_optional"):
                self.lbl_neb_ts.setText(tr("job.neb.loaded", name=tr("job.neb.ts_guess"), n=self._neb_ts.natoms))
        finally:
            self._building = False

    def spec(self) -> JobSpec:
        """Current form contents as a :class:`JobSpec`."""
        return JobSpec(
            task=str(self.combo_task.currentData()),
            method=self.combo_method.currentText().strip(),
            basis=self.combo_basis.currentText().strip(),
            dispersion=str(self.combo_disp.currentData()),
            solvation=str(self.combo_solv.currentData()) if self.combo_solv.isEnabled() else "none",
            solvent=self.combo_solvent.currentText().strip(),
            gsolv=self.chk_gsolv.isEnabled() and self.chk_gsolv.isChecked(),
            charge=self.spin_charge.value(),
            multiplicity=self.spin_mult.value(),
            scf=str(self.combo_scf.currentData()),
            scf_solver=str(self.combo_scf_solver.currentData() or "") if self.combo_scf_solver.isEnabled() else "",
            integral=str(self.combo_integral.currentData() or ""),
            pno_preset=str(self.combo_pno_preset.currentData() or "") if self.combo_pno_preset.isEnabled() else "",
            grid=str(self.combo_grid.currentData()),
            opt_convergence=str(self.combo_optconv.currentData()),
            nprocs=self.spin_nprocs.value(),
            maxcore_mb=self.spin_maxcore.value(),
            nroots=self.spin_nroots.value(),
            triplets=self.chk_triplets.isChecked(),
            tda=self.chk_tda.isChecked(),
            scans=self._scans_from_table(),
            constraints=list(self._constraints),
            extra_keywords=self.edit_extra.text(),
            extra_blocks=self.edit_blocks.toPlainText(),
            title=self.edit_title.text(),
            irc_direction=str(self.combo_irc_dir.currentData()),
            irc_maxiter=self.spin_irc_iter.value(),
            irc_hess_file=self.edit_irc_hess.text().strip(),
            freq_temperature=self.spin_thermo_t.value(),
            freq_pressure=self.spin_thermo_p.value(),
            followup=self.edit_followup.text().strip(),
            trailing=getattr(self, "_trailing", ""),
            neb_product=self._neb_product,
            neb_ts_guess=self._neb_ts,
            neb_images=self.spin_neb_images.value(),
            neb_preopt_ends=self.chk_neb_preopt.isChecked(),
            dhs_preopt_ends=self.chk_dhs_preopt.isChecked(),
            md_temperature_k=self.spin_md_temp.value(),
            md_timestep_fs=self.spin_md_dt.value(),
            md_steps=self.spin_md_steps.value(),
            md_thermostat=str(self.combo_md_thermo.currentData()),
            md_timecon_fs=self.spin_md_tau.value(),
            md_dump_stride=self.spin_md_stride.value(),
            orca_version=self._resolved_orca_version,
            use_gpu=self.chk_use_gpu.isEnabled() and self.chk_use_gpu.isChecked(),
            auxjk=self.combo_auxjk.currentText().strip() if self._auxjk_custom else "",
            topology_from_mol=self.chk_topology_mol.isEnabled() and self.chk_topology_mol.isChecked(),
            **self._ms_fields(),
        )

    def _ms_fields(self) -> dict:
        mode = str(self.combo_ms.currentData() or "")
        if not mode:
            return {}
        total = self.chk_total.isChecked()
        return dict(multiscale=mode, qm2_method=str(self.combo_qm2.currentData()),
                    qm2_custom_method=self.edit_qm2_method.text().strip(),
                    qm2_custom_basis=self.edit_qm2_basis.text().strip(),
                    qm_atoms=self._ranges(self.edit_qm_atoms), active_atoms=self._ranges(self.edit_active_atoms),
                    qm2_atoms=self._ranges(self.edit_qm2_atoms),
                    charge_total=self.spin_charge_total.value() if total else None,
                    mult_total=self.spin_mult_total.value() if total else None,
                    ff_file=self.edit_ff.text().strip(), embedding=str(self.combo_embed.currentData() or ""))

    def _ranges(self, edit: QLineEdit) -> list[int]:
        try:
            return parse_user_ranges(edit.text(), self._base)
        except ValueError:
            return []

    def _example_ranges(self) -> str:
        return format_user_ranges([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 14], self._base)

    def _atoms_label(self, atoms: list[int], limit: int = 12) -> str:
        """``O3 H4 H5`` – the atoms as on screen (symbol + number), shortened after ``limit``."""
        syms = self._mol.symbols if self._mol is not None else []
        parts = [f"{syms[i]}{i + self._base}" for i in atoms[:limit] if 0 <= i < len(syms)]
        more = len(atoms) - limit
        return " ".join(parts) + (f" … (+{more})" if more > 0 else "")

    def _atoms_from_selection(self, edit: QLineEdit) -> None:
        atoms = list(self._selected_atoms())
        if not atoms:
            QMessageBox.information(self, tr("job.title"), tr("job.ms.need_selection"))
            return
        edit.setText(format_user_ranges(atoms, self._base))

    def _choose_ff(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("job.ms.ff"), str(self._default_dir),
                                              tr("job.ms.ff_filter"))
        if path:
            self.edit_ff.setText(path)

    def input_text(self) -> str:
        return self.preview.toPlainText()

    # ------------------------------------------------------------------ scans & constraints
    def _append_scan_row(self, scn: ScanCoordinate) -> None:
        r = self.scan_table.rowCount()
        self.scan_table.insertRow(r)
        for col, text in enumerate(
            (" ".join(str(x + self._base) for x in scn.atoms), f"{scn.start:g}", f"{scn.end:g}", str(scn.steps))
        ):
            self.scan_table.setItem(r, col, QTableWidgetItem(text))

    def _scans_from_table(self) -> list[ScanCoordinate]:
        out: list[ScanCoordinate] = []
        for r in range(self.scan_table.rowCount()):
            try:
                atoms = tuple(int(t) - self._base
                              for t in self.scan_table.item(r, 0).text().replace(",", " ").split())
                out.append(ScanCoordinate(atoms, float(self.scan_table.item(r, 1).text()),
                                          float(self.scan_table.item(r, 2).text()),
                                          int(self.scan_table.item(r, 3).text())))
            except (AttributeError, ValueError):
                continue
        return out

    def _current_value(self, atoms: list[int]) -> float:
        m = self._mol
        if len(atoms) == 2:
            return m.distance(*atoms)
        if len(atoms) == 3:
            return m.angle(*atoms)
        return m.dihedral(*atoms)

    def _add_scan_from_selection(self) -> None:
        atoms = list(self._selected_atoms())
        if len(atoms) not in (2, 3, 4):
            QMessageBox.information(self, tr("job.title"), tr("job.need_selection"))
            return
        v = self._current_value(atoms)
        width = 0.3 if len(atoms) == 2 else 60.0
        self._building = True
        self._append_scan_row(ScanCoordinate(tuple(atoms), round(v, 3), round(v + width, 3), 7))
        self._building = False
        if self.combo_task.currentData() != "scan":
            self.combo_task.setCurrentIndex(self.combo_task.findData("scan"))
        self._refresh()

    def _remove_scan_row(self) -> None:
        r = self.scan_table.currentRow()
        if r >= 0:
            self.scan_table.removeRow(r)
            self._refresh()

    def _add_constraint_from_selection(self) -> None:
        atoms = list(self._selected_atoms())
        if not 1 <= len(atoms) <= 4:
            QMessageBox.information(self, tr("job.title"), tr("job.need_selection_cons"))
            return
        self._constraints.append(Constraint(tuple(atoms)))
        self._refresh()

    def _clear_constraints(self) -> None:
        self._constraints.clear()
        self._refresh()

    # ------------------------------------------------------------------ IRC / NEB inputs
    def _default_hess(self) -> str:
        """The Hessian of the file on screen (e.g. an OptTS + Freq run), if there is one."""
        cand = self._default_dir / f"{self._default_stem}.hess"
        return str(cand) if cand.is_file() else ""

    def _choose_hessian(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("job.irc.hessian"), str(self._default_dir),
                                              tr("job.hess_filter"))
        if path:
            self.edit_irc_hess.setText(path)

    def _choose_structure(self, which: str) -> None:
        from orcanvas.io.registry import SUPPORTED_EXTENSIONS, load_file

        filt = tr("job.structure_filter", ext=" ".join(f"*{e}" for e in SUPPORTED_EXTENSIONS))
        path, _ = QFileDialog.getOpenFileName(self, tr("job.neb.choose"), str(self._default_dir), filt)
        if not path:
            return
        try:
            doc = load_file(path)
        except Exception as exc:  # noqa: BLE001 - shown to the user
            QMessageBox.warning(self, tr("job.title"), tr("app.open_error_body", path=path, error=exc))
            return
        if doc.molecule is None:
            return
        self.set_neb_structure(which, doc.molecule.copy(), Path(path).name)

    def set_neb_structure(self, which: str, mol: Molecule | None, label: str = "") -> None:
        if which == "product":
            self._neb_product = mol
            self.lbl_neb_product.setText(tr("job.neb.loaded", name=label, n=mol.natoms) if mol else tr("job.neb.none"))
        else:
            self._neb_ts = mol
            self.lbl_neb_ts.setText(tr("job.neb.loaded", name=label, n=mol.natoms) if mol
                                    else tr("job.neb.none_optional"))
        self._refresh()

    def _on_basis_changed(self, basis: str) -> None:
        if self._building:
            return
        if not self._auxjk_custom:
            self.combo_auxjk.blockSignals(True)
            self.combo_auxjk.setCurrentText(default_auxjk(basis))
            self.combo_auxjk.blockSignals(False)
        self._refresh()

    def _on_auxjk_changed(self, text: str) -> None:
        if self._building:
            return
        cleaned = text.strip()
        self._auxjk_custom = bool(cleaned) and cleaned != default_auxjk(self.combo_basis.currentText())
        self._refresh()

    # ------------------------------------------------------------------ refresh / save
    def _refresh(self) -> None:
        if self._building:
            return
        self._update_orca_target_ui()
        dhs_allowed = available("dhs", target_major(self._resolved_orca_version))
        dhs_idx = self.combo_task.findData("dhs_ts")
        if dhs_idx >= 0:
            task_model = self.combo_task.model()
            task_item = task_model.item(dhs_idx) if hasattr(task_model, "item") else None
            if task_item is not None:
                task_item.setEnabled(dhs_allowed)
                task_item.setToolTip("" if dhs_allowed else tr("iss.dhs_needs_orca7"))
        surff_allowed = available("surff", target_major(self._resolved_orca_version))
        surff_idx = self.combo_method.findText("SURFF", Qt.MatchFlag.MatchFixedString)
        if surff_idx >= 0:
            method_model = self.combo_method.model()
            method_item = method_model.item(surff_idx) if hasattr(method_model, "item") else None
            if method_item is not None:
                method_item.setEnabled(surff_allowed)
                method_item.setToolTip("" if surff_allowed else tr("iss.surff_needs_orca7"))
        smartscf_allowed = available("smartscf", target_major(self._resolved_orca_version))
        self.combo_scf_solver.setEnabled(smartscf_allowed)
        if smartscf_allowed:
            self.combo_scf_solver.setToolTip("")
        else:
            self.combo_scf_solver.setToolTip(tr("iss.smartscf_needs_orca7"))
            if self.combo_scf_solver.currentIndex() != 0:
                self.combo_scf_solver.blockSignals(True)
                self.combo_scf_solver.setCurrentIndex(0)
                self.combo_scf_solver.blockSignals(False)
        g_errs = gpu_errors(self.combo_method.currentText().strip(), self._resolved_orca_version)
        gpu_allowed = not g_errs
        self.chk_use_gpu.setEnabled(gpu_allowed)
        if gpu_allowed:
            self.chk_use_gpu.setToolTip("")
        else:
            self.chk_use_gpu.setToolTip("\n".join(tr("iss." + code, **params) for code, params in g_errs))
            if self.chk_use_gpu.isChecked():
                self.chk_use_gpu.blockSignals(True)
                self.chk_use_gpu.setChecked(False)
                self.chk_use_gpu.blockSignals(False)
        gpu_on = gpu_allowed and self.chk_use_gpu.isChecked()
        if gpu_on:
            if not self._gpu_was_on:
                self._integral_before_gpu = str(self.combo_integral.currentData() or "")
                self._gpu_was_on = True
            idx = self.combo_integral.findData("RI-JK")
            if idx >= 0 and self.combo_integral.currentIndex() != idx:
                self.combo_integral.blockSignals(True)
                self.combo_integral.setCurrentIndex(idx)
                self.combo_integral.blockSignals(False)
            self.combo_integral.setEnabled(False)
            self.combo_integral.setToolTip(tr("job.integral.gpu_tip"))
        else:
            if self._gpu_was_on:
                self._gpu_was_on = False
                idx = max(0, self.combo_integral.findData(self._integral_before_gpu))
                if self.combo_integral.currentIndex() != idx:
                    self.combo_integral.blockSignals(True)
                    self.combo_integral.setCurrentIndex(idx)
                    self.combo_integral.blockSignals(False)
            self.combo_integral.setEnabled(True)
            self.combo_integral.setToolTip("")
        rijk_on = gpu_on or str(self.combo_integral.currentData() or "") == "RI-JK"
        self.combo_auxjk.setEnabled(rijk_on)
        self.lbl_gpu_warn.setVisible(gpu_on)
        dlpno_on = is_dlpno_method(self.combo_method.currentText().strip())
        self.lbl_pno_preset.setVisible(dlpno_on)
        self.combo_pno_preset.setVisible(dlpno_on)
        self.combo_pno_preset.setEnabled(dlpno_on)
        ms_mode = str(self.combo_ms.currentData() or "")
        mult_total = self.spin_mult_total.value() if (ms_mode and self.chk_total.isChecked()) else None
        pno_errs = pno2026_errors(
            self._resolved_orca_version,
            self.spin_mult.value(),
            multiscale=ms_mode,
            mult_total=mult_total,
        )
        pno2026_allowed = not pno_errs
        pno2026_tip = "\n".join(tr("iss." + code, **params) for code, params in pno_errs)
        pno_model = self.combo_pno_preset.model()
        for idx in range(self.combo_pno_preset.count()):
            val = str(self.combo_pno_preset.itemData(idx) or "")
            if is_pno2026_preset(val):
                item = pno_model.item(idx) if hasattr(pno_model, "item") else None
                if item is not None:
                    item.setEnabled(pno2026_allowed)
                    item.setToolTip("" if pno2026_allowed else pno2026_tip)
        self.combo_pno_preset.setToolTip("" if pno2026_allowed else pno2026_tip)
        if not pno2026_allowed and is_pno2026_preset(str(self.combo_pno_preset.currentData() or "")):
            self.combo_pno_preset.blockSignals(True)
            self.combo_pno_preset.setCurrentIndex(0)
            self.combo_pno_preset.blockSignals(False)
        surff_on = is_surff_method(self.combo_method.currentText().strip())
        self.chk_topology_mol.setVisible(surff_on)
        self.chk_topology_mol.setEnabled(surff_on)
        self.combo_solv.setEnabled(not surff_on)
        # a force field has no SCF: grey out what would not be written (and reset it to the default)
        for combo in (self.combo_scf, self.combo_scf_solver, self.combo_integral, self.combo_grid,
                      self.combo_optconv, self.combo_auxjk):
            if surff_on:
                if combo.currentIndex() != 0 and combo is not self.combo_auxjk:
                    combo.blockSignals(True)
                    combo.setCurrentIndex(0)
                    combo.blockSignals(False)
                combo.setEnabled(False)
                combo.setToolTip(tr("job.surff_no_scf_tip"))
            elif combo.toolTip() == tr("job.surff_no_scf_tip"):
                combo.setToolTip(self._base_tooltips.get(id(combo), ""))
        # the others are enabled or not by the rules above (and the task, for the optimisation criteria)
        self.combo_scf.setEnabled(not surff_on)
        self.combo_grid.setEnabled(not surff_on)
        gs_errs = gsolv_errors(
            orca_version=self._resolved_orca_version,
            solvation=str(self.combo_solv.currentData() or "none") if not surff_on else "none",
            solvent=self.combo_solvent.currentText().strip(),
            task=str(self.combo_task.currentData() or "sp"),
            method=self.combo_method.currentText().strip(),
            multiscale=ms_mode,
            extra_blocks=self.edit_blocks.toPlainText(),
        )
        gsolv_allowed = not gs_errs
        self.chk_gsolv.setEnabled(gsolv_allowed)
        if gsolv_allowed:
            self.chk_gsolv.setToolTip("")
        else:
            self.chk_gsolv.setToolTip("\n".join(tr("iss." + code, **params) for code, params in gs_errs))
            if self.chk_gsolv.isChecked():
                self.chk_gsolv.blockSignals(True)
                self.chk_gsolv.setChecked(False)
                self.chk_gsolv.blockSignals(False)
        spec = self.spec()
        info = METHOD_BY_KEYWORD.get(spec.method.upper())
        composite = info.composite if info is not None else False
        self.combo_basis.setEnabled(not composite)
        self.combo_disp.setEnabled(not composite)
        self.combo_solvent.setEnabled(not surff_on and spec.solvation != "none")
        self.grp_tddft.setVisible(spec.task == "tddft")
        self.grp_scan.setVisible(spec.task == "scan")
        self.grp_irc.setVisible(spec.task == "irc")
        self.grp_hess.setVisible(spec.task in ("irc", "optts_freq"))
        self.grp_thermo.setVisible(spec.task in FREQ_TASKS)
        self.grp_followup.setVisible(spec.task in FOLLOWUP_TASKS)
        is_neb = spec.task in ("neb_ts", "neb_ci")
        is_dhs = spec.task == "dhs_ts"
        self.grp_neb.setVisible(is_neb or is_dhs)
        self.grp_neb.setTitle(tr("job.group.dhs") if is_dhs else tr("job.group.neb"))
        for w in (
            self.lbl_neb_ts_label,
            self.lbl_neb_ts,
            self.btn_neb_ts,
            self.btn_neb_ts_clear,
            self.lbl_neb_images,
            self.spin_neb_images,
            self.chk_neb_preopt,
        ):
            w.setVisible(is_neb)
        self.chk_dhs_preopt.setVisible(is_dhs)
        self.grp_md.setVisible(spec.task == "md")
        self.grp_cons.setVisible(spec.task in CONSTRAINT_TASKS)
        ms_on = bool(spec.multiscale)
        for w in (self.combo_qm2, self.edit_qm_atoms, self.btn_qm_sel, self.edit_active_atoms, self.btn_active_sel,
                  self.chk_total, self.edit_ff, self.btn_ff, self.combo_embed):
            w.setEnabled(ms_on)
        self.combo_qm2.setEnabled(spec.multiscale == "qm2")
        custom = spec.multiscale == "qm2" and spec.qm2_method == "CUSTOM"
        self.edit_qm2_method.setVisible(custom)
        self.edit_qm2_basis.setVisible(custom)
        self.spin_charge_total.setEnabled(ms_on and self.chk_total.isChecked())
        self.spin_mult_total.setEnabled(ms_on and self.chk_total.isChecked())
        three = spec.multiscale == "qm2" and bool(spec.ff_file)
        for w in (self.lbl_qm2_atoms, self.edit_qm2_atoms, self.btn_qm2_sel):
            w.setVisible(three)
        bad_text = [e for e in (self.edit_qm_atoms, self.edit_qm2_atoms, self.edit_active_atoms)
                    if e.text().strip() and not self._ranges(e)]
        if ms_on:
            n = len(self._mol.symbols) if self._mol is not None else 0
            msg = tr("job.ms.summary", qm=len(spec.qm_atoms), n=n,
                     active=len(spec.active_atoms) if spec.active_atoms else n)
            if spec.qm_atoms:
                msg += "<br>" + tr("job.ms.qm_echo", atoms=self._atoms_label(spec.qm_atoms))
            if spec.qm2_atoms:
                msg += "<br>" + tr("job.ms.qm2_echo", atoms=self._atoms_label(spec.qm2_atoms))
            if bad_text:
                msg += " " + tr("job.ms.bad_atoms")
            self.lbl_ms.setText(msg)
        else:
            self.lbl_ms.setText(tr("job.ms.off_hint"))
        self.combo_optconv.setEnabled(spec.task in OPT_CONVERGENCE_TASKS and not surff_on)
        self.spin_md_tau.setEnabled(spec.md_thermostat != "none")
        total_fs = spec.md_steps * spec.md_timestep_fs
        self.lbl_md_total.setText(tr("job.md.total", t=total_fs / 1000.0, frames=spec.md_steps // spec.md_dump_stride + 1))
        self.lbl_cons.setText(
            ", ".join("-".join(str(a + self._base) for a in c.atoms) for c in self._constraints)
            or tr("job.cons.none")
        )
        res = self._resources
        if self.chk_edit_text.isChecked():
            issues = manual_text_issues(self.preview.toPlainText(), orca_version=self._resolved_orca_version)
        else:
            self.preview.setPlainText(build_input(spec, self._mol, stem=Path(self._suggested_name()).stem))
            issues = validate(spec, self._mol, index_base=self._base, cores=getattr(res, "cores", None),
                              memory_mb=getattr(res, "memory_mb", None))
        lines = []
        for iss in issues:
            color = {"error": "#dc2626", "warning": "#b45309"}.get(iss.level, "#2563eb")
            lines.append(f'<span style="color:{color}">• {tr("iss." + iss.code, **iss.params)}</span>')
        self.lbl_issues.setText("<br>".join(lines))
        has_error = any(i.level == "error" for i in issues)
        self.btn_save.setEnabled(not has_error)
        self.btn_run.setEnabled(not has_error and self.selected_remote_profile is None)
        self.btn_remote.setEnabled(not has_error)

    # ------------------------------------------------------------------ editing the text directly
    def _on_edit_text(self, on: bool) -> None:
        if not on and self.preview.toPlainText() != self._generated_text():
            ans = QMessageBox.question(self, tr("job.title"), tr("job.edit_text_discard"))
            if ans != QMessageBox.StandardButton.Yes:
                self.chk_edit_text.blockSignals(True)
                self.chk_edit_text.setChecked(True)
                self.chk_edit_text.blockSignals(False)
                return
        self.preview.setReadOnly(not on)
        self._form_host.setEnabled(not on)
        for b in (self.combo_tpl, self.btn_tpl_save, self.btn_read_inp):
            b.setEnabled(not on)
        if on:
            self.preview.textChanged.connect(self._refresh)
            self.preview.setFocus()
        else:
            self.preview.textChanged.disconnect(self._refresh)
            self._update_template_buttons()
        self._refresh()

    def _generated_text(self) -> str:
        return build_input(self.spec(), self._mol, stem=Path(self._suggested_name()).stem)

    # ------------------------------------------------------------------ templates & reading inputs
    def _fill_templates(self, select: str | None = None) -> None:
        self.combo_tpl.blockSignals(True)
        self.combo_tpl.clear()
        self.combo_tpl.addItem(tr("tpl.none"), None)
        for t in BUILTIN_TEMPLATES:
            self.combo_tpl.addItem("★ " + tr(t.name), t)
        if self._user_templates:
            self.combo_tpl.insertSeparator(self.combo_tpl.count())
        for t in self._user_templates:
            self.combo_tpl.addItem(t.name, t)
            if t.name == select:
                self.combo_tpl.setCurrentIndex(self.combo_tpl.count() - 1)
        self.combo_tpl.blockSignals(False)
        self._update_template_buttons()

    def _current_template(self) -> InputTemplate | None:
        t = self.combo_tpl.currentData()
        return t if isinstance(t, InputTemplate) else None

    def _update_template_buttons(self, *_a) -> None:
        t = self._current_template()
        self.btn_tpl_delete.setEnabled(t is not None and not t.builtin)
        self.btn_tpl_save.setEnabled(self._templates_path is not None)

    def _on_template(self, *_a) -> None:
        t = self._current_template()
        if t is None:
            return
        self._load_spec(apply_template(self.spec(), t))
        self._refresh()
        self._show_notes([])

    def apply_template_named(self, name: str) -> bool:
        """Select and apply a template by its shown name (★ for built-ins is optional)."""
        for i in range(self.combo_tpl.count()):
            if self.combo_tpl.itemText(i).lstrip("★ ") == name.lstrip("★ "):
                self.combo_tpl.setCurrentIndex(i)
                self._on_template()
                return True
        return False

    def save_template_as(self, name: str) -> None:
        name = name.strip()
        if not name or self._templates_path is None:
            return
        new = template_from_spec(name, self.spec())
        self._user_templates = [t for t in self._user_templates if t.name != name] + [new]
        try:
            save_templates(self._templates_path, self._user_templates)
        except OSError as exc:
            QMessageBox.warning(self, tr("app.save_error_title"),
                                tr("app.save_error_body", path=str(self._templates_path), error=exc))
            return
        self._fill_templates(select=name)

    def _save_template(self) -> None:
        name, ok = QInputDialog.getText(self, tr("tpl.save"), tr("tpl.save_prompt"))
        name = name.strip()
        if not ok or not name:
            return
        if any(t.name == name for t in self._user_templates):
            ans = QMessageBox.question(self, tr("tpl.save"), tr("tpl.overwrite", name=name))
            if ans != QMessageBox.StandardButton.Yes:
                return
        self.save_template_as(name)

    def _delete_template(self) -> None:
        t = self._current_template()
        if t is None or t.builtin or self._templates_path is None:
            return
        ans = QMessageBox.question(self, tr("tpl.delete"), tr("tpl.delete_confirm", name=t.name))
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._user_templates = [u for u in self._user_templates if u.name != t.name]
        try:
            save_templates(self._templates_path, self._user_templates)
        except OSError:
            pass
        self._fill_templates()

    def read_settings_from(self, path: Path) -> None:
        """Take the method settings of an existing input (atom-specific parts stay as they are)."""
        text = read_text(path)
        rb = spec_from_input_text(text, base_dir=Path(path).parent, stem=Path(path).stem)
        tpl = InputTemplate(Path(path).name, {k: getattr(rb.spec, k) for k in TEMPLATE_FIELDS})
        merged = apply_template(self.spec(), tpl)
        merged.use_gpu = rb.spec.use_gpu
        merged.integral = rb.spec.integral
        merged.auxjk = rb.spec.auxjk
        merged.scf_solver = rb.spec.scf_solver
        merged.pno_preset = rb.spec.pno_preset
        merged.dhs_preopt_ends = rb.spec.dhs_preopt_ends
        merged.gsolv = rb.spec.gsolv
        self._load_spec(merged)
        self.combo_tpl.setCurrentIndex(0)
        self._refresh()
        self._show_notes([("rb.read_from", {"name": Path(path).name}), *rb.notes])

    def _read_inp(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("tpl.read_inp"), str(self._default_dir), tr("job.save_filter"))
        if path:
            try:
                self.read_settings_from(Path(path))
            except OSError as exc:
                QMessageBox.warning(self, tr("app.name"), tr("app.open_error_body", path=path, error=exc))

    def _show_notes(self, notes: list) -> None:
        self.lbl_notes.setText("<br>".join(tr(code, **params) for code, params in notes))

    def _suggested_name(self) -> str:
        task = str(self.combo_task.currentData())
        return suggest_safe_basename(f"{self._default_stem}_{task}.inp")

    def _save(self, *, run: bool, remote: bool = False) -> None:
        global _LAST_SPEC
        path, _ = QFileDialog.getSaveFileName(
            self, tr("job.save_title"), str(self._default_dir / self._suggested_name()), tr("job.save_filter")
        )
        if not path:
            return
        p = Path(path)
        if p.suffix.lower() != ".inp":
            p = p.with_suffix(".inp")
        if "unsafe_chars" in validate_input_basename(p.name):
            safe = suggest_safe_basename(p.name)
            ans = QMessageBox.question(self, tr("job.title"), tr("job.unsafe_name", name=p.name, safe=safe))
            if ans != QMessageBox.StandardButton.Yes:
                return
            p = p.with_name(safe)
        if p != Path(path) and p.exists():
            # the file dialog only confirmed overwriting the name the user typed
            ans = QMessageBox.question(self, tr("job.title"), tr("job.overwrite_inp", name=p.name))
            if ans != QMessageBox.StandardButton.Yes:
                return
        spec = self.spec()
        try:
            if spec.task in ("irc", "optts_freq") and spec.irc_hess_file:
                src = Path(spec.irc_hess_file)
                if not src.is_file():
                    QMessageBox.warning(self, tr("job.title"), tr("job.irc.hess_missing", path=str(src)))
                    return
                if src.resolve().parent != p.resolve().parent:
                    import shutil

                    dest = p.with_name(f"{p.stem}_init.hess")
                    shutil.copyfile(src, dest)      # ORCA looks for it next to the input
                    spec.irc_hess_file = str(dest)
            if spec.multiscale and spec.ff_file:
                src = Path(spec.ff_file)
                dest = p.parent / src.name
                if not src.is_file():
                    QMessageBox.warning(self, tr("job.title"), tr("job.ms.ff_missing", path=str(src)))
                    return
                if src.resolve() != dest.resolve():
                    if dest.exists() and dest.read_bytes() != src.read_bytes():
                        ans = QMessageBox.question(self, tr("job.title"), tr("job.ms.ff_overwrite", name=dest.name))
                        if ans != QMessageBox.StandardButton.Yes:
                            return
                    import shutil

                    shutil.copyfile(src, dest)       # ORCA reads it next to the input
                    spec.ff_file = str(dest)
            aux = auxiliary_files(spec, p.stem, self._mol)
            fu_name = followup_name(p.stem)
            if self.chk_edit_text.isChecked() and FOLLOWUP_LINK not in self.preview.toPlainText():
                aux.pop(fu_name, None)          # the typed text no longer points to a follow-up
            fu_path = p.parent / fu_name
            if fu_name in aux and fu_path.exists():
                try:
                    ours = read_text(fu_path).startswith(FOLLOWUP_MARK)
                except OSError:
                    ours = False
                if not ours:
                    ans = QMessageBox.question(self, tr("job.title"), tr("job.overwrite_foreign_sp", name=fu_name))
                    if ans != QMessageBox.StandardButton.Yes:
                        return
            for name, text in aux.items():
                (p.parent / name).write_text(text, encoding="utf-8", newline="\n")
            if self.chk_edit_text.isChecked():          # the user's own text, as typed
                text = self.preview.toPlainText()
                p.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8", newline="\n")
            else:
                p.write_text(build_input(spec, self._mol, stem=p.stem), encoding="utf-8", newline="\n")
        except OSError as exc:
            QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=str(p), error=exc))
            return
        _LAST_SPEC = self.spec()
        _LAST_SPEC.scans, _LAST_SPEC.constraints = [], []  # atom-specific; do not carry over
        _LAST_SPEC.neb_product = _LAST_SPEC.neb_ts_guess = None
        _LAST_SPEC.irc_hess_file = ""
        _LAST_SPEC.followup = _LAST_SPEC.trailing = ""   # belong to that input, not to the next one
        _LAST_SPEC.qm_atoms, _LAST_SPEC.active_atoms, _LAST_SPEC.qm2_atoms = [], [], []   # atom-specific
        _LAST_SPEC.multiscale, _LAST_SPEC.ff_file = "", ""
        _LAST_SPEC.charge_total = _LAST_SPEC.mult_total = None
        _LAST_SPEC.orca_version = ""
        if run:
            self.run_requested.emit(str(p), self.selected_orca_id)
            self.accept()
        elif remote:
            self.accept()
            self.remote_requested.emit(str(p))
