"""Simple self-drawn geometric icons for the Orcanvas GUI (no third-party icon packs)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _make_pixmap(size: int = 24) -> tuple[QPixmap, QPainter]:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    return pm, painter


#: sizes of the application icon (window, taskbar, Alt+Tab, Explorer, the .ico of the package)
APP_ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)


def app_icon_pixmap(size: int = 256) -> QPixmap:
    """The Orcanvas icon drawn at ``size`` pixels: a teal rounded square with a small molecule
    (three atoms bonded to a centre). Drawn as vectors, so every size is sharp."""
    pm, p = _make_pixmap(size)
    k = size / 64.0
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor("#1d4e6b")))
    p.drawRoundedRect(QRectF(2 * k, 2 * k, 60 * k, 60 * k), 14 * k, 14 * k)
    c = QPointF(32 * k, 33 * k)
    nodes = [QPointF(32 * k, 13 * k), QPointF(49.5 * k, 43 * k), QPointF(14.5 * k, 43 * k)]
    p.setPen(QPen(QColor("#dce8f2"), max(1.6, 3.4 * k), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for pt in nodes:
        p.drawLine(c, pt)
    p.setPen(QPen(QColor("#0f2b3c"), max(0.8, 1.5 * k)))
    p.setBrush(QBrush(QColor("#4cc9f0")))
    p.drawEllipse(c, 7.5 * k, 7.5 * k)
    p.setBrush(QBrush(QColor("#ffffff")))
    for pt in nodes:
        p.drawEllipse(pt, 5.4 * k, 5.4 * k)
    p.end()
    return pm


def make_app_icon() -> QIcon:
    """The application icon with every size drawn separately (sharp in the taskbar and Explorer)."""
    icon = QIcon()
    for s in APP_ICON_SIZES:
        icon.addPixmap(app_icon_pixmap(s))
    return icon


def make_icon(kind: str, size: int = 22) -> QIcon:
    """Return a clean, self-drawn toolbar/button icon."""
    pm, p = _make_pixmap(size)
    s = float(size)
    stroke = QColor("#2c3e50")
    accent = QColor("#2563eb")
    pen = QPen(stroke, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)

    if kind == "open":
        path = QPainterPath()
        path.moveTo(s * 0.14, s * 0.30)
        path.lineTo(s * 0.40, s * 0.30)
        path.lineTo(s * 0.48, s * 0.40)
        path.lineTo(s * 0.86, s * 0.40)
        path.lineTo(s * 0.80, s * 0.78)
        path.lineTo(s * 0.14, s * 0.78)
        path.closeSubpath()
        p.setBrush(QBrush(QColor("#dbeafe")))
        p.drawPath(path)

    elif kind == "save":
        p.setBrush(QBrush(QColor("#e2e8f0")))
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.16, s * 0.64, s * 0.68), 2, 2)
        p.setBrush(QBrush(QColor("#ffffff")))
        p.drawRect(QRectF(s * 0.30, s * 0.16, s * 0.36, s * 0.24))
        p.drawRect(QRectF(s * 0.28, s * 0.54, s * 0.44, s * 0.28))

    elif kind == "camera":
        p.setBrush(QBrush(QColor("#e2e8f0")))
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.30, s * 0.72, s * 0.50), 3, 3)
        p.drawRect(QRectF(s * 0.36, s * 0.20, s * 0.28, s * 0.10))
        p.setBrush(QBrush(accent))
        p.drawEllipse(QPointF(s * 0.50, s * 0.55), s * 0.15, s * 0.15)

    elif kind == "reset_view":
        rect = QRectF(s * 0.20, s * 0.20, s * 0.60, s * 0.60)
        p.setPen(QPen(accent, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(rect, 35 * 16, 285 * 16)
        p.drawLine(QPointF(s * 0.72, s * 0.22), QPointF(s * 0.80, s * 0.35))
        p.drawLine(QPointF(s * 0.72, s * 0.22), QPointF(s * 0.60, s * 0.30))

    elif kind == "settings":
        p.setPen(QPen(stroke, 1.8))
        p.setBrush(QBrush(QColor("#e2e8f0")))
        p.drawEllipse(QPointF(s * 0.50, s * 0.50), s * 0.28, s * 0.28)
        p.setBrush(QBrush(QColor("#ffffff")))
        p.drawEllipse(QPointF(s * 0.50, s * 0.50), s * 0.11, s * 0.11)
        for dx, dy in ((0, -0.38), (0, 0.38), (-0.38, 0), (0.38, 0)):
            p.drawLine(
                QPointF(s * (0.50 + dx * 0.72), s * (0.50 + dy * 0.72)),
                QPointF(s * (0.50 + dx), s * (0.50 + dy)),
            )

    elif kind == "warning":
        tri = QPainterPath()
        tri.moveTo(s * 0.50, s * 0.14)
        tri.lineTo(s * 0.86, s * 0.82)
        tri.lineTo(s * 0.14, s * 0.82)
        tri.closeSubpath()
        p.setPen(QPen(QColor("#b45309"), 1.6))
        p.setBrush(QBrush(QColor("#fef3c7")))
        p.drawPath(tri)
        p.drawLine(QPointF(s * 0.50, s * 0.38), QPointF(s * 0.50, s * 0.58))
        p.drawPoint(QPointF(s * 0.50, s * 0.70))

    elif kind == "molecule":
        p.setPen(QPen(stroke, 2.0))
        p.drawLine(QPointF(s * 0.28, s * 0.66), QPointF(s * 0.50, s * 0.34))
        p.drawLine(QPointF(s * 0.72, s * 0.66), QPointF(s * 0.50, s * 0.34))
        p.setBrush(QBrush(QColor("#ef4444")))
        p.drawEllipse(QPointF(s * 0.50, s * 0.34), s * 0.14, s * 0.14)
        p.setBrush(QBrush(QColor("#ffffff")))
        p.drawEllipse(QPointF(s * 0.28, s * 0.66), s * 0.10, s * 0.10)
        p.drawEllipse(QPointF(s * 0.72, s * 0.66), s * 0.10, s * 0.10)

    p.end()
    return QIcon(pm)
