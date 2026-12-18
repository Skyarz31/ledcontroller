"""Icône de l'application, dessinée : un écran entouré de LED, sur le dégradé bleu -> rose."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QLinearGradient, QPainter, QPen, QPixmap

BLUE, PINK = "#395FCE", "#FF8395"


def make_pixmap(size: int) -> QPixmap:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = float(size)

    bg = QLinearGradient(QPointF(0, s), QPointF(s, 0))
    bg.setColorAt(0.0, QColor(BLUE))
    bg.setColorAt(1.0, QColor(PINK))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(bg)
    painter.drawRoundedRect(QRectF(0, 0, s, s), s * 0.23, s * 0.23)

    # écran
    screen = QRectF(s * 0.24, s * 0.29, s * 0.52, s * 0.42)
    painter.setBrush(QColor(255, 255, 255, 60))
    painter.setPen(QPen(QColor("white"), max(1.0, s * 0.035)))
    painter.drawRoundedRect(screen, s * 0.05, s * 0.05)

    # LED autour
    if size >= 32:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("white"))
        r = s * 0.026
        for i in range(5):
            t = screen.left() + screen.width() * (i + 0.5) / 5
            painter.drawEllipse(QPointF(t, screen.top() - s * 0.085), r, r)
            painter.drawEllipse(QPointF(t, screen.bottom() + s * 0.085), r, r)
        for i in range(3):
            t = screen.top() + screen.height() * (i + 0.5) / 3
            painter.drawEllipse(QPointF(screen.left() - s * 0.085, t), r, r)
            painter.drawEllipse(QPointF(screen.right() + s * 0.085, t), r, r)
    painter.end()
    return QPixmap.fromImage(image)


def make_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(make_pixmap(size))
    return icon


def save_ico(path: Path) -> Path:
    """Écrit un .ico multi-tailles (pour l'exécutable)."""
    from PIL import Image
    import io

    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    make_pixmap(256).save(buffer, "PNG")
    image = Image.open(io.BytesIO(bytes(data)))
    image.save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return path
