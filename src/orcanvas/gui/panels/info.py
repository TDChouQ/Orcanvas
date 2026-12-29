"""Info dock panel: calculation summary, warnings, and interactive atom table."""

from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from orcanvas import orca_versions
from orcanvas.core.units import HARTREE_TO_EV, convert_energy
from orcanvas.gui.i18n import tr
from orcanvas.gui.strings_extra import error_hint, translate_error, translate_note, unread_names
from orcanvas.io.orca_types import CHARGE_SETS
from orcanvas.io.registry import Document


def format_energy_pair(value_eh: float, selected_unit: str) -> str:
    """Format an energy value in Eh plus the user's preferred unit if different."""
    base = f"{value_eh:.8f} Eh"
    unit = (selected_unit or "Eh").strip()
    if unit.lower() in ("eh", "hartree", "au"):
        return base
    try:
        conv = convert_energy(value_eh, "Eh", unit)
        return f"{base}  ({conv:.3f} {unit})"
    except ValueError:
        return base


def format_runtime(seconds: float) -> str:
    """Format elapsed seconds into a concise human-readable duration."""
    if seconds < 60.0:
        return f"{seconds:.2f} s"
    mins, sec = divmod(seconds, 60.0)
    if mins < 60.0:
        return f"{int(mins)} m {sec:.1f} s"
    hrs, mins = divmod(mins, 60.0)
    return f"{int(hrs)} h {int(mins)} m {sec:.0f} s"


def format_partial_occupations(orbitals, spin: str = "alpha", most: int = 12) -> str:
    """``5 (1.98), 6 (0.52) …``: ORCA's orbital numbers with their fractional occupations."""
    occ = orbitals.occ_alpha if spin == "alpha" else orbitals.occ_beta
    idx = orbitals.fractional_orbitals(spin)
    items = [f"{k + orbitals.first_number} ({float(occ[k]):.3f})" for k in idx[:most]]
    return ", ".join(items) + (f" … ({len(idx)})" if len(idx) > most else "")


class InfoPanel(QWidget):
    """Read-only calculation summary and bidirectional atom selection table."""

    atoms_selected = Signal(list)  # list[int]
    status_message = Signal(str)
    #: another calculation of an output that holds several was chosen (1-based)
    step_requested = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._doc: Document | None = None
        self._atom_index_base: int = 0
        self._energy_unit: str = "Eh"
        self._syncing_selection: bool = False
        self._summary_plain_text: str = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # Red abnormal-termination banner (hidden by default)
        self.abnormal_banner = QLabel(tr("info.abnormal_banner"))
        self.abnormal_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.abnormal_banner.setStyleSheet(
            "background-color: #dc2626; color: #ffffff; font-weight: bold; "
            "padding: 6px 10px; border-radius: 4px;"
        )
        self.abnormal_banner.setWordWrap(True)
        self.abnormal_banner.setVisible(False)
        root.addWidget(self.abnormal_banner)

        # which calculation of a multi-step output is shown (hidden for ordinary outputs)
        self.step_row = QWidget()
        step_layout = QHBoxLayout(self.step_row)
        step_layout.setContentsMargins(0, 0, 0, 0)
        step_layout.addWidget(QLabel(tr("info.step")))
        self.combo_step = QComboBox()
        self.combo_step.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo_step.setMinimumContentsLength(12)
        self.combo_step.activated.connect(self._on_step_chosen)
        step_layout.addWidget(self.combo_step, 1)
        self.step_row.setVisible(False)
        root.addWidget(self.step_row)

        splitter = QSplitter(Qt.Orientation.Vertical)
        root.addWidget(splitter, 1)

        # Top section: summary + warnings + copy button
        top_widget = QWidget()
        top_layout = QVBoxLayout(top_widget)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(4)

        header_row = QHBoxLayout()
        lbl_sec = QLabel(tr("info.section_summary"))
        bold = QFont(lbl_sec.font())
        bold.setBold(True)
        lbl_sec.setFont(bold)
        header_row.addWidget(lbl_sec)
        header_row.addStretch(1)
        self.btn_copy = QPushButton(tr("info.copy_summary"))
        self.btn_copy.setToolTip(tr("info.copy_summary"))
        self.btn_copy.clicked.connect(self._copy_summary)
        header_row.addWidget(self.btn_copy)
        top_layout.addLayout(header_row)

        self.summary_scroll = QScrollArea()
        self.summary_scroll.setWidgetResizable(True)
        self.summary_scroll.setFrameShape(QFrame.Shape.StyledPanel)
        self.summary_container = QWidget()
        self.summary_grid = QGridLayout(self.summary_container)
        self.summary_grid.setContentsMargins(10, 8, 10, 8)
        self.summary_grid.setHorizontalSpacing(10)
        self.summary_grid.setVerticalSpacing(5)
        self.summary_grid.setColumnStretch(0, 0)
        self.summary_grid.setColumnStretch(1, 1)
        self._summary_row = 0
        self.summary_scroll.setWidget(self.summary_container)
        top_layout.addWidget(self.summary_scroll, 1)

        # Collapsible warnings box
        self.btn_warnings = QPushButton(tr("info.warnings_toggle", count=0))
        self.btn_warnings.setCheckable(True)
        self.btn_warnings.setChecked(False)
        self.btn_warnings.toggled.connect(self._toggle_warnings)
        self.btn_warnings.setVisible(False)
        top_layout.addWidget(self.btn_warnings)

        self.warnings_text = QPlainTextEdit()
        self.warnings_text.setReadOnly(True)
        self.warnings_text.setMaximumHeight(95)
        self.warnings_text.setVisible(False)
        top_layout.addWidget(self.warnings_text)

        splitter.addWidget(top_widget)

        # Bottom section: atom table
        bottom_widget = QWidget()
        bottom_layout = QVBoxLayout(bottom_widget)
        bottom_layout.setContentsMargins(0, 4, 0, 0)
        bottom_layout.setSpacing(4)

        lbl_atoms = QLabel(tr("info.section_atoms"))
        lbl_atoms.setFont(bold)
        bottom_layout.addWidget(lbl_atoms)

        self.atom_table = QTableWidget()
        self.atom_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.atom_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.atom_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.atom_table.setAlternatingRowColors(True)
        self.atom_table.verticalHeader().setVisible(False)
        self.atom_table.itemSelectionChanged.connect(self._on_table_selection_changed)
        bottom_layout.addWidget(self.atom_table, 1)

        splitter.addWidget(bottom_widget)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

    # ------------------------------------------------------------------ configuration
    def set_atom_index_base(self, base: int) -> None:
        self._atom_index_base = 1 if base == 1 else 0
        if self._doc is not None:
            self._populate_atoms()

    def set_energy_unit(self, unit: str) -> None:
        self._energy_unit = unit or "Eh"
        if self._doc is not None:
            self._populate_summary()

    def set_document(self, doc: Document | None) -> None:
        self._doc = doc
        self._populate_steps()
        self._populate_summary()
        self._populate_atoms()

    def _populate_steps(self) -> None:
        res = self._doc.result if self._doc is not None else None
        steps = res.steps if res is not None and self._doc.kind == "orca_out" else []
        self.combo_step.clear()
        for st in steps:
            self.combo_step.addItem(tr("info.step_item", k=st.number, what=st.keywords or "?"), st.number)
        self.step_row.setVisible(bool(steps))
        if steps:
            self.combo_step.setCurrentIndex(res.step - 1)
            self.combo_step.setToolTip(tr("info.step_tip", n=len(steps)))

    def _on_step_chosen(self, index: int) -> None:
        k = self.combo_step.itemData(index)
        if k is not None and self._doc is not None and k != self._doc.result.step:
            self.step_requested.emit(int(k))

    def set_selected_atoms(self, indices: Sequence[int]) -> None:
        """Highlight rows corresponding to atom indices picked in the 3D viewer."""
        self._syncing_selection = True
        try:
            self.atom_table.clearSelection()
            model = self.atom_table.selectionModel()
            if model is None:
                return
            for idx in indices:
                if 0 <= idx < self.atom_table.rowCount():
                    self.atom_table.selectRow(idx)
        finally:
            self._syncing_selection = False

    # ------------------------------------------------------------------ rendering
    def _clear_summary_form(self) -> None:
        while self.summary_grid.count() > 0:
            item = self.summary_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()              # deleteLater waits for the event loop; don't paint meanwhile
                w.deleteLater()
        self._summary_row = 0

    def _add_summary_row(
        self,
        label_key: str,
        value: str,
        *,
        plain_lines: list[str],
        tooltip: str = "",
        highlight_red: bool = False,
    ) -> None:
        lbl_text = tr(label_key)
        k_lbl = QLabel(f"{lbl_text}:")
        k_lbl.setStyleSheet("color: #475569; font-weight: 600;")
        k_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        v_lbl = QLabel(value)
        v_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v_lbl.setWordWrap(True)
        v_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        if tooltip:
            v_lbl.setToolTip(tooltip)
        if highlight_red:
            v_lbl.setStyleSheet("color: #dc2626; font-weight: bold;")
        self.summary_grid.addWidget(k_lbl, self._summary_row, 0)
        self.summary_grid.addWidget(v_lbl, self._summary_row, 1)
        self._summary_row += 1
        plain_lines.append(f"{lbl_text}: {value}")

    def _populate_summary(self) -> None:
        self._clear_summary_form()
        self.abnormal_banner.setVisible(False)
        self.btn_warnings.setVisible(False)
        self.btn_warnings.setChecked(False)
        self.warnings_text.setVisible(False)
        self.warnings_text.clear()
        self._summary_plain_text = ""

        if self._doc is None:
            self.btn_copy.setEnabled(False)
            return

        self.btn_copy.setEnabled(True)
        doc = self._doc
        res = doc.result
        mol = doc.molecule
        plain_lines: list[str] = []

        if res is not None and not res.terminated_normally:
            if res.errors:
                reason = translate_error(res.errors[0].code, res.errors[0].detail)
                hint = error_hint(res.errors[0].code)
                self.abnormal_banner.setText(tr("info.banner_failed", reason=reason) + (f"\n{hint}" if hint else ""))
            else:
                self.abnormal_banner.setText(tr("info.banner_incomplete"))
            self.abnormal_banner.setVisible(True)

        self._add_summary_row("info.file", doc.path.name, plain_lines=plain_lines, tooltip=str(doc.path))

        if res is not None and res.version:
            self._add_summary_row("info.version", f"{res.program} {res.version}".strip(), plain_lines=plain_lines)

        if res is not None and res.keywords:
            kw_str = " ".join(res.keywords)
            self._add_summary_row("info.keywords", kw_str, plain_lines=plain_lines)

        # integral approximation and GPU (ORCA 7 runs RI-JK on the GPU; 6 has no GPU, so no row there)
        if res is not None and res.integral_approx:
            self._add_summary_row("info.integral", tr(f"info.integral.{res.integral_approx}"),
                                  plain_lines=plain_lines)
        if res is not None and res.program == "ORCA" and \
                (res.uses_gpu or (orca_versions.major(res.version) or 0) >= 7):
            self._add_summary_row("info.gpu", tr("info.gpu.yes" if res.uses_gpu else "info.gpu.no"),
                                  plain_lines=plain_lines)

        # Charge / Multiplicity
        charge = res.charge if (res is not None and res.charge is not None) else (mol.charge if mol else None)
        mult = res.multiplicity if (res is not None and res.multiplicity is not None) else (mol.multiplicity if mol else None)
        if charge is not None or mult is not None:
            cm_str = f"{charge if charge is not None else '?'} / {mult if mult is not None else '?'}"
            self._add_summary_row("info.charge_mult", cm_str, plain_lines=plain_lines)

        if mol is not None:
            self._add_summary_row(
                "info.natoms_formula",
                f"{mol.natoms}  ({mol.formula()})",
                plain_lines=plain_lines,
            )

        if res is not None:
            if res.final_energy is not None:
                self._add_summary_row(
                    "info.final_energy",
                    format_energy_pair(res.final_energy, self._energy_unit),
                    plain_lines=plain_lines,
                )

            if res.opt_status is not None:
                self._add_summary_row(
                    "info.opt_converged",
                    tr(f"info.opt_status.{res.opt_status}"),
                    plain_lines=plain_lines,
                    highlight_red=res.opt_status == "not_converged",
                )

            orbs = res.orbitals
            if orbs is not None and orbs.fractional:
                parts = [format_partial_occupations(orbs)] if orbs.fractional_orbitals() else []
                if orbs.fractional_orbitals("beta"):
                    parts.append(tr("info.partial_occ_beta", items=format_partial_occupations(orbs, "beta")))
                self._add_summary_row("info.partial_occ", tr("info.partial_occ_value", items="; ".join(parts)),
                                      plain_lines=plain_lines)
            elif orbs is not None:
                spin = "alpha"
                h, l = orbs.homo_lumo(spin)
                if h is not None and l is not None:
                    spin_lbl = tr("info.spin_restricted") if orbs.restricted else tr("info.spin_alpha")
                    self._add_summary_row(
                        "info.homo_lumo",
                        tr(
                            "info.homo_lumo_value",
                            homo=float(orbs.energy_alpha[h]) * HARTREE_TO_EV,
                            lumo=float(orbs.energy_alpha[l]) * HARTREE_TO_EV,
                            spin=spin_lbl,
                        ),
                        plain_lines=plain_lines,
                    )
                if not orbs.restricted:
                    hb, lb = orbs.homo_lumo("beta")
                    if hb is not None and lb is not None and orbs.energy_beta is not None:
                        self._add_summary_row(
                            "info.homo_lumo",
                            tr(
                                "info.homo_lumo_value",
                                homo=float(orbs.energy_beta[hb]) * HARTREE_TO_EV,
                                lumo=float(orbs.energy_beta[lb]) * HARTREE_TO_EV,
                                spin=tr("info.spin_beta"),
                            ),
                            plain_lines=plain_lines,
                        )
                gap = orbs.gap_ev()
                if gap is not None:
                    self._add_summary_row("info.gap", f"{gap:.3f} eV", plain_lines=plain_lines)
            if res.solvation_energy is not None:
                self._add_summary_row(
                    "info.solvation",
                    format_energy_pair(res.solvation_energy, self._energy_unit),
                    plain_lines=plain_lines,
                )
            if res.gsolv_eh is not None:
                self._add_summary_row(
                    "info.gsolv",
                    format_energy_pair(res.gsolv_eh, "kcal/mol"),
                    plain_lines=plain_lines,
                )
            if res.gsolv_thermal_eh is not None:
                self._add_summary_row(
                    "info.gsolv_thermal",
                    format_energy_pair(res.gsolv_thermal_eh, "kcal/mol"),
                    plain_lines=plain_lines,
                )

        if doc.vibrations is not None:
            imag = int(sum(1 for f in doc.vibrations.frequencies if f < -1e-2))
            self._add_summary_row(
                "info.imag_count",
                str(imag),
                plain_lines=plain_lines,
                highlight_red=imag > 0,
            )

        if res is not None:
            if res.zpe is not None:
                self._add_summary_row(
                    "info.zpe",
                    format_energy_pair(res.zpe, self._energy_unit),
                    plain_lines=plain_lines,
                )
            if res.enthalpy is not None:
                self._add_summary_row(
                    "info.enthalpy",
                    format_energy_pair(res.enthalpy, self._energy_unit),
                    plain_lines=plain_lines,
                )
            if res.gibbs_energy is not None:
                self._add_summary_row(
                    "info.gibbs",
                    format_energy_pair(res.gibbs_energy, self._energy_unit),
                    plain_lines=plain_lines,
                )
            if res.gibbs_correction is not None:
                self._add_summary_row(
                    "info.gibbs_correction",
                    format_energy_pair(res.gibbs_correction, self._energy_unit),
                    plain_lines=plain_lines,
                )
            if res.temperature_k is not None and res.pressure_atm is not None:
                self._add_summary_row(
                    "info.temperature",
                    tr("info.temperature_value", t=res.temperature_k, p=res.pressure_atm),
                    plain_lines=plain_lines,
                )
            if res.s2 is not None:
                self._add_summary_row("info.s2", f"{res.s2:.6f}", plain_lines=plain_lines)
            if res.dipole_debye is not None:
                self._add_summary_row("info.dipole", f"{res.dipole_debye:.4f} D", plain_lines=plain_lines)
            if res.run_time_s is not None:
                self._add_summary_row("info.runtime", format_runtime(res.run_time_s), plain_lines=plain_lines)

            if res.unread:
                self._add_summary_row("info.unread", tr("info.unread_value", items=unread_names(res.unread)),
                                      plain_lines=plain_lines)

            if res.states_end:
                term_txt = tr("info.status_normal") if res.terminated_normally else tr("info.status_abnormal")
                self._add_summary_row(
                    "info.termination",
                    term_txt,
                    plain_lines=plain_lines,
                    highlight_red=not res.terminated_normally,
                )

        # Warnings & notes
        all_warnings: list[str] = []
        if res is not None and res.errors:
            for e in res.errors:
                hint = error_hint(e.code)
                all_warnings.append(f"{tr('info.errors_title')}: {translate_error(e.code, e.detail)}"
                                    + (f" → {hint}" if hint else ""))
        all_warnings.extend(translate_note(n.code, n.params) for n in doc.notes)
        if res is not None and res.warnings:
            all_warnings.extend(res.warnings)

        if all_warnings:
            self.btn_warnings.setText(tr("info.warnings_toggle", count=len(all_warnings)).replace("&", "&&"))
            self.btn_warnings.setVisible(True)
            self.warnings_text.setPlainText("\n".join(f"• {w}" for w in all_warnings))
            plain_lines.append("")
            plain_lines.append(tr("info.warnings_toggle", count=len(all_warnings)))
            plain_lines.extend(f"- {w}" for w in all_warnings)

        self._summary_plain_text = "\n".join(plain_lines)
        self.summary_grid.setRowStretch(self._summary_row, 1)

    def _populate_atoms(self) -> None:
        self._syncing_selection = True
        try:
            self.atom_table.clear()
            if self._doc is None or self._doc.molecule is None:
                self.atom_table.setRowCount(0)
                self.atom_table.setColumnCount(0)
                return

            mol = self._doc.molecule
            res = self._doc.result
            n = mol.natoms

            has_mull_q = res is not None and res.mulliken_charges is not None and len(res.mulliken_charges) == n
            has_mull_s = res is not None and res.mulliken_spins is not None and len(res.mulliken_spins) == n
            has_loew_q = res is not None and res.loewdin_charges is not None and len(res.loewdin_charges) == n
            has_loew_s = res is not None and res.loewdin_spins is not None and len(res.loewdin_spins) == n
            more = [(tr(f"info.col.{key}_q"), q) for key in ("hirshfeld", "natural", "esp", "chelpg", "mbis")
                    if res is not None and (q := getattr(res, CHARGE_SETS[key])) is not None and len(q) == n]

            headers = [
                tr("info.col.index"),
                tr("info.col.element"),
                tr("info.col.x"),
                tr("info.col.y"),
                tr("info.col.z"),
            ]
            if has_mull_q:
                headers.append(tr("info.col.mulliken_q"))
            if has_mull_s:
                headers.append(tr("info.col.mulliken_spin"))
            if has_loew_q:
                headers.append(tr("info.col.loewdin_q"))
            if has_loew_s:
                headers.append(tr("info.col.loewdin_spin"))
            headers += [title for title, _q in more]

            self.atom_table.setColumnCount(len(headers))
            self.atom_table.setHorizontalHeaderLabels(headers)
            self.atom_table.setRowCount(n)

            for i in range(n):
                row_vals = [
                    str(i + self._atom_index_base),
                    mol.symbols[i],
                    f"{mol.coords[i, 0]:.4f}",
                    f"{mol.coords[i, 1]:.4f}",
                    f"{mol.coords[i, 2]:.4f}",
                ]
                if has_mull_q and res is not None and res.mulliken_charges is not None:
                    row_vals.append(f"{res.mulliken_charges[i]:+.4f}")
                if has_mull_s and res is not None and res.mulliken_spins is not None:
                    row_vals.append(f"{res.mulliken_spins[i]:+.4f}")
                if has_loew_q and res is not None and res.loewdin_charges is not None:
                    row_vals.append(f"{res.loewdin_charges[i]:+.4f}")
                if has_loew_s and res is not None and res.loewdin_spins is not None:
                    row_vals.append(f"{res.loewdin_spins[i]:+.4f}")
                row_vals += [f"{q[i]:+.4f}" for _title, q in more]

                for col, text in enumerate(row_vals):
                    item = QTableWidgetItem(text)
                    align = Qt.AlignmentFlag.AlignCenter if col <= 1 else Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    item.setTextAlignment(align)
                    if col == 1:
                        item.setForeground(QColor("#0f172a"))
                    self.atom_table.setItem(i, col, item)

            hdr = self.atom_table.horizontalHeader()
            hdr.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            hdr.setStretchLastSection(True)
            # the style's cell margins are not counted: the coordinates came out as "0.00..."
            width = self.atom_table.fontMetrics().horizontalAdvance("-000.0000") + 20
            for col in (2, 3, 4):
                hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
                self.atom_table.setColumnWidth(col, width)
        finally:
            self._syncing_selection = False

    # ------------------------------------------------------------------ slots
    def _toggle_warnings(self, checked: bool) -> None:
        self.warnings_text.setVisible(checked)

    def _copy_summary(self) -> None:
        if not self._summary_plain_text:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._summary_plain_text)
            self.status_message.emit(tr("app.copied_clipboard"))

    def _on_table_selection_changed(self) -> None:
        if self._syncing_selection:
            return
        rows = sorted({idx.row() for idx in self.atom_table.selectedIndexes()})
        self.atoms_selected.emit(rows[-4:])

    @property
    def summary_plain_text(self) -> str:
        return self._summary_plain_text
