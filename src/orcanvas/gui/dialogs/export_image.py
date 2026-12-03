"""Dialog for exporting the 3-D scene as a publication image (PNG / TIFF)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from orcanvas.gui.i18n import tr

FORMATS = (("png", ".png"), ("tiff", ".tif"))
BACKGROUNDS = ("white", "transparent", "current")
DPIS = (300, 600, 1200)

# remembered for the session
_LAST: dict = {"fmt": "png", "background": "white", "scale": 3, "dpi": 600, "axes": False}


class ExportImageDialog(QDialog):
    """Output path, format, background, resolution and DPI for the 3-D image."""

    def __init__(self, default_path: str = "", view_size: tuple[int, int] | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("export_img.title"))
        self.resize(520, 260)
        self._view_size = view_size
        root = QVBoxLayout(self)
        form = QFormLayout()

        self.combo_format = QComboBox()
        for key, _ext in FORMATS:
            self.combo_format.addItem(tr(f"export_img.fmt.{key}"), key)
        self.combo_format.currentIndexChanged.connect(self._sync_extension)
        form.addRow(tr("export_img.format"), self.combo_format)

        path_row = QHBoxLayout()
        self.edit_path = QLineEdit(default_path)
        self.btn_browse = QPushButton(tr("export_img.browse"))
        self.btn_browse.clicked.connect(self._browse)
        path_row.addWidget(self.edit_path, 1)
        path_row.addWidget(self.btn_browse)
        form.addRow(tr("export_img.path"), path_row)

        self.combo_background = QComboBox()
        for key in BACKGROUNDS:
            self.combo_background.addItem(tr(f"export_img.bg.{key}"), key)
        form.addRow(tr("export_img.background"), self.combo_background)

        size_row = QHBoxLayout()
        self.spin_scale = QSpinBox()
        self.spin_scale.setRange(1, 8)
        self.spin_scale.setPrefix("×")
        self.spin_scale.valueChanged.connect(self._update_size)
        self.lbl_size = QLabel("")
        size_row.addWidget(self.spin_scale)
        size_row.addWidget(self.lbl_size, 1)
        form.addRow(tr("export_img.scale"), size_row)

        self.combo_dpi = QComboBox()
        for d in DPIS:
            self.combo_dpi.addItem(f"{d} dpi", d)
        self.combo_dpi.setToolTip(tr("export_img.dpi_tip"))
        form.addRow(tr("export_img.dpi"), self.combo_dpi)

        self.chk_axes = QCheckBox(tr("export_img.axes"))
        form.addRow("", self.chk_axes)
        root.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        # restore the last choices
        self.combo_format.setCurrentIndex(max(0, self.combo_format.findData(_LAST["fmt"])))
        self.combo_background.setCurrentIndex(max(0, self.combo_background.findData(_LAST["background"])))
        self.spin_scale.setValue(int(_LAST["scale"]))
        self.combo_dpi.setCurrentIndex(max(0, self.combo_dpi.findData(_LAST["dpi"])))
        self.chk_axes.setChecked(bool(_LAST["axes"]))
        self._sync_extension()
        self._update_size()

    def _ext(self) -> str:
        return dict(FORMATS)[self.combo_format.currentData()]

    def _sync_extension(self) -> None:
        text = self.edit_path.text().strip()
        if not text:
            return
        p = Path(text)
        if p.suffix.lower() in (".png", ".tif", ".tiff", ""):
            self.edit_path.setText(str(p.with_suffix(self._ext())))

    def _update_size(self) -> None:
        if self._view_size:
            w, h = self._view_size
            k = self.spin_scale.value()
            self.lbl_size.setText(tr("export_img.pixels", w=w * k, h=h * k))

    def _browse(self) -> None:
        flt = tr("export_img.filter_png") if self.combo_format.currentData() == "png" else tr("export_img.filter_tiff")
        path, _ = QFileDialog.getSaveFileName(self, tr("export_img.title"),
                                              self.edit_path.text() or str(Path.cwd() / f"orcanvas{self._ext()}"), flt)
        if path:
            p = Path(path)
            if p.suffix.lower() not in (".png", ".tif", ".tiff"):
                p = p.with_suffix(self._ext())
            self.edit_path.setText(str(p))

    def _accept(self) -> None:
        _LAST.update(fmt=self.combo_format.currentData(), background=self.background, scale=self.scale,
                     dpi=self.dpi, axes=self.show_axes)
        self._sync_extension()
        self.accept()

    @property
    def output_path(self) -> str:
        return self.edit_path.text().strip()

    @property
    def scale(self) -> int:
        return self.spin_scale.value()

    @property
    def background(self) -> str:
        return str(self.combo_background.currentData())

    @property
    def transparent(self) -> bool:
        return self.background == "transparent"

    @property
    def dpi(self) -> int:
        return int(self.combo_dpi.currentData())

    @property
    def show_axes(self) -> bool:
        return self.chk_axes.isChecked()
