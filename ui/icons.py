"""In-code vector icons drawn with QPainter (no external assets or deps)."""
import math

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import (
    QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
)


def make_swatch_icon(color_str: str, size: int = 14) -> QIcon:
    """Small filled color dot used by accent buttons."""
    scale = 3
    px = max(8, int(size) * scale)
    pix = QPixmap(px, px)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(QPen(QColor(255, 255, 255, 60), max(1.0, px * 0.04)))
    p.setBrush(QColor(color_str))
    m = px * 0.1
    p.drawEllipse(QRectF(m, m, px - 2 * m, px - 2 * m))
    p.end()
    return QIcon(pix)


def make_icon(name: str, size: int = 19, color_str: str = "#FFFFFF") -> QIcon:
    """Draw a crisp line icon on a 24x24 grid and return it as a QIcon."""
    scale = 3
    px = max(8, int(size) * scale)
    pix = QPixmap(px, px)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    col = QColor(color_str)
    p.scale(px / 24.0, px / 24.0)
    pen = QPen(col, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if name == "command":
        # Three sliders with knobs
        for y, kx in ((7.0, 15.0), (12.0, 8.5), (17.0, 13.5)):
            if kx - 3.3 > 4.0:
                p.drawLine(QPointF(4.0, y), QPointF(kx - 3.3, y))
            if kx + 3.3 < 20.0:
                p.drawLine(QPointF(kx + 3.3, y), QPointF(20.0, y))
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawEllipse(QPointF(kx, y), 2.5, 2.5)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)

    elif name == "keyboard":
        p.drawRoundedRect(QRectF(2.8, 5.8, 18.4, 12.4), 3.0, 3.0)
        key_xs = (6.6, 9.6, 12.6, 15.6, 18.2)
        for y in (9.2, 11.7):
            for x in key_xs:
                p.drawLine(QPointF(x - 0.05, y), QPointF(x + 0.05, y))
        p.drawLine(QPointF(6.4, 14.5), QPointF(6.5, 14.5))
        p.drawLine(QPointF(9.2, 14.5), QPointF(14.8, 14.5))
        p.drawLine(QPointF(17.5, 14.5), QPointF(17.6, 14.5))

    elif name == "settings":
        for i in range(8):
            ang = math.radians(i * 45.0)
            ca, sa = math.cos(ang), math.sin(ang)
            p.drawLine(
                QPointF(12.0 + ca * 6.1, 12.0 + sa * 6.1),
                QPointF(12.0 + ca * 8.7, 12.0 + sa * 8.7),
            )
        p.drawEllipse(QPointF(12.0, 12.0), 5.3, 5.3)
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(QPointF(12.0, 12.0), 1.9, 1.9)

    elif name == "appearance":
        # Half-filled circle (theme / appearance)
        path = QPainterPath()
        path.moveTo(12.0, 4.4)
        path.arcTo(QRectF(4.4, 4.4, 15.2, 15.2), 90.0, 180.0)
        path.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawPath(path)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(12.0, 12.0), 7.6, 7.6)

    elif name == "player":
        p.drawRoundedRect(QRectF(2.6, 4.8, 18.8, 14.4), 3.4, 3.4)
        tri = QPainterPath()
        tri.moveTo(10.0, 8.6)
        tri.lineTo(16.4, 12.0)
        tri.lineTo(10.0, 15.4)
        tri.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawPath(tri)

    elif name == "server":
        # Globe
        p.drawEllipse(QPointF(12.0, 12.0), 7.8, 7.8)
        p.drawEllipse(QPointF(12.0, 12.0), 3.5, 7.8)
        p.drawLine(QPointF(4.2, 12.0), QPointF(19.8, 12.0))

    elif name == "folder":
        path = QPainterPath()
        path.moveTo(3.0, 8.0)
        path.quadTo(3.0, 6.2, 4.8, 6.2)
        path.lineTo(9.2, 6.2)
        path.lineTo(11.2, 8.4)
        path.lineTo(19.2, 8.4)
        path.quadTo(21.0, 8.4, 21.0, 10.2)
        path.lineTo(21.0, 17.0)
        path.quadTo(21.0, 18.8, 19.2, 18.8)
        path.lineTo(4.8, 18.8)
        path.quadTo(3.0, 18.8, 3.0, 17.0)
        path.closeSubpath()
        p.drawPath(path)

    elif name == "back":
        p.drawLine(QPointF(19.0, 12.0), QPointF(5.4, 12.0))
        p.drawPolyline(QPolygonF([
            QPointF(11.4, 6.0), QPointF(5.4, 12.0), QPointF(11.4, 18.0),
        ]))

    elif name == "sun":
        p.drawEllipse(QPointF(12.0, 12.0), 3.4, 3.4)
        for i in range(8):
            ang = math.radians(i * 45.0)
            ca, sa = math.cos(ang), math.sin(ang)
            p.drawLine(
                QPointF(12.0 + ca * 6.1, 12.0 + sa * 6.1),
                QPointF(12.0 + ca * 8.6, 12.0 + sa * 8.6),
            )

    elif name == "moon":
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(QPointF(11.2, 12.0), 7.4, 7.4)
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.setBrush(QColor(0, 0, 0))
        p.drawEllipse(QPointF(15.8, 9.0), 6.4, 6.4)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)

    else:
        p.drawEllipse(QPointF(12.0, 12.0), 6.0, 6.0)

    p.end()
    return QIcon(pix)
