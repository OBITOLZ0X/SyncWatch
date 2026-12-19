"""In-code vector icons drawn with QPainter (no external assets or deps)."""
import math
import os

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import (
    QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
)

from core.paths import get_icon_path

LOGO_BG = "#F5F5F5"
LOGO_FG = "#0B0B0C"


def make_logo_image(
    size: int,
    background: str = LOGO_BG,
    foreground: str = LOGO_FG,
    supersample: int = 4,
) -> QImage:
    """Draw the SyncWatch mono app mark (eye + sync arrows on a mono tile)."""
    px = max(8, int(size))
    ss = max(1, int(supersample))
    work = px * ss
    img = QImage(work, work, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(work / 256.0, work / 256.0)

    # Mono rounded tile with a hairline edge so it reads on light surfaces.
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(background))
    p.drawRoundedRect(QRectF(0, 0, 256, 256), 58, 58)
    p.setPen(QPen(QColor(0, 0, 0, 40), 3.0))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(1.5, 1.5, 253, 253), 57, 57)

    col = QColor(foreground)
    cx = cy = 128.0
    r = 77.0

    # Two clockwise sync arcs (Qt positive angles are CCW; negative span = CW).
    pen = QPen(col, 14.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
    p.drawArc(rect, 195 * 16, -150 * 16)   # ends at 45 deg
    p.drawArc(rect, 15 * 16, -150 * 16)    # ends at 225 deg

    def _arrow_head(angle_deg: float):
        a = math.radians(angle_deg)
        ux, uy = math.cos(a), -math.sin(a)       # radial outward (screen y down)
        tx, ty = math.sin(a), math.cos(a)        # clockwise tangent (screen)
        base = QPointF(cx + r * ux, cy + r * uy)
        tip = QPointF(base.x() + tx * 17, base.y() + ty * 17)
        c1 = QPointF(base.x() - tx * 3 + ux * 13, base.y() - ty * 3 + uy * 13)
        c2 = QPointF(base.x() - tx * 3 - ux * 13, base.y() - ty * 3 - uy * 13)
        path = QPainterPath(tip)
        path.lineTo(c1)
        path.lineTo(c2)
        path.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawPath(path)

    _arrow_head(45)
    _arrow_head(225)

    # Eye outline + pupil.
    eye = QPainterPath()
    eye.moveTo(73, 130)
    eye.quadTo(96, 98, 128, 98)
    eye.quadTo(160, 98, 183, 130)
    eye.quadTo(160, 162, 128, 162)
    eye.quadTo(96, 162, 73, 130)
    eye.closeSubpath()
    p.setPen(QPen(col, 12.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawPath(eye)
    p.setPen(Qt.NoPen)
    p.setBrush(col)
    p.drawEllipse(QPointF(128, 130), 16.5, 16.5)

    p.end()
    return img.scaled(px, px, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def make_logo_pixmap(logical_size: int, dpr: float = 0.0) -> QPixmap:
    """High-DPI QPixmap of the mono app mark for the top-bar brand tile."""
    size = max(8, int(logical_size))
    if dpr <= 0:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        dpr = float(app.devicePixelRatio()) if app is not None else 1.0
        dpr = max(2.0, dpr)
    px = max(8, int(round(size * dpr)))
    pix = QPixmap.fromImage(make_logo_image(px, supersample=4))
    pix.setDevicePixelRatio(dpr)
    return pix


def make_app_icon_pixmap(logical_size: int) -> QPixmap:
    """High-DPI pixmap of the real app icon (falls back to the mono mark)."""
    size = max(8, int(logical_size))
    icon_file = get_icon_path()
    if os.path.isfile(icon_file):
        icon = QIcon(icon_file)
        if not icon.isNull():
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
            dpr = float(app.devicePixelRatio()) if app is not None else 1.0
            dpr = max(2.0, dpr)
            px = max(8, int(round(size * dpr)))
            pix = icon.pixmap(px, px)
            if not pix.isNull():
                pix.setDevicePixelRatio(dpr)
                return pix
    return make_logo_pixmap(size)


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

    elif name == "refresh":
        # Clean clockwise circular arrow (open ring + arrowhead up-right)
        cx, cy, r = 12.0, 12.0, 7.6
        rect = QRectF(cx - r, cy - r, r * 2.0, r * 2.0)
        start_deg, sweep_deg = 52.0, -296.0
        path = QPainterPath()
        path.arcMoveTo(rect, start_deg)
        path.arcTo(rect, start_deg, sweep_deg)
        p.drawPath(path)
        ang = math.radians(start_deg)
        px, py = cx + r * math.cos(ang), cy - r * math.sin(ang)
        tx, ty = math.sin(ang), math.cos(ang)  # clockwise tangent at arc start
        nx, ny = -ty, tx
        tip = (px + tx * 2.2, py + ty * 2.2)
        bx, by = px - tx * 2.2, py - ty * 2.2
        tri = QPainterPath()
        tri.moveTo(tip[0], tip[1])
        tri.lineTo(bx + nx * 2.9, by + ny * 2.9)
        tri.lineTo(bx - nx * 2.9, by - ny * 2.9)
        tri.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawPath(tri)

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
