"""Dialog for exporting an animation (vibration or trajectory) as GIF or MP4."""

from __future__ import annotations

from dataclasses import dataclass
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
from orcanvas.gui.movie import GIF_MAX_FRAMES, auto_stride, mp4_available, trajectory_indices

# remembered for the session
_LAST: dict = {"fmt": "gif", "fps": None, "scale": 1, "background": "white", "captions": True,
               "periods": 2, "per_period": 30, "bounce": False}


@dataclass
class MovieOptions:
    path: str
    fps: int
    scale: int
    background: str          # white | current
    captions: bool
    periods: int = 2         # vibration
    per_period: int = 30
    start: int = 0           # trajectory, 0-based inclusive
    end: int = 0
    stride: int = 1
    bounce: bool = False

    @property
    def kind(self) -> str:
        return Path(self.path).suffix.lower().lstrip(".")


class ExportMovieDialog(QDialog):
    """``kind`` is ``"vibration"`` or ``"trajectory"`` (with ``n_frames``)."""

    def __init__(self, kind: str, *, what: str, default_path: str, n_frames: int = 0,
                 view_size: tuple[int, int] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.kind = kind
        self.n_frames = int(n_frames)
        self._view_size = view_size
        self.setWindowTitle(tr("movie.title"))
        self.resize(540, 300)
        root = QVBoxLayout(self)
        lbl = QLabel(what)
        lbl.setWordWrap(True)
        root.addWidget(lbl)
        form = QFormLayout()

        self.combo_format = QComboBox()
        self.combo_format.addItem(tr("movie.fmt.gif"), "gif")
        self.combo_format.addItem(tr("movie.fmt.mp4"), "mp4")
        if not mp4_available():
            item = self.combo_format.model().item(1)
            item.setEnabled(False)
            self.combo_format.setItemData(1, tr("movie.no_ffmpeg"), 3)   # Qt.ToolTipRole
        form.addRow(tr("movie.format"), self.combo_format)

        path_row = QHBoxLayout()
        self.edit_path = QLineEdit(default_path)
        self.btn_browse = QPushButton(tr("export_img.browse"))
        self.btn_browse.clicked.connect(self._browse)
        path_row.addWidget(self.edit_path, 1)
        path_row.addWidget(self.btn_browse)
        form.addRow(tr("export_img.path"), path_row)

        if kind == "vibration":
            self.spin_periods = QSpinBox()
            self.spin_periods.setRange(1, 20)
            self.spin_periods.setValue(_LAST["periods"])
            form.addRow(tr("movie.periods"), self.spin_periods)
            self.spin_per_period = QSpinBox()
            self.spin_per_period.setRange(8, 120)
            self.spin_per_period.setValue(_LAST["per_period"])
            form.addRow(tr("movie.per_period"), self.spin_per_period)
        else:
            rng = QHBoxLayout()
            self.spin_start = QSpinBox()
            self.spin_end = QSpinBox()
            for sp in (self.spin_start, self.spin_end):
                sp.setRange(1, max(1, self.n_frames))
            self.spin_start.setValue(1)
            self.spin_end.setValue(max(1, self.n_frames))
            rng.addWidget(self.spin_start)
            rng.addWidget(QLabel("–"))
            rng.addWidget(self.spin_end)
            rng.addStretch(1)
            form.addRow(tr("movie.range"), rng)
            self.spin_stride = QSpinBox()
            self.spin_stride.setRange(1, max(1, self.n_frames))
            self.spin_stride.setValue(auto_stride(self.n_frames))
            self.spin_stride.setToolTip(tr("movie.stride_tip"))
            form.addRow(tr("movie.stride"), self.spin_stride)
            self.chk_bounce = QCheckBox(tr("movie.bounce"))
            self.chk_bounce.setToolTip(tr("movie.bounce_tip"))
            self.chk_bounce.setChecked(_LAST["bounce"])
            form.addRow("", self.chk_bounce)

        self.spin_fps = QSpinBox()
        self.spin_fps.setRange(1, 60)
        self.spin_fps.setValue(_LAST["fps"] or (30 if kind == "vibration" else 15))
        form.addRow(tr("movie.fps"), self.spin_fps)

        self.combo_scale = QComboBox()
        for s in (1, 2):
            self.combo_scale.addItem(f"{s}×", s)
        self.combo_scale.setCurrentIndex(self.combo_scale.findData(_LAST["scale"]))
        form.addRow(tr("export_img.scale"), self.combo_scale)

        self.combo_background = QComboBox()
        for key in ("white", "current"):
            self.combo_background.addItem(tr(f"export_img.bg.{key}"), key)
        self.combo_background.setCurrentIndex(max(0, self.combo_background.findData(_LAST["background"])))
        form.addRow(tr("export_img.background"), self.combo_background)

        self.chk_captions = QCheckBox(tr("movie.captions"))
        self.chk_captions.setChecked(_LAST["captions"])
        form.addRow("", self.chk_captions)
        root.addLayout(form)

        self.lbl_info = QLabel("")
        self.lbl_info.setWordWrap(True)
        root.addWidget(self.lbl_info)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("movie.export"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        root.addWidget(self.buttons)

        fmt = _LAST["fmt"] if (_LAST["fmt"] != "mp4" or mp4_available()) else "gif"
        self.combo_format.setCurrentIndex(self.combo_format.findData(fmt))
        self.combo_format.currentIndexChanged.connect(self._sync_extension)
        for w in self._spins():
            w.valueChanged.connect(self._update_info)
        self.combo_scale.currentIndexChanged.connect(self._update_info)
        self.combo_format.currentIndexChanged.connect(self._update_info)
        if kind != "vibration":
            self.chk_bounce.toggled.connect(self._update_info)
        self._sync_extension()
        self._update_info()

    def _spins(self) -> list[QSpinBox]:
        if self.kind == "vibration":
            return [self.spin_periods, self.spin_per_period, self.spin_fps]
        return [self.spin_start, self.spin_end, self.spin_stride, self.spin_fps]

    # ------------------------------------------------------------------
    def frame_count(self) -> int:
        if self.kind == "vibration":
            return self.spin_periods.value() * self.spin_per_period.value()
        return len(trajectory_indices(self.n_frames, self.spin_start.value() - 1, self.spin_end.value() - 1,
                                      self.spin_stride.value(), bounce=self.chk_bounce.isChecked()))

    def _update_info(self, *_a) -> None:
        n = self.frame_count()
        secs = n / max(1, self.spin_fps.value())
        text = tr("movie.info", n=n, secs=f"{secs:.1f}")
        if self._view_size:
            s = int(self.combo_scale.currentData())
            text += "  " + tr("export_img.pixels", w=self._view_size[0] * s, h=self._view_size[1] * s)
        too_many = self.combo_format.currentData() == "gif" and n > GIF_MAX_FRAMES
        if too_many:
            text += "<br><span style='color:#dc2626'>" + tr("movie.gif_too_many", max=GIF_MAX_FRAMES) + "</span>"
        self.lbl_info.setText(text)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not too_many and n > 0)

    def _sync_extension(self, *_a) -> None:
        ext = "." + str(self.combo_format.currentData())
        p = self.edit_path.text().strip()
        if p:
            self.edit_path.setText(str(Path(p).with_suffix(ext)))

    def _browse(self) -> None:
        fmt = str(self.combo_format.currentData())
        flt = tr("movie.filter_gif") if fmt == "gif" else tr("movie.filter_mp4")
        path, _ = QFileDialog.getSaveFileName(self, tr("movie.title"), self.edit_path.text(), flt)
        if path:
            self.edit_path.setText(str(Path(path).with_suffix("." + fmt)))

    def options(self) -> MovieOptions:
        fmt = str(self.combo_format.currentData())
        path = self.edit_path.text().strip()
        if path:
            path = str(Path(path).with_suffix("." + fmt))
        o = MovieOptions(path=path, fps=self.spin_fps.value(), scale=int(self.combo_scale.currentData()),
                         background=str(self.combo_background.currentData()), captions=self.chk_captions.isChecked())
        if self.kind == "vibration":
            o.periods, o.per_period = self.spin_periods.value(), self.spin_per_period.value()
        else:
            o.start, o.end = self.spin_start.value() - 1, self.spin_end.value() - 1
            o.stride, o.bounce = self.spin_stride.value(), self.chk_bounce.isChecked()
        return o

    def accept(self) -> None:
        o = self.options()
        if not o.path:
            self._browse()
            if not self.edit_path.text().strip():
                return
            o = self.options()
        _LAST.update(fmt=o.kind, fps=o.fps, scale=o.scale, background=o.background, captions=o.captions,
                     bounce=o.bounce)
        if self.kind == "vibration":
            _LAST.update(periods=o.periods, per_period=o.per_period)
        super().accept()
