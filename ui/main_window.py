"""
SyncWatch - Main window (Obsidian Emerald UI).

Single-screen layout: top bar with brand, Best Server banner and icon actions;
left column with server discovery; right column with Room setup + Room invite
side by side on the same screen. The Settings button in the top bar switches
to a categorized Settings view (Appearance & UI, Player & Paths, GitHub
Servers). All existing sync/server behaviour is preserved.
"""
import logging
import math
import os
from threading import Thread

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QSpinBox, QFileDialog, QMessageBox, QStackedWidget,
    QFrame, QSizePolicy, QDialog, QApplication,
    QScrollArea, QGraphicsOpacityEffect,
)
from PySide6.QtCore import (
    Qt, QTimer, QSettings, Signal, QPropertyAnimation, QEasingCurve, QSize,
    QRectF, QPointF,
)
from PySide6.QtGui import (
    QFont, QPainter, QPen, QColor, QIcon, QPixmap, QKeySequence, QShortcut,
    QPainterPath, QPolygonF,
)

from . import styles
from .room_window import RoomWindow
from .widgets import (
    LocalStore, ToastManager, SparklineWidget, ElidedLabel, attach_hover_lift,
    animate_hover_lift, fade_in, pulse, best_server, quality_for_ping,
    country_code_for, rel_time, server_short_name, CommandPalette,
    ShortcutsOverlay, SessionSummaryDialog, format_duration,
)
from core.client import SyncClient
from core.vlc_controller import VLCController
from core.mpv_controller import MPVController
from core.display import server_display_addr
from core.token_utils import decode_token, encode_server_token
from core.paths import get_settings_path
from core.servers_manager import ServersManager
from core.registry_config import (
    DEFAULT_BRANCH,
    DEFAULT_PATH,
    DEFAULT_REPO,
    ENV_BRANCH,
    ENV_PATH,
    ENV_REPO,
)

log = logging.getLogger(__name__)

_MEDIA_EXTS = {
    ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v",
    ".mpg", ".mpeg", ".ts", ".mp3", ".flac", ".ogg", ".wav",
}


# ── Loading overlay components ────────────────────────────

class _SpinnerWidget(QWidget):
    """Animated spinning arc (static when reduced motion is enabled)."""

    def __init__(self, parent=None, size=52):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(25)

    def _tick(self):
        if styles.REDUCED_MOTION:
            return
        self._angle = (self._angle - 10) % 360
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(styles.ACCENT), 4, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        r = self.rect().adjusted(8, 8, -8, -8)
        p.drawArc(r, self._angle * 16, 270 * 16)
        p.end()


# ── Scan progress widget (shown inline inside server list) ───

class ScanProgressWidget(QFrame):
    """Inline widget showing only a spinner and 'Scanning servers' text."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("scanProgressWidget")
        self._apply_style()

        inner = QVBoxLayout(self)
        inner.setAlignment(Qt.AlignCenter)
        inner.setSpacing(12)
        inner.setContentsMargins(24, 24, 24, 24)

        self._spinner = _SpinnerWidget(self, size=38)
        inner.addWidget(self._spinner, alignment=Qt.AlignCenter)

        self._title = QLabel("Scanning servers\u2026")
        self._title.setFont(QFont("Segoe UI", 13, QFont.Bold))
        self._title.setStyleSheet(f"color: {styles.TEXT};")
        self._title.setAlignment(Qt.AlignCenter)
        inner.addWidget(self._title)

        self._sub = QLabel("Measuring live room latency \u00B7 no extra traffic")
        self._sub.setObjectName("mutedLabel")
        self._sub.setAlignment(Qt.AlignCenter)
        inner.addWidget(self._sub)

    def _apply_style(self):
        self.setStyleSheet(f"""
            QFrame#scanProgressWidget {{
                background-color: {styles.BG_OVERLAY};
                border: 1px solid {styles.BORDER};
                border-radius: 12px;
            }}
            QLabel {{ background: transparent; }}
        """)

    def update_progress(self, current: int, total: int, srv: dict, status_msg: str):
        """Stub — no progress details shown to keep UI clean."""
        pass

    def reset_progress(self):
        """Stub — no progress details to reset."""
        pass

    def refresh_styles(self):
        """Re-apply theme styles after theme change."""
        self._apply_style()
        self._title.setStyleSheet(f"color: {styles.TEXT};")


class LoadingDialog(QDialog):
    """Modal loading overlay with spinner and status text (for room validation)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setModal(True)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(420, 220)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        self._frame = QFrame()
        self._frame.setObjectName("loadingFrame")
        lay.addWidget(self._frame)

        inner = QVBoxLayout(self._frame)
        inner.setAlignment(Qt.AlignCenter)
        inner.setSpacing(14)
        inner.setContentsMargins(32, 28, 32, 28)

        self._spinner = _SpinnerWidget(self._frame)
        inner.addWidget(self._spinner, alignment=Qt.AlignCenter)

        self._title = QLabel("Please wait\u2026")
        self._title.setFont(QFont("Segoe UI", 14, QFont.Bold))
        self._title.setAlignment(Qt.AlignCenter)
        inner.addWidget(self._title)

        self._status = QLabel("")
        self._status.setFont(QFont("Segoe UI", 11))
        self._status.setAlignment(Qt.AlignCenter)
        self._status.setWordWrap(True)
        inner.addWidget(self._status)

        self.refresh_styles()

    def set_title(self, text: str):
        self._title.setText(text)

    def set_status(self, text: str):
        self._status.setText(text)

    def refresh_styles(self):
        """Re-apply theme styles after theme change."""
        self._frame.setStyleSheet(f"""
            QFrame#loadingFrame {{
                background-color: {styles.BG_SURFACE};
                border: 1px solid {styles.BORDER};
                border-radius: 16px;
            }}
            QLabel {{ background: transparent; }}
        """)
        self._title.setStyleSheet(f"color: {styles.TEXT};")
        self._status.setStyleSheet(f"color: {styles.TEXT_DIM};")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            event.ignore()
        else:
            super().keyPressEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.parentWidget():
            pr = self.parentWidget().geometry()
            self.move(
                pr.x() + (pr.width() - self.width()) // 2,
                pr.y() + (pr.height() - self.height()) // 2,
            )


# ── Clickable container (best server banners, sidebar cards) ──

class _ClickableFrame(QFrame):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


# ── Server list item widget (modern card) ─────────────────

class ServerCard(QFrame):
    """A single server card shown in the server list.

    Shows favorite toggle, country badge, masked address, live ping, quality
    rating, a ping sparkline and a rooms pill.  Clicking selects the server.
    """

    selected = Signal(dict)
    favorite_toggled = Signal(str, bool)

    def __init__(self, server_data: dict, parent=None, *, is_favorite: bool = False,
                 is_best: bool = False, history=None, compact: bool = False):
        super().__init__(parent)
        self._srv = server_data
        self._selected = False
        self._is_favorite = bool(is_favorite)
        self._is_best = bool(is_best)
        self._compact = bool(compact)
        self.setObjectName("serverCard")
        self.setProperty("compact", self._compact)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(58 if self._compact else 76)
        attach_hover_lift(self, styles.ACCENT)

        # Determine status display
        ping_ms = server_data.get("ping_ms", -1)
        rooms = server_data.get("rooms")
        status_str = server_data.get("status", "unknown")
        self._is_online = (
            status_str == "online"
            and isinstance(ping_ms, (int, float))
            and ping_ms >= 0
        )

        # Address display + labels
        ip_text = server_display_addr(server_data)
        self._country_code = country_code_for(server_data)
        self._name_text = server_short_name(server_data)
        q_label, q_color = quality_for_ping(ping_ms if self._is_online else None)
        self._quality_text = q_label
        self._quality_color = q_color

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 10, 8)
        lay.setSpacing(10)

        # Status indicator dot — NEVER touched by _refresh_style()
        self._dot = QFrame()
        self._dot.setFixedSize(9, 9)
        self._dot.setStyleSheet(
            f"background-color: {styles.GREEN if self._is_online else styles.RED}; "
            f"border-radius: 4px;"
        )
        lay.addWidget(self._dot, alignment=Qt.AlignVCenter)

        # Country code badge
        self._code_badge = QLabel(self._country_code)
        self._code_badge.setFixedSize(34, 26)
        self._code_badge.setAlignment(Qt.AlignCenter)
        self._code_badge.setStyleSheet(
            f"color: {styles.ACCENT}; background-color: {styles.BG_ELEVATED}; "
            f"border: 1px solid {styles.BORDER}; border-radius: 7px; "
            f"font-size: 10px; font-weight: 800; letter-spacing: 0.5px;"
        )
        lay.addWidget(self._code_badge, alignment=Qt.AlignVCenter)

        # Middle: name + masked address / ping / quality
        info_col = QVBoxLayout()
        info_col.setSpacing(2)
        info_col.setContentsMargins(0, 0, 0, 0)

        name_row = QHBoxLayout()
        name_row.setSpacing(6)
        self._ip_label = ElidedLabel(self._name_text, mode=Qt.ElideRight, max_hint_width=150)
        self._ip_label.setFont(QFont("Segoe UI", 12 if compact else 13, QFont.Bold))
        self._ip_label.setStyleSheet(f"color: {styles.TEXT}; background: transparent;")
        name_row.addWidget(self._ip_label, stretch=1)
        if self._is_best:
            best_pill = QLabel("BEST")
            best_pill.setObjectName("bestPill")
            name_row.addWidget(best_pill)
        info_col.addLayout(name_row)

        sub_row = QHBoxLayout()
        sub_row.setSpacing(7)
        self._country_label = ElidedLabel(ip_text, mode=Qt.ElideMiddle, max_hint_width=170)
        self._country_label.setFont(QFont("Segoe UI", 9))
        self._country_label.setStyleSheet(
            f"color: {styles.TEXT_MUTED}; background: transparent; "
            f"font-family: 'Cascadia Mono', 'Consolas', monospace;"
        )
        sub_row.addWidget(self._country_label, stretch=1)

        self._ping_label = None
        self._quality_label = None
        if self._is_online:
            dot_sep = QLabel("\u00B7")
            dot_sep.setStyleSheet(f"color: {styles.TEXT_MUTED}; background: transparent;")
            sub_row.addWidget(dot_sep)
            self._ping_label = QLabel(f"{int(round(ping_ms))} ms")
            self._ping_label.setFont(QFont("Segoe UI", 10, QFont.Bold))
            self._ping_label.setStyleSheet(f"color: {q_color}; background: transparent;")
            self._ping_label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
            sub_row.addWidget(self._ping_label)
            self._quality_label = QLabel(self._quality_text)
            self._quality_label.setStyleSheet(
                f"color: {styles.TEXT_DIM}; font-size: 10px; background: transparent;"
            )
            self._quality_label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
            sub_row.addWidget(self._quality_label)
        info_col.addLayout(sub_row)
        lay.addLayout(info_col, stretch=1)

        # Right: rooms pill + favorite star on top, sparkline underneath
        right_col = QVBoxLayout()
        right_col.setSpacing(2)
        right_col.setContentsMargins(0, 0, 0, 0)
        top_right = QHBoxLayout()
        top_right.setSpacing(4)
        top_right.addStretch()

        self._rooms_badge = None
        self._badge_text = None
        self._rooms_label = None
        self._online_label = None
        self._offline_label = None

        if self._is_online and isinstance(rooms, int) and rooms >= 0:
            self._rooms_badge = QFrame()
            self._rooms_badge.setFixedSize(34, 20)
            r_lay = QVBoxLayout(self._rooms_badge)
            r_lay.setContentsMargins(0, 0, 0, 0)
            r_lay.setAlignment(Qt.AlignCenter)
            self._badge_text = QLabel(str(rooms))
            self._badge_text.setFont(QFont("Segoe UI", 9, QFont.Bold))
            self._badge_text.setAlignment(Qt.AlignCenter)
            r_lay.addWidget(self._badge_text)
            self._rooms_badge.setToolTip(f"{rooms} active room{'s' if rooms != 1 else ''}")
            top_right.addWidget(self._rooms_badge, alignment=Qt.AlignVCenter)
        elif self._is_online:
            self._online_label = QLabel("Online")
            self._online_label.setFont(QFont("Segoe UI", 9, QFont.Bold))
            top_right.addWidget(self._online_label, alignment=Qt.AlignVCenter)
        else:
            self._offline_label = QLabel("Offline")
            self._offline_label.setFont(QFont("Segoe UI", 9))
            top_right.addWidget(self._offline_label, alignment=Qt.AlignVCenter)

        self._star_btn = QPushButton("\u2605" if self._is_favorite else "\u2606")
        self._star_btn.setObjectName("starBtnActive" if self._is_favorite else "starBtn")
        self._star_btn.setCursor(Qt.PointingHandCursor)
        self._star_btn.setFixedSize(24, 24)
        self._star_btn.setFlat(True)
        self._star_btn.setToolTip(
            "Remove from favorites" if self._is_favorite else "Pin to favorites"
        )
        self._star_btn.clicked.connect(self._toggle_favorite)
        top_right.addWidget(self._star_btn, alignment=Qt.AlignVCenter)
        right_col.addLayout(top_right)

        self._spark = SparklineWidget(history or [], height=16)
        self._spark.setFixedWidth(62)
        self._spark.set_color(q_color if self._is_online else styles.TEXT_MUTED)
        right_col.addWidget(self._spark, alignment=Qt.AlignRight)
        lay.addLayout(right_col)

        self._refresh_style()
        self._apply_inline_theme()

    # ── Inline theme helpers ──

    def _badge_style(self) -> str:
        return (
            f"background-color: {styles.ACCENT}; border-radius: 10px;"
        )

    def _apply_inline_theme(self):
        self._dot.setStyleSheet(
            f"background-color: {styles.GREEN if self._is_online else styles.RED}; "
            f"border-radius: 4px;"
        )
        self._code_badge.setStyleSheet(
            f"color: {styles.ACCENT}; background-color: {styles.BG_ELEVATED}; "
            f"border: 1px solid {styles.BORDER}; border-radius: 7px; "
            f"font-size: 10px; font-weight: 800; letter-spacing: 0.5px;"
        )
        self._ip_label.setStyleSheet(f"color: {styles.TEXT}; background: transparent;")
        self._country_label.setStyleSheet(
            f"color: {styles.TEXT_MUTED}; background: transparent; "
            f"font-family: 'Cascadia Mono', 'Consolas', monospace;"
        )
        if self._ping_label:
            self._ping_label.setStyleSheet(
                f"color: {self._quality_color}; background: transparent;"
            )
        if self._quality_label:
            self._quality_label.setStyleSheet(
                f"color: {styles.TEXT_DIM}; font-size: 10px; background: transparent;"
            )
        if self._rooms_badge:
            self._rooms_badge.setStyleSheet(self._badge_style())
        if self._badge_text:
            self._badge_text.setStyleSheet(
                f"color: {styles.BTN_TEXT}; background: transparent;"
            )
        if self._rooms_label:
            self._rooms_label.setStyleSheet(
                f"color: {styles.TEXT_MUTED}; background: transparent;"
            )
        if self._online_label:
            self._online_label.setStyleSheet(
                f"color: {styles.GREEN}; background: transparent;"
            )
        if self._offline_label:
            self._offline_label.setStyleSheet(
                f"color: {styles.TEXT_MUTED}; background: transparent;"
            )
        if self._is_online:
            self._spark.set_color(self._quality_color)
        else:
            self._spark.set_color(styles.TEXT_MUTED)
        self._star_btn.setObjectName(
            "starBtnActive" if self._is_favorite else "starBtn"
        )
        self._star_btn.style().unpolish(self._star_btn)
        self._star_btn.style().polish(self._star_btn)
        self._update_responsive()

    def _update_responsive(self):
        """Hide secondary details when the card gets narrow (responsive card)."""
        w = self.width()
        if w <= 0:
            return
        show_quality = w >= 400
        show_spark = w >= 345
        if self._quality_label is not None and self._quality_label.isHidden() == show_quality:
            self._quality_label.setVisible(show_quality)
        if self._spark.isHidden() == show_spark:
            self._spark.setVisible(show_spark)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_responsive()

    def refresh_theme(self):
        """Re-apply all inline styles with current theme colors."""
        self._refresh_style()
        self._apply_inline_theme()

    def _refresh_style(self):
        """Apply current state (selected/hovered) to the card stylesheet.

        The dot (self._dot) is NEVER touched here — it stays green/red from
        creation.
        """
        if self._selected:
            self.setStyleSheet(f"""
                QFrame#serverCard {{
                    background-color: {styles.BG_SELECTED};
                    border: 1px solid {styles.ACCENT};
                    border-radius: 12px;
                }}
                QFrame#serverCard:hover {{
                    background-color: {styles.BG_SELECTED};
                    border-color: {styles.ACCENT};
                }}
            """)
        else:
            self.setStyleSheet(f"""
                QFrame#serverCard {{
                    background-color: {styles.BG_OVERLAY};
                    border: 1px solid {styles.BORDER};
                    border-radius: 12px;
                }}
                QFrame#serverCard:hover {{
                    background-color: {styles.BG_HOVER};
                    border-color: {styles.ACCENT};
                }}
            """)

    def set_selected(self, state: bool):
        """Mark card as selected (highlighted) or not, without touching the dot."""
        self._selected = bool(state)
        self._refresh_style()

    def _toggle_favorite(self):
        self._is_favorite = not self._is_favorite
        self._star_btn.setText("\u2605" if self._is_favorite else "\u2606")
        self._star_btn.setToolTip(
            "Remove from favorites" if self._is_favorite else "Pin to favorites"
        )
        self._star_btn.setObjectName(
            "starBtnActive" if self._is_favorite else "starBtn"
        )
        self._star_btn.style().unpolish(self._star_btn)
        self._star_btn.style().polish(self._star_btn)
        self.favorite_toggled.emit(self._srv.get("url", ""), self._is_favorite)

    def enterEvent(self, event):
        self._refresh_style()
        animate_hover_lift(self, True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._refresh_style()
        animate_hover_lift(self, False)
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.selected.emit(self._srv)
        super().mouseReleaseEvent(event)


# ── Modern vector-style icons (drawn locally with QPainter, no assets) ──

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


class MainWindow(QWidget):
    """Start screen — Host (on servers), Join, or configure Settings."""

    _sig_servers_ready = Signal(list)  # servers list from background thread
    _sig_scan_progress = Signal(int, int, dict, str)  # current, total, srv, msg

    def __init__(self):
        super().__init__()
        self.setWindowTitle("SyncWatch")
        self.setMinimumSize(900, 620)
        self.resize(1140, 760)

        # Local UI preferences (persisted in the existing INI settings file)
        self._local_store = LocalStore()
        styles.set_accent(self._local_store.accent())
        styles.set_reduced_motion(self._local_store.reduced_motion())
        self._compact = self._local_store.compact_mode()

        # Center on screen
        screen = QApplication.primaryScreen().availableGeometry()
        w, h = 1140, 760
        self.move(
            screen.x() + (screen.width() - w) // 2,
            screen.y() + (screen.height() - h) // 2,
        )

        self._qsettings = QSettings(get_settings_path(), QSettings.IniFormat)
        self._room_window = None
        self._servers_manager = ServersManager()
        self._selected_server: dict = {}
        self._all_servers: list = []
        self._best_server: dict | None = None
        self._scanning = False
        self._favorite_filter = False
        self._ui_ready = False
        self._last_summary: dict | None = None
        self._summary_dialog = None
        self._palette_dialog = None

        # Validation state
        self._loading_dialog = None
        self._scan_progress_widget = None
        self._val_client = None
        self._val_params = {}
        self._val_handled = False
        self._val_timer = None
        self._room_closing_in_progress = False  # Prevents double-show between about_to_close and closed
        self._sig_servers_ready.connect(self._on_servers_fetched)
        self._sig_scan_progress.connect(self._on_scan_progress)

        self._build_ui()
        self._load_settings()
        self._wire_shortcuts()
        self._ui_ready = True
        self._refresh_icon()
        if self._stack.currentIndex() == 0 and not self._all_servers:
            QTimer.singleShot(0, lambda: self._refresh_server_list())

    # ──────────────────────────────────────────────────────
    #  UI
    # ──────────────────────────────────────────────────────

    def _build_ui(self):
        self.setProperty("compact", bool(self._compact))
        self.setStyleSheet(styles.get_style())

        root = QVBoxLayout(self)
        root.setSpacing(0)
        root.setContentsMargins(0, 0, 0, 0)

        root.addWidget(self._build_top_bar())

        # ── Stacked views: 0 = main (servers + room setup + room invite), 1 = settings ──
        self._stack = QStackedWidget()
        self._stack.addWidget(self._panel_main())
        self._stack.addWidget(self._panel_settings())
        root.addWidget(self._stack, stretch=1)

        self._toast_manager = ToastManager(self)
        self._switch(0)

    # ── Top bar ───────────────────────────────────────────

    def _build_top_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("topBar")
        bar.setFixedHeight(56 if self._compact else 60)
        self._top_bar = bar

        lay = QHBoxLayout(bar)
        lay.setContentsMargins(18, 6, 18, 6)
        lay.setSpacing(12)

        # Brand block
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        mark = QLabel("S")
        mark.setObjectName("brandMark")
        mark.setFixedSize(38, 38)
        mark.setAlignment(Qt.AlignCenter)
        brand_row.addWidget(mark)
        title_col = QVBoxLayout()
        title_col.setSpacing(0)
        title_col.setContentsMargins(0, 0, 0, 0)
        title = QLabel("SyncWatch")
        title.setObjectName("brandTitle")
        title_col.addWidget(title)
        sub = QLabel("WATCH TOGETHER")
        sub.setObjectName("brandSub")
        title_col.addWidget(sub)
        brand_row.addLayout(title_col)
        lay.addLayout(brand_row)

        # Best server banner (always visible in the top bar)
        self._best_banner = _ClickableFrame()
        self._best_banner.setObjectName("bestBanner")
        self._best_banner.setToolTip("Select the fastest online server")
        self._best_banner.setMinimumWidth(250)
        self._best_banner.setMinimumHeight(42)
        self._best_banner.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        bb = QHBoxLayout(self._best_banner)
        bb.setContentsMargins(14, 5, 12, 5)
        bb.setSpacing(12)

        left_b = QVBoxLayout()
        left_b.setSpacing(0)
        self._best_title_lbl = QLabel("BEST SERVER")
        self._best_title_lbl.setObjectName("tinyLabel")
        left_b.addWidget(self._best_title_lbl)
        self._best_name_lbl = ElidedLabel(
            "Scanning servers\u2026", mode=Qt.ElideRight, max_hint_width=240
        )
        self._best_name_lbl.setStyleSheet(
            f"color: {styles.TEXT}; font-size: 13px; font-weight: 700; background: transparent;"
        )
        left_b.addWidget(self._best_name_lbl)
        bb.addLayout(left_b, stretch=1)

        self._best_meta_lbl = ElidedLabel("", mode=Qt.ElideRight, max_hint_width=280)
        self._best_meta_lbl.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self._best_meta_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._best_meta_lbl.setStyleSheet(
            f"color: {styles.TEXT_DIM}; font-size: 11px; font-weight: 600; background: transparent;"
        )
        bb.addWidget(self._best_meta_lbl)

        self._best_use_lbl = QLabel("Use \u2192")
        self._best_use_lbl.setStyleSheet(
            f"color: {styles.TEXT_MUTED}; font-size: 11px; font-weight: 800; background: transparent;"
        )
        bb.addWidget(self._best_use_lbl)
        self._best_banner.clicked.connect(self._use_best_server)
        lay.addWidget(self._best_banner, stretch=1)

        # Action icon buttons
        actions = QHBoxLayout()
        actions.setSpacing(6)

        self._palette_btn = QPushButton()
        self._palette_btn.setObjectName("topIconBtn")
        self._palette_btn.setFixedSize(38, 38)
        self._palette_btn.setIconSize(QSize(19, 19))
        self._palette_btn.setToolTip("Command palette (Ctrl+K)")
        self._palette_btn.setCursor(Qt.PointingHandCursor)
        self._palette_btn.clicked.connect(self._open_command_palette)
        actions.addWidget(self._palette_btn)

        self._shortcuts_btn = QPushButton()
        self._shortcuts_btn.setObjectName("topIconBtn")
        self._shortcuts_btn.setFixedSize(38, 38)
        self._shortcuts_btn.setIconSize(QSize(19, 19))
        self._shortcuts_btn.setToolTip("Keyboard shortcuts (F1)")
        self._shortcuts_btn.setCursor(Qt.PointingHandCursor)
        self._shortcuts_btn.clicked.connect(self._open_shortcuts)
        actions.addWidget(self._shortcuts_btn)

        self._settings_btn = QPushButton("  Settings")
        self._settings_btn.setObjectName("topSettingsBtn")
        self._settings_btn.setFixedHeight(38)
        self._settings_btn.setIconSize(QSize(18, 18))
        self._settings_btn.setToolTip("Open settings (Ctrl+,)")
        self._settings_btn.setCursor(Qt.PointingHandCursor)
        self._settings_btn.clicked.connect(self._toggle_settings)
        actions.addWidget(self._settings_btn)

        lay.addLayout(actions)
        return bar

    @staticmethod
    def _set_obj_name(widget, name: str):
        if widget.objectName() == name:
            return
        widget.setObjectName(name)
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def _toggle_settings(self):
        if self._stack.currentIndex() == 1:
            self._switch(0)
        else:
            self._switch(2)

    def _switch(self, idx: int):
        """Switch views: 0 = main screen, 1 = main + focus Room invite, 2 = Settings."""
        try:
            idx = int(idx)
        except (TypeError, ValueError):
            idx = 0
        idx = max(0, min(idx, 2))
        page = 1 if idx == 2 else 0
        changed = page != self._stack.currentIndex()
        self._stack.setCurrentIndex(page)
        self._update_topbar_state()

        if changed and not styles.REDUCED_MOTION:
            fade_in(self._stack.currentWidget(), styles.MOTION_NORMAL)

        if idx == 1:
            self._refresh_recent_tokens()
            if hasattr(self, "j_url"):
                self.j_url.setFocus()
                self.j_url.selectAll()
        if idx == 0 and not self._all_servers and self._ui_ready and not self._scanning:
            self._refresh_server_list()

    def _update_topbar_state(self):
        if not hasattr(self, "_settings_btn"):
            return
        on = self._stack.currentIndex() == 1
        self._set_obj_name(self._settings_btn, "topSettingsBtnActive" if on else "topSettingsBtn")
        self._settings_btn.setToolTip(
            "Back to main screen (Ctrl+,)" if on else "Open settings (Ctrl+,)"
        )
        self._refresh_icon()

    def _focus_host_setup(self):
        self._switch(0)
        if not self.h_user_server.text().strip():
            self.h_user_server.setFocus()
            self.h_user_server.selectAll()
        else:
            self.h_room_server.setFocus()
            self.h_room_server.selectAll()

    # ── Helper: labelled input ────────────────────────────

    @staticmethod
    def _field(label_text: str, widget, layout: QVBoxLayout):
        lbl = QLabel(label_text)
        lbl.setObjectName("fieldLabel")
        layout.addWidget(lbl)
        layout.addWidget(widget)
        layout.addSpacing(2)

    # ── Main screen: servers (left) + Room setup / Room invite (right) ──

    def _panel_main(self) -> QWidget:
        p = QWidget()
        outer = QHBoxLayout(p)
        outer.setContentsMargins(22, 12, 22, 12)
        outer.setSpacing(16)

        # ── Left column: server discovery ──
        left_wrap = QWidget()
        left_wrap.setObjectName("pagePane")
        left_col = QVBoxLayout(left_wrap)
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(10)

        # Search + favorites filter + refresh row
        search_row = QHBoxLayout()
        search_row.setSpacing(8)

        self._server_search = QLineEdit()
        self._server_search.setPlaceholderText("Search servers, countries, regions\u2026")
        self._server_search.setClearButtonEnabled(True)
        self._server_search.textChanged.connect(self._filter_server_list)
        search_row.addWidget(self._server_search, stretch=1)

        self._fav_filter_btn = QPushButton("\u2605  Favorites")
        self._fav_filter_btn.setObjectName("chipBtn")
        self._fav_filter_btn.setCursor(Qt.PointingHandCursor)
        self._fav_filter_btn.setFixedHeight(36)
        self._fav_filter_btn.setToolTip("Show only pinned servers (Ctrl+Shift+F)")
        self._fav_filter_btn.clicked.connect(self._toggle_favorite_filter)
        search_row.addWidget(self._fav_filter_btn)

        self._server_refresh_btn = QPushButton()
        self._server_refresh_btn.setObjectName("refreshBtn")
        self._server_refresh_btn.setFixedSize(36, 36)
        self._server_refresh_btn.setIconSize(QSize(18, 18))
        self._server_refresh_btn.setToolTip("Refresh server list (F5)")
        self._server_refresh_btn.setCursor(Qt.PointingHandCursor)
        self._server_refresh_btn.clicked.connect(lambda: self._refresh_server_list(force=True))
        search_row.addWidget(self._server_refresh_btn)

        left_col.addLayout(search_row)

        # Server list — QStackedWidget inside a bordered container
        self._server_list_container = QFrame()
        self._server_list_container.setObjectName("serverListContainer")
        slc_lay = QVBoxLayout(self._server_list_container)
        slc_lay.setContentsMargins(6, 6, 6, 6)
        slc_lay.setSpacing(0)

        self._server_list_stack = QStackedWidget()
        self._server_list_stack.setMinimumHeight(170)

        # Page 0: loading spinner
        spinner_page = QWidget()
        spinner_page.setStyleSheet("background: transparent;")
        sp_lay = QVBoxLayout(spinner_page)
        sp_lay.setAlignment(Qt.AlignCenter)
        sp_lay.setSpacing(10)
        sp_lay.setContentsMargins(0, 0, 0, 0)
        self._server_list_spinner = _SpinnerWidget(spinner_page, size=36)
        sp_lay.addWidget(self._server_list_spinner, alignment=Qt.AlignCenter)
        sp_lbl = QLabel("Fetching servers\u2026")
        sp_lbl.setAlignment(Qt.AlignCenter)
        sp_lbl.setFont(QFont("Segoe UI", 11))
        sp_lbl.setStyleSheet(f"color: {styles.TEXT_DIM}; background: transparent;")
        sp_lay.addWidget(sp_lbl, alignment=Qt.AlignCenter)
        self._server_list_stack.addWidget(spinner_page)

        # Page 1: actual list (scrollable cards)
        list_page = QFrame()
        list_page.setObjectName("serverListPage")
        lp_lay = QVBoxLayout(list_page)
        lp_lay.setContentsMargins(0, 0, 0, 0)
        lp_lay.setSpacing(0)

        self._server_list_scroll = QScrollArea()
        self._server_list_scroll.setWidgetResizable(True)
        self._server_list_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._server_list_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self._server_list_scroll.setFrameShape(QFrame.NoFrame)
        self._server_list_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self._server_list_content = QWidget()
        self._server_list_content.setStyleSheet("background: transparent;")
        self._server_list_layout = QVBoxLayout(self._server_list_content)
        self._server_list_layout.setContentsMargins(2, 2, 2, 2)
        self._server_list_layout.setSpacing(8)
        self._server_list_layout.addStretch()

        self._server_list_scroll.setWidget(self._server_list_content)
        lp_lay.addWidget(self._server_list_scroll)
        self._server_list_stack.addWidget(list_page)

        # Page 2: scan progress inline (shown during scanning)
        self._scan_progress_widget = ScanProgressWidget()
        self._server_list_stack.addWidget(self._scan_progress_widget)

        slc_lay.addWidget(self._server_list_stack)
        self._server_list_stack.setCurrentIndex(1)
        left_col.addWidget(self._server_list_container, stretch=1)

        self._server_info_label = QLabel("Select a server from the list above")
        self._server_info_label.setObjectName("infoLabel")
        self._server_info_label.setWordWrap(True)
        left_col.addWidget(self._server_info_label)

        outer.addWidget(left_wrap, stretch=1)

        # ── Right column: Room setup + Room invite (scrolls on short windows) ──
        self._host_form_wrap = QWidget()
        self._host_form_wrap.setObjectName("hostForm")
        self._host_form_wrap.setFixedWidth(330 if self._compact else 372)
        wrap_lay = QVBoxLayout(self._host_form_wrap)
        wrap_lay.setContentsMargins(0, 0, 0, 0)
        wrap_lay.setSpacing(0)

        self._right_scroll = QScrollArea()
        self._right_scroll.setWidgetResizable(True)
        self._right_scroll.setFrameShape(QFrame.NoFrame)
        self._right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._right_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self._right_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollArea > QWidget > QWidget { background: transparent; }"
        )

        right_content = QWidget()
        right_content.setObjectName("pagePane")
        form_col = QVBoxLayout(right_content)
        form_col.setContentsMargins(0, 0, 3, 0)
        form_col.setSpacing(10)
        self._server_card = self._build_room_setup_card()
        self._invite_card = self._build_room_invite_card()
        form_col.addWidget(self._server_card)
        form_col.addWidget(self._invite_card)
        form_col.addStretch(1)

        self._right_scroll.setWidget(right_content)
        wrap_lay.addWidget(self._right_scroll)
        outer.addWidget(self._host_form_wrap)
        return p

    def _build_room_setup_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("roomCard")
        sv_lay = QVBoxLayout(card)
        sv_lay.setContentsMargins(16, 12, 16, 10)
        sv_lay.setSpacing(2)

        sv_sec = QLabel("Room setup")
        sv_sec.setObjectName("sectionLabel")
        sv_lay.addWidget(sv_sec)
        sv_hint = QLabel("You control playback once everyone is ready.")
        sv_hint.setObjectName("mutedLabel")
        sv_hint.setWordWrap(True)
        sv_lay.addWidget(sv_hint)
        sv_lay.addSpacing(6)

        # Server room form — username + max users in one row
        srv_row0 = QHBoxLayout()
        srv_row0.setSpacing(10)

        sc_user = QVBoxLayout()
        self.h_user_server = QLineEdit()
        self.h_user_server.setPlaceholderText("Display name")
        self._field("USERNAME", self.h_user_server, sc_user)
        srv_row0.addLayout(sc_user, stretch=3)

        sc_max = QVBoxLayout()
        self.h_max_server = QSpinBox()
        self.h_max_server.setRange(2, 200)
        self.h_max_server.setValue(20)
        self.h_max_server.setButtonSymbols(QSpinBox.UpDownArrows)
        self._field("MAX USERS", self.h_max_server, sc_max)
        srv_row0.addLayout(sc_max, stretch=2)
        sv_lay.addLayout(srv_row0)

        sc1 = QVBoxLayout()
        self.h_room_server = QLineEdit()
        self.h_room_server.setPlaceholderText("e.g. Movie Night")
        self._field("ROOM NAME", self.h_room_server, sc1)
        sv_lay.addLayout(sc1)

        sc2 = QVBoxLayout()
        self.h_pass_server = QLineEdit()
        self.h_pass_server.setPlaceholderText("Optional")
        self.h_pass_server.setEchoMode(QLineEdit.Password)
        self._field("PASSWORD", self.h_pass_server, sc2)
        sv_lay.addLayout(sc2)
        sv_lay.addSpacing(4)

        # Share info + features toggles
        srv_mr = QHBoxLayout()
        srv_mr.setSpacing(10)

        srv_f4 = QFrame()
        srv_f4.setObjectName("miniCard")
        srv_c4 = QVBoxLayout(srv_f4)
        srv_c4.setContentsMargins(8, 6, 8, 6)
        srv_c4.setSpacing(4)
        srv_lbl4 = QLabel("SHARE ROOM INFO")
        srv_lbl4.setObjectName("fieldLabel")
        srv_lbl4.setAlignment(Qt.AlignCenter)
        self._h_srv_share_on = True
        self.h_srv_share_info_btn = QPushButton("Enabled")
        self.h_srv_share_info_btn.setObjectName("toggleOn")
        self.h_srv_share_info_btn.setCursor(Qt.PointingHandCursor)
        self.h_srv_share_info_btn.setFixedHeight(28)
        self.h_srv_share_info_btn.clicked.connect(self._toggle_srv_share_info)
        srv_c4.addWidget(srv_lbl4)
        srv_c4.addWidget(self.h_srv_share_info_btn)
        srv_mr.addWidget(srv_f4, stretch=1)

        srv_f5 = QFrame()
        srv_f5.setObjectName("miniCard")
        srv_c5 = QVBoxLayout(srv_f5)
        srv_c5.setContentsMargins(8, 6, 8, 6)
        srv_c5.setSpacing(4)
        srv_lbl5 = QLabel("USER FEATURES")
        srv_lbl5.setObjectName("fieldLabel")
        srv_lbl5.setAlignment(Qt.AlignCenter)
        self._h_srv_features_on = False
        self.h_srv_features_btn = QPushButton("Disabled")
        self.h_srv_features_btn.setObjectName("toggleOff")
        self.h_srv_features_btn.setCursor(Qt.PointingHandCursor)
        self.h_srv_features_btn.setFixedHeight(28)
        self.h_srv_features_btn.clicked.connect(self._toggle_srv_features)
        srv_c5.addWidget(srv_lbl5)
        srv_c5.addWidget(self.h_srv_features_btn)
        srv_mr.addWidget(srv_f5, stretch=1)

        sv_lay.addLayout(srv_mr)
        sv_lay.addSpacing(6)

        self._selected_server_hint = QLabel("No server selected yet")
        self._selected_server_hint.setObjectName("mutedLabel")
        self._selected_server_hint.setWordWrap(True)
        sv_lay.addWidget(self._selected_server_hint)
        sv_lay.addSpacing(4)

        self.btn_host_server = QPushButton("Create Room")
        self.btn_host_server.setObjectName("accentBtn")
        self.btn_host_server.setMinimumHeight(42)
        self.btn_host_server.setFont(QFont("Segoe UI", 12, QFont.Bold))
        self.btn_host_server.setCursor(Qt.PointingHandCursor)
        self.btn_host_server.clicked.connect(self._on_host_server)
        sv_lay.addWidget(self.btn_host_server)
        return card

    def _build_room_invite_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("roomCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 12, 16, 10)
        lay.setSpacing(2)

        sec = QLabel("Room invite")
        sec.setObjectName("sectionLabel")
        lay.addWidget(sec)
        lay.addSpacing(6)

        tok_lbl = QLabel("ROOM TOKEN")
        tok_lbl.setObjectName("fieldLabel")
        lay.addWidget(tok_lbl)
        tok_row = QHBoxLayout()
        tok_row.setSpacing(8)
        self.j_url = QLineEdit()
        self.j_url.setPlaceholderText("Paste the room token here")
        tok_row.addWidget(self.j_url, stretch=1)
        paste_btn = QPushButton("Paste")
        paste_btn.setObjectName("plainBtn")
        paste_btn.setCursor(Qt.PointingHandCursor)
        paste_btn.setToolTip("Paste a token from the clipboard")
        paste_btn.setFixedHeight(36)
        paste_btn.clicked.connect(self._paste_join_token)
        tok_row.addWidget(paste_btn)
        lay.addLayout(tok_row)
        lay.addSpacing(4)

        # Recent local invites (stored locally only)
        self._recent_tokens_box = QWidget()
        self._recent_tokens_box.setObjectName("recentTokensBox")
        rt_lay = QVBoxLayout(self._recent_tokens_box)
        rt_lay.setContentsMargins(0, 0, 0, 0)
        rt_lay.setSpacing(4)
        rt_head = QHBoxLayout()
        rt_head.setSpacing(6)
        rt_lbl = QLabel("RECENT INVITES")
        rt_lbl.setObjectName("fieldLabel")
        rt_head.addWidget(rt_lbl)
        rt_head.addStretch()
        rt_clear = QPushButton("Clear")
        rt_clear.setObjectName("linkBtn")
        rt_clear.setCursor(Qt.PointingHandCursor)
        rt_clear.setFixedHeight(20)
        rt_clear.clicked.connect(self._clear_recent_tokens)
        rt_head.addWidget(rt_clear)
        rt_lay.addLayout(rt_head)
        self._recent_tokens_row = QVBoxLayout()
        self._recent_tokens_row.setSpacing(4)
        rt_lay.addLayout(self._recent_tokens_row)
        self._recent_tokens_box.setVisible(False)
        lay.addWidget(self._recent_tokens_box)
        lay.addSpacing(4)

        self.j_user = QLineEdit()
        self.j_user.setPlaceholderText("Display name")
        self._field("USERNAME", self.j_user, lay)

        self.j_pass = QLineEdit()
        self.j_pass.setPlaceholderText("If required")
        self.j_pass.setEchoMode(QLineEdit.Password)
        self._field("PASSWORD", self.j_pass, lay)

        tip = QLabel(
            "Passwords are never in the token \u2014 ask the host."
        )
        tip.setObjectName("inviteTip")
        tip.setWordWrap(True)
        lay.addSpacing(2)
        lay.addWidget(tip)
        lay.addSpacing(4)

        self.btn_join = QPushButton("Join Room")
        self.btn_join.setObjectName("accentBtn")
        self.btn_join.setMinimumHeight(42)
        self.btn_join.setFont(QFont("Segoe UI", 12, QFont.Bold))
        self.btn_join.setCursor(Qt.PointingHandCursor)
        self.btn_join.clicked.connect(self._on_join)
        lay.addWidget(self.btn_join)
        return card

    # ── Server list helpers (modern card-based) ───────────

    def _refresh_server_list(self, force: bool = False):
        """Fetch servers from GitHub, then scan sequentially with inline progress."""
        if self._scanning:
            return  # Already scanning

        if not self._servers_manager.is_configured():
            self._all_servers = []
            self._best_server = None
            self._clear_server_cards()
            self._server_list_stack.setCurrentIndex(1)
            self._server_info_label.setText(self._servers_manager.setup_instructions())
            self._update_best_widgets([])
            return

        self._scanning = True
        self._clear_server_cards()
        self._server_info_label.setText("Scanning servers\u2026")
        self._best_name_lbl.setText("Scanning servers\u2026")
        self._best_name_lbl.setStyleSheet(
            f"color: {styles.TEXT}; font-size: 13px; font-weight: 700; background: transparent;"
        )
        self._best_meta_lbl.setText("")
        self._best_use_lbl.setStyleSheet(
            f"color: {styles.TEXT_MUTED}; font-size: 11px; font-weight: 800; background: transparent;"
        )
        self._best_banner.setVisible(True)

        # Show the progress widget inside the server list area
        self._scan_progress_widget.reset_progress()
        self._server_list_stack.setCurrentIndex(2)

        def _worker():
            # Step 1: fetch from GitHub (network call)
            servers = self._servers_manager.fetch_servers(force=True)
            if not servers:
                self._sig_servers_ready.emit([])
                return

            # Step 2: parallel scan with progress (much faster)
            def _progress_cb(current, total, srv, msg):
                self._sig_scan_progress.emit(current, total, srv, msg)

            self._servers_manager.scan_servers_parallel(servers, progress_callback=_progress_cb)
            self._sig_servers_ready.emit(servers)

        t = Thread(target=_worker, daemon=True)
        t.start()

    def _on_scan_progress(self, current: int, total: int, srv: dict, msg: str):
        """Update inline progress widget from background thread."""
        if self._scan_progress_widget and self._server_list_stack.currentIndex() == 2:
            try:
                self._scan_progress_widget.update_progress(current, total, srv, msg)
            except RuntimeError:
                pass

    def _on_servers_fetched(self, servers: list):
        """Populate the server list with modern cards."""
        self._scanning = False
        self._all_servers = list(servers)
        self._server_list_stack.setCurrentIndex(1)

        if not servers:
            self._best_server = None
            self._update_best_widgets([])
            if not self._servers_manager.is_configured():
                self._server_info_label.setText(self._servers_manager.setup_instructions())
                return
            err = self._servers_manager.get_last_error()
            self._server_info_label.setText(
                "No servers found. Try refreshing."
                + (f" ({err})" if err else "")
            )
            return

        # Record local-only ping history for sparklines (no extra requests).
        for srv in servers:
            url = srv.get("url", "")
            ping_ms = srv.get("ping_ms", -1)
            if (url and srv.get("status", "online") == "online"
                    and isinstance(ping_ms, (int, float)) and ping_ms >= 0):
                self._local_store.add_ping(url, ping_ms)

        # Auto-cleanup: if a room is connected, ask the server to remove dead servers
        if self._room_window:
            client = getattr(self._room_window, '_client', None)
            if client and client.is_connected:
                try:
                    client.cleanup_response.disconnect()
                except (RuntimeError, TypeError):
                    pass
                client.cleanup_response.connect(self._on_cleanup_result)
                self._servers_manager.cleanup_offline_servers(client, servers)
                log.info("Auto-cleanup request sent to connected server")

        search_text = self._server_search.text().strip().lower()
        self._rebuild_server_cards(servers, search_text)

    def _update_best_widgets(self, servers: list):
        """Refresh the Best Server banner in the top bar (local only)."""
        best = best_server(servers or [])
        self._best_server = best
        self._best_title_lbl.setStyleSheet(
            f"color: {styles.ACCENT}; font-size: 9px; font-weight: 800; letter-spacing: 1px; background: transparent;"
        )
        self._best_banner.setVisible(True)
        if not best:
            self._best_name_lbl.setText(
                "Looking for live servers\u2026" if self._scanning else "No live servers right now"
            )
            self._best_name_lbl.setStyleSheet(
                f"color: {styles.TEXT if self._scanning else styles.TEXT_DIM}; "
                f"font-size: 13px; font-weight: 700; background: transparent;"
            )
            self._best_meta_lbl.setText("")
            self._best_use_lbl.setStyleSheet(
                f"color: {styles.TEXT_MUTED}; font-size: 11px; font-weight: 800; background: transparent;"
            )
            return

        name = server_short_name(best)
        code = country_code_for(best)
        ping_ms = best.get("ping_ms", 0)
        ping_txt = f"{int(round(float(ping_ms)))} ms"
        q_label, q_color = quality_for_ping(ping_ms)
        rooms = best.get("rooms")
        rooms_txt = f" \u00B7 {rooms} room{'s' if rooms != 1 else ''}" if isinstance(rooms, int) and rooms >= 0 else ""

        self._best_name_lbl.setText(name)
        self._best_name_lbl.setStyleSheet(
            f"color: {styles.TEXT}; font-size: 13px; font-weight: 700; background: transparent;"
        )
        self._best_meta_lbl.setText(f"{code} \u00B7 {ping_txt} \u00B7 {q_label}{rooms_txt}")
        self._best_meta_lbl.setStyleSheet(
            f"color: {q_color}; font-size: 11px; font-weight: 700; background: transparent;"
        )
        self._best_use_lbl.setStyleSheet(
            f"color: {styles.ACCENT}; font-size: 11px; font-weight: 800; background: transparent;"
        )

    def _use_best_server(self):
        if not self._best_server:
            self._toast("No live server to select yet.", "info", 1800)
            return
        self._on_card_selected(self._best_server)
        self._toast(
            f"Best server selected: {server_short_name(self._best_server)}",
            "success", 2000, title="BEST SERVER",
        )

    def _rebuild_server_cards(self, servers: list, search_text: str = ""):
        """Rebuild the card list from server data, applying search/favorite filters."""
        selected_url = (self._selected_server or {}).get("url", "")
        self._clear_server_cards(keep_selection=True)
        self._update_best_widgets(servers)

        favs = set(self._local_store.favorites())
        best = self._best_server
        best_url = best.get("url", "") if best else ""

        # Favorites pinned first while preserving original server order otherwise.
        ordered = sorted(
            enumerate(servers),
            key=lambda pair: (0 if pair[1].get("url", "") in favs else 1, pair[0]),
        )

        inserted = 0
        selected_found = False
        for _orig_idx, srv in ordered:
            country = str(srv.get("country", "Unknown") or "Unknown")
            country_code = country_code_for(srv)
            host_ip = str(srv.get("host", "") or "")
            url = str(srv.get("url", "") or "")
            ipv4 = str(srv.get("ipv4", "") or "")
            ipv6 = str(srv.get("ipv6", "") or "")
            short_name = server_short_name(srv)

            if self._favorite_filter and url not in favs:
                continue

            # Apply search filter
            if search_text:
                hay = " ".join((country, country_code, short_name, url, host_ip, ipv4, ipv6)).lower()
                if search_text not in hay:
                    continue

            is_fav = url in favs
            history = self._local_store.history_for(url)
            card = ServerCard(
                srv, is_favorite=is_fav, is_best=(url == best_url),
                history=history, compact=self._compact,
            )
            card.selected.connect(self._on_card_selected)
            card.favorite_toggled.connect(self._on_card_favorite_toggled)
            if url and url == selected_url:
                card.set_selected(True)
                selected_found = True
            self._server_list_layout.insertWidget(
                self._server_list_layout.count() - 1, card
            )
            inserted += 1

        if selected_url and not selected_found:
            self._selected_server = {}

        # Update info label
        online_count = sum(
            1 for s in servers
            if isinstance(s.get("ping_ms"), (int, float)) and s.get("ping_ms", -1) >= 0
        )
        offline_count = len(servers) - online_count
        if inserted == 0:
            if self._favorite_filter:
                self._server_info_label.setText(
                    "No favorite servers yet. Tap \u2606 on a server to pin it here."
                )
            else:
                self._server_info_label.setText("No servers match your search.")
        elif search_text or self._favorite_filter:
            self._server_info_label.setText(
                f"Showing {inserted} of {len(servers)} server{'s' if len(servers) != 1 else ''}"
                f"  \u2022  {online_count} online"
            )
        else:
            self._server_info_label.setText(
                f"Found {len(servers)} server{'s' if len(servers) != 1 else ''}"
                f"  \u2022  {online_count} online"
                + (f", {offline_count} offline" if offline_count else "")
            )

    def _clear_server_cards(self, keep_selection: bool = False):
        """Remove all server cards from the scroll layout."""
        if not keep_selection:
            self._selected_server = {}
            if hasattr(self, "_selected_server_hint"):
                self._selected_server_hint.setText("No server selected yet")
        lay = self._server_list_layout
        while lay.count() > 1:  # keep the stretch
            item = lay.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

    def _on_card_selected(self, srv: dict):
        """Handle selection of a server card."""
        self._selected_server = srv
        self._local_store.add_recent_server(srv.get("url", ""))

        # Update selection highlight on cards
        self._update_card_selection(srv)

        name = server_short_name(srv)
        ping_ms = srv.get("ping_ms", -1)
        if isinstance(ping_ms, (int, float)) and ping_ms >= 0:
            q_label, _ = quality_for_ping(ping_ms)
            rooms = srv.get("rooms")
            rooms_txt = (
                f" \u00B7 {rooms} room{'s' if rooms != 1 else ''}"
                if isinstance(rooms, int) and rooms >= 0 else ""
            )
            detail = f"{name} \u00B7 {int(round(ping_ms))} ms \u00B7 {q_label}{rooms_txt}"
            self._server_info_label.setText(f"Selected: {detail}")
            self._selected_server_hint.setText(f"Hosting on {detail}")
        else:
            self._server_info_label.setText(f"Selected: {name} (offline)")
            self._selected_server_hint.setText(f"Selected server {name} appears offline")

        # Subtle pulse on the selected card
        selected_url = srv.get("url", "")
        lay = self._server_list_layout
        for i in range(lay.count()):
            item = lay.itemAt(i)
            w = item.widget() if item else None
            if isinstance(w, ServerCard) and w._srv.get("url", "") == selected_url:
                pulse(w, strength=0.82, duration=200)
                break

    def _on_card_favorite_toggled(self, url: str, state: bool):
        """Persist favorite state locally; rebuild only when filter active."""
        if not url:
            return
        favs = self._local_store.favorites()
        if state and url not in favs:
            favs.append(url)
        elif not state and url in favs:
            favs.remove(url)
        self._local_store.set_favorites(favs)
        if self._favorite_filter:
            self._rebuild_server_cards(
                self._all_servers, self._server_search.text().strip().lower()
            )
        self._toast(
            "Pinned to favorites" if state else "Removed from favorites",
            "info", 1500,
        )

    def _toggle_favorite_filter(self):
        self._favorite_filter = not self._favorite_filter
        self._fav_filter_btn.setObjectName(
            "chipBtnActive" if self._favorite_filter else "chipBtn"
        )
        self._fav_filter_btn.style().unpolish(self._fav_filter_btn)
        self._fav_filter_btn.style().polish(self._fav_filter_btn)
        self._rebuild_server_cards(
            self._all_servers, self._server_search.text().strip().lower()
        )

    def _update_card_selection(self, selected_srv: dict):
        """Highlight the selected card using set_selected() — dot stays untouched."""
        lay = self._server_list_layout
        selected_url = selected_srv.get("url", "")
        for i in range(lay.count()):
            item = lay.itemAt(i)
            if item and item.widget():
                w = item.widget()
                if isinstance(w, ServerCard):
                    srv_url = w._srv.get("url", "")
                    w.set_selected(srv_url == selected_url)

    def _filter_server_list(self):
        """Filter the existing server list using the search field (no re-fetch)."""
        search_text = self._server_search.text().strip().lower()
        if self._all_servers:
            self._rebuild_server_cards(self._all_servers, search_text)

    def _paste_join_token(self):
        text = (QApplication.clipboard().text() or "").strip()
        if not text:
            self._toast("Clipboard is empty.", "info", 1600)
            return
        self.j_url.setText(text)
        self.j_url.setFocus()
        self._toast("Token pasted from clipboard.", "success", 1500)

    def _refresh_recent_tokens(self):
        if not hasattr(self, "_recent_tokens_row"):
            return
        row = self._recent_tokens_row
        while row.count():
            item = row.takeAt(0)
            w = item.widget() if item else None
            if w is not None:
                w.deleteLater()
        tokens = self._local_store.recent_tokens()[:3]
        if not tokens:
            self._recent_tokens_box.setVisible(False)
            return
        for tok in tokens:
            label = tok if len(tok) <= 22 else f"{tok[:12]}\u2026{tok[-6:]}"
            chip = QPushButton(f"\u25C6  {label}")
            chip.setObjectName("tokenChipBtn")
            chip.setCursor(Qt.PointingHandCursor)
            chip.setToolTip(tok)
            chip.setFixedHeight(26)
            chip.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            chip.clicked.connect(lambda _=False, t=tok: self._use_recent_token(t))
            row.addWidget(chip)
        row.addStretch(1)
        self._recent_tokens_box.setVisible(True)

    def _use_recent_token(self, token: str):
        self.j_url.setText(token)
        self.j_url.setFocus()

    def _clear_recent_tokens(self):
        self._local_store._set_json("ui_recent_tokens", [])
        self._refresh_recent_tokens()
        self._toast("Recent invites cleared.", "info", 1500)

    # ── Settings view (categorized) ───────────────────────

    def _panel_settings(self) -> QWidget:
        p = QWidget()
        outer = QHBoxLayout(p)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(16)

        # Category navigation
        nav = QFrame()
        nav.setObjectName("settingsNav")
        self._settings_nav = nav
        nav.setFixedWidth(184 if self._compact else 220)
        nl = QVBoxLayout(nav)
        nl.setContentsMargins(12, 16, 12, 12)
        nl.setSpacing(6)
        nav_title = QLabel("SETTINGS")
        nav_title.setObjectName("tinyLabel")
        nl.addWidget(nav_title)
        nl.addSpacing(4)

        self._settings_nav_btns = {}
        for key, label, icon_name, tip in (
            ("appearance", "Appearance && UI", "appearance", "Theme, accent color, compact mode and motion"),
            ("player", "Player && Paths", "player", "Default player and VLC / MPV executable paths"),
            ("servers", "GitHub Servers", "server", "Official list or your own GitHub server source"),
        ):
            btn = QPushButton("  " + label)
            btn.setObjectName("settingsNavBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedHeight(42)
            btn.setIconSize(QSize(18, 18))
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _=False, k=key: self._switch_settings_cat(k))
            nl.addWidget(btn)
            self._settings_nav_btns[key] = (btn, icon_name)
        nl.addStretch(1)

        note = QLabel("Preferences are stored on this device only.")
        note.setObjectName("mutedLabel")
        note.setWordWrap(True)
        nl.addWidget(note)
        nl.addSpacing(2)

        self._settings_back_btn = QPushButton("  Back to main")
        self._settings_back_btn.setObjectName("plainBtn")
        self._settings_back_btn.setCursor(Qt.PointingHandCursor)
        self._settings_back_btn.setFixedHeight(36)
        self._settings_back_btn.setIconSize(QSize(16, 16))
        self._settings_back_btn.clicked.connect(lambda: self._switch(0))
        nl.addWidget(self._settings_back_btn)
        outer.addWidget(nav)

        # Content column
        content = QWidget()
        content.setObjectName("pagePane")
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(12)

        header = QVBoxLayout()
        header.setSpacing(3)
        self._settings_title = QLabel("Appearance & Interface")
        self._settings_title.setObjectName("pageTitle")
        header.addWidget(self._settings_title)
        self._settings_subtitle = QLabel("")
        self._settings_subtitle.setObjectName("pageSubtitle")
        self._settings_subtitle.setWordWrap(True)
        header.addWidget(self._settings_subtitle)
        cl.addLayout(header)

        self._settings_stack = QStackedWidget()
        self._settings_stack.addWidget(self._settings_page_appearance())
        self._settings_stack.addWidget(self._settings_page_player())
        self._settings_stack.addWidget(self._settings_page_servers())
        cl.addWidget(self._settings_stack, stretch=1)

        footer = QHBoxLayout()
        footer.setSpacing(12)
        save_hint = QLabel(
            "Changes apply instantly. Player paths and server source are stored when you save."
        )
        save_hint.setObjectName("infoLabel")
        save_hint.setWordWrap(True)
        footer.addWidget(save_hint, stretch=1)
        self._save_btn = QPushButton("Save Settings")
        self._save_btn.setObjectName("accentBtn")
        self._save_btn.setMinimumHeight(42)
        self._save_btn.setMinimumWidth(190)
        self._save_btn.setFont(QFont("Segoe UI", 12, QFont.Bold))
        self._save_btn.setCursor(Qt.PointingHandCursor)
        self._save_btn.clicked.connect(self._on_save)
        footer.addWidget(self._save_btn)
        cl.addLayout(footer)

        outer.addWidget(content, stretch=1)
        self._switch_settings_cat("appearance")
        return p

    def _settings_scroll_page(self, cards: list) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        content.setObjectName("pagePane")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 2, 8, 2)
        lay.setSpacing(12)
        for card in cards:
            lay.addWidget(card)
        lay.addStretch(1)
        scroll.setWidget(content)
        return scroll

    def _settings_card(self, title: str, subtitle: str = ""):
        card = QFrame()
        card.setObjectName("settingsCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(4)
        sec = QLabel(title)
        sec.setObjectName("sectionLabel")
        lay.addWidget(sec)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setObjectName("mutedLabel")
            sub.setWordWrap(True)
            lay.addWidget(sub)
        lay.addSpacing(8)
        return card, lay

    def _settings_page_appearance(self) -> QWidget:
        # ── Theme & accent ──
        card, al = self._settings_card(
            "Theme & accent",
            "Obsidian dark is the default look. Accent colors apply across the app instantly.",
        )

        theme_lbl = QLabel("THEME")
        theme_lbl.setObjectName("fieldLabel")
        al.addWidget(theme_lbl)

        theme_row = QHBoxLayout()
        theme_row.setSpacing(8)
        self.s_theme_dark = QPushButton("  Dark Mode")
        self.s_theme_dark.setObjectName("accentBtn")
        self.s_theme_dark.setCursor(Qt.PointingHandCursor)
        self.s_theme_dark.setMinimumHeight(38)
        self.s_theme_dark.setIconSize(QSize(16, 16))
        self.s_theme_dark.clicked.connect(lambda: self._set_theme("dark"))
        theme_row.addWidget(self.s_theme_dark)

        self.s_theme_light = QPushButton("  Light Mode")
        self.s_theme_light.setCursor(Qt.PointingHandCursor)
        self.s_theme_light.setMinimumHeight(38)
        self.s_theme_light.setIconSize(QSize(16, 16))
        self.s_theme_light.clicked.connect(lambda: self._set_theme("light"))
        theme_row.addWidget(self.s_theme_light)
        theme_row.addStretch(1)
        al.addLayout(theme_row)
        al.addSpacing(10)

        accent_lbl = QLabel("ACCENT")
        accent_lbl.setObjectName("fieldLabel")
        al.addWidget(accent_lbl)
        accent_row = QHBoxLayout()
        accent_row.setSpacing(8)
        self._accent_btns = {}
        for key, info in styles.ACCENT_THEMES.items():
            btn = QPushButton("  " + info.get("label", key.title()))
            btn.setObjectName("accentBtn" if key == styles.current_accent() else "plainBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(34)
            btn.setIconSize(QSize(14, 14))
            btn.clicked.connect(lambda _=False, n=key: self._apply_accent(n))
            accent_row.addWidget(btn)
            self._accent_btns[key] = btn
        accent_row.addStretch(1)
        al.addLayout(accent_row)

        # ── Interface ──
        icard, il = self._settings_card(
            "Interface",
            "Tune density and motion. Both options are saved locally on this device.",
        )

        pref_row = QHBoxLayout()
        pref_row.setSpacing(10)

        comp_f = QFrame()
        comp_f.setObjectName("miniCard")
        cfl = QVBoxLayout(comp_f)
        cfl.setContentsMargins(10, 8, 10, 8)
        cfl.setSpacing(5)
        cl = QLabel("COMPACT MODE")
        cl.setObjectName("fieldLabel")
        cfl.addWidget(cl)
        self._compact_btn = QPushButton("Disabled")
        self._compact_btn.setObjectName("toggleOn" if self._compact else "toggleOff")
        self._compact_btn.setCursor(Qt.PointingHandCursor)
        self._compact_btn.setFixedHeight(30)
        self._compact_btn.setToolTip("Tighter spacing and smaller server cards")
        self._compact_btn.clicked.connect(
            lambda: self._set_compact_mode(not self._compact)
        )
        cfl.addWidget(self._compact_btn)
        cfl.addWidget(self._mini_hint("Tighter spacing, smaller cards"))
        pref_row.addWidget(comp_f, stretch=1)

        mot_f = QFrame()
        mot_f.setObjectName("miniCard")
        mfl = QVBoxLayout(mot_f)
        mfl.setContentsMargins(10, 8, 10, 8)
        mfl.setSpacing(5)
        ml = QLabel("REDUCED MOTION")
        ml.setObjectName("fieldLabel")
        mfl.addWidget(ml)
        self._motion_btn = QPushButton("Disabled")
        self._motion_btn.setObjectName("toggleOff")
        self._motion_btn.setCursor(Qt.PointingHandCursor)
        self._motion_btn.setFixedHeight(30)
        self._motion_btn.setToolTip("Disable fades, pulses and card hover animations")
        self._motion_btn.clicked.connect(
            lambda: self._set_reduced_motion_mode(not styles.REDUCED_MOTION)
        )
        mfl.addWidget(self._motion_btn)
        mfl.addWidget(self._mini_hint("No fades, pulses or lifts"))
        pref_row.addWidget(mot_f, stretch=1)
        il.addLayout(pref_row)
        il.addSpacing(8)

        self._settings_shortcuts_btn = QPushButton("  View keyboard shortcuts")
        self._settings_shortcuts_btn.setObjectName("plainBtn")
        self._settings_shortcuts_btn.setCursor(Qt.PointingHandCursor)
        self._settings_shortcuts_btn.setIconSize(QSize(16, 16))
        self._settings_shortcuts_btn.clicked.connect(self._open_shortcuts)
        il.addWidget(self._settings_shortcuts_btn, alignment=Qt.AlignLeft)

        return self._settings_scroll_page([card, icard])

    @staticmethod
    def _mini_hint(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("mutedLabel")
        lbl.setWordWrap(True)
        return lbl

    def _settings_page_player(self) -> QWidget:
        # ── Active player ──
        card, pl = self._settings_card(
            "Active player",
            "Choose which player SyncWatch launches for synchronized playback.",
        )

        player_sel_lbl = QLabel("PLAYER")
        player_sel_lbl.setObjectName("fieldLabel")
        pl.addWidget(player_sel_lbl)

        player_sel_row = QHBoxLayout()
        player_sel_row.setSpacing(8)
        self.s_player_vlc = QPushButton("  VLC")
        self.s_player_vlc.setObjectName("accentBtn")
        self.s_player_vlc.setCursor(Qt.PointingHandCursor)
        self.s_player_vlc.setMinimumHeight(36)
        self.s_player_vlc.setIconSize(QSize(16, 16))
        self.s_player_vlc.clicked.connect(lambda: self._set_player("vlc"))
        player_sel_row.addWidget(self.s_player_vlc)

        self.s_player_mpv = QPushButton("  MPV")
        self.s_player_mpv.setCursor(Qt.PointingHandCursor)
        self.s_player_mpv.setMinimumHeight(36)
        self.s_player_mpv.setIconSize(QSize(16, 16))
        self.s_player_mpv.clicked.connect(lambda: self._set_player("mpv"))
        player_sel_row.addWidget(self.s_player_mpv)
        player_sel_row.addStretch(1)
        pl.addLayout(player_sel_row)

        # ── Player paths ──
        pcard, pcl = self._settings_card(
            "Player paths",
            "Leave a field blank to auto-detect the player in its default install location.",
        )

        lbl_vlc = QLabel("VLC PATH")
        lbl_vlc.setObjectName("fieldLabel")
        pcl.addWidget(lbl_vlc)
        vlc_row = QHBoxLayout()
        vlc_row.setSpacing(8)
        self.s_vlc = QLineEdit()
        self.s_vlc.setPlaceholderText("Auto-detected or browse manually")
        vlc_row.addWidget(self.s_vlc, stretch=1)
        self._vlc_browse_btn = QPushButton("  Browse")
        self._vlc_browse_btn.setObjectName("plainBtn")
        self._vlc_browse_btn.setCursor(Qt.PointingHandCursor)
        self._vlc_browse_btn.setFixedHeight(37)
        self._vlc_browse_btn.setIconSize(QSize(16, 16))
        self._vlc_browse_btn.clicked.connect(self._browse_vlc)
        vlc_row.addWidget(self._vlc_browse_btn)
        pcl.addLayout(vlc_row)
        pcl.addSpacing(10)

        lbl_mpv = QLabel("MPV PATH")
        lbl_mpv.setObjectName("fieldLabel")
        pcl.addWidget(lbl_mpv)
        mpv_row = QHBoxLayout()
        mpv_row.setSpacing(8)
        self.s_mpv = QLineEdit()
        self.s_mpv.setPlaceholderText("Auto-detected or browse manually")
        mpv_row.addWidget(self.s_mpv, stretch=1)
        self._mpv_browse_btn = QPushButton("  Browse")
        self._mpv_browse_btn.setObjectName("plainBtn")
        self._mpv_browse_btn.setCursor(Qt.PointingHandCursor)
        self._mpv_browse_btn.setFixedHeight(37)
        self._mpv_browse_btn.setIconSize(QSize(16, 16))
        self._mpv_browse_btn.clicked.connect(self._browse_mpv)
        mpv_row.addWidget(self._mpv_browse_btn)
        pcl.addLayout(mpv_row)

        return self._settings_scroll_page([card, pcard])

    def _settings_page_servers(self) -> QWidget:
        src_card, sl = self._settings_card(
            "GitHub server list",
            "Optional — leave this section blank to use the official SyncWatch servers.",
        )

        server_lbl = QLabel("OPTIONAL \u2014 LEAVE BLANK FOR OFFICIAL SERVERS")
        server_lbl.setObjectName("fieldLabel")
        sl.addWidget(server_lbl)

        self.s_server_repo = QLineEdit()
        self.s_server_repo.setPlaceholderText(
            f"Blank = official ({DEFAULT_REPO})  |  or your-owner/your-repo"
        )
        sl.addWidget(self.s_server_repo)
        sl.addSpacing(8)

        server_row = QHBoxLayout()
        server_row.setSpacing(8)
        branch_col = QVBoxLayout()
        branch_lbl = QLabel("BRANCH")
        branch_lbl.setObjectName("fieldLabel")
        branch_col.addWidget(branch_lbl)
        self.s_server_branch = QLineEdit()
        self.s_server_branch.setPlaceholderText(DEFAULT_BRANCH)
        branch_col.addWidget(self.s_server_branch)
        server_row.addLayout(branch_col, stretch=1)

        path_col = QVBoxLayout()
        path_lbl = QLabel("JSON FILE PATH")
        path_lbl.setObjectName("fieldLabel")
        path_col.addWidget(path_lbl)
        self.s_server_path = QLineEdit()
        self.s_server_path.setPlaceholderText(DEFAULT_PATH)
        path_col.addWidget(self.s_server_path)
        server_row.addLayout(path_col, stretch=2)
        sl.addLayout(server_row)
        sl.addSpacing(4)

        server_hint = QLabel(
            "Leave these fields blank to use the official SyncWatch server "
            "list. Only if you host your own server: enter your own GitHub "
            "repository (owner/repo), branch, and JSON file path here, and "
            "configure server host / your Cloudflare Worker with the same "
            "values so your server appears in your own list."
        )
        server_hint.setObjectName("infoLabel")
        server_hint.setWordWrap(True)
        sl.addWidget(server_hint)

        return self._settings_scroll_page([src_card])

    def _switch_settings_cat(self, key: str):
        cats = {"appearance": 0, "player": 1, "servers": 2}
        if key not in cats or not hasattr(self, "_settings_stack"):
            return
        idx = cats[key]
        changed = getattr(self, "_settings_cat", None) != key
        self._settings_cat = key
        self._settings_stack.setCurrentIndex(idx)
        for k, (btn, _icon_name) in self._settings_nav_btns.items():
            self._set_obj_name(btn, "settingsNavBtnActive" if k == key else "settingsNavBtn")
        titles = {
            "appearance": (
                "Appearance & Interface",
                "Theme, accent color and interface preferences. Changes apply instantly.",
            ),
            "player": (
                "Player & Paths",
                "Pick which player SyncWatch launches and where its executable lives.",
            ),
            "servers": (
                "GitHub Servers",
                "Choose where SyncWatch fetches its server list. Leave blank to use the official list.",
            ),
        }
        title, subtitle = titles[key]
        self._settings_title.setText(title)
        self._settings_subtitle.setText(subtitle)
        self._refresh_icon()
        if changed and not styles.REDUCED_MOTION:
            fade_in(self._settings_stack.currentWidget(), styles.MOTION_FAST)

    def _open_settings_category(self, key: str):
        self._switch(2)
        self._switch_settings_cat(key)

    # ──────────────────────────────────────────────────────
    #  SETTINGS (QSettings)
    # ──────────────────────────────────────────────────────

    def _load_settings(self):
        s = self._qsettings
        self.s_vlc.setText(s.value("vlc_path", ""))
        self.s_mpv.setText(s.value("mpv_path", ""))
        repo = str(s.value("servers_repo", "") or "").strip()
        if not repo:
            repo = os.environ.get(ENV_REPO, "").strip()
        branch = str(s.value("servers_branch", "") or "").strip()
        if not branch:
            branch = os.environ.get(ENV_BRANCH, "").strip() or DEFAULT_BRANCH
        path = str(s.value("servers_path", "") or "").strip()
        if not path:
            path = os.environ.get(ENV_PATH, "").strip() or DEFAULT_PATH
        self.s_server_repo.setText(repo)
        self.s_server_branch.setText(branch)
        self.s_server_path.setText(path)
        self._servers_manager.configure(repo, branch, path)
        self._player_choice = s.value("player", "vlc")
        self._set_player(self._player_choice)
        username = s.value("username", "")
        self.h_user_server.setText(username)
        self.j_user.setText(username)
        # Restore last join token
        self.j_url.setText(s.value("last_join_token", ""))
        # Restore last room name on Host panel
        self.h_room_server.setText(s.value("last_room_name", ""))
        saved_theme = s.value("theme", "dark")
        self._set_theme(saved_theme)
        self._refresh_accent_buttons()
        self._refresh_toggle(self._compact_btn, self._compact)
        self._refresh_toggle(self._motion_btn, bool(styles.REDUCED_MOTION))
        self._refresh_recent_tokens()

    def _save_settings(self):
        s = self._qsettings
        s.setValue("vlc_path", self.s_vlc.text().strip())
        s.setValue("mpv_path", self.s_mpv.text().strip())
        repo = self.s_server_repo.text().strip()
        if repo:
            branch = self.s_server_branch.text().strip() or DEFAULT_BRANCH
            path = self.s_server_path.text().strip() or DEFAULT_PATH
        else:
            # Blank repository = official server list with its defaults.
            branch = DEFAULT_BRANCH
            path = DEFAULT_PATH
        s.setValue("servers_repo", repo)
        s.setValue("servers_branch", branch)
        s.setValue("servers_path", path)
        self._servers_manager.configure(repo, branch, path)
        s.setValue("player", self._player_choice)
        # Get username from whichever field is filled
        username = self.h_user_server.text().strip() or self.j_user.text().strip()
        s.setValue("username", username)
        s.setValue("theme", styles.current_theme())
        # Persist last join token so the field is pre-filled next time
        join_tok = self.j_url.text().strip()
        if join_tok:
            s.setValue("last_join_token", join_tok)
        # Persist last room name so the field is pre-filled next time
        room_name = self.h_room_server.text().strip()
        if room_name:
            s.setValue("last_room_name", room_name)
        s.sync()

    def _on_save(self):
        entered_repo = self.s_server_repo.text().strip()
        self._save_settings()
        cfg = self._servers_manager.config
        if entered_repo:
            self.s_server_repo.setText(cfg.repo)
        else:
            self.s_server_repo.setText("")
        self.s_server_branch.setText(cfg.branch)
        self.s_server_path.setText(cfg.path)
        QMessageBox.information(self, "Settings", "Settings saved.")
        self._switch(0)
        self._refresh_server_list(force=True)

    # ── Theme / appearance actions ──

    def _refresh_accent_buttons(self):
        if not hasattr(self, "_accent_btns"):
            return
        active = styles.current_accent()
        theme = styles.current_theme()
        for key, btn in self._accent_btns.items():
            btn.setObjectName("accentBtn" if key == active else "plainBtn")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            hex_c = styles.ACCENT_THEMES.get(key, {}).get(theme, {}).get("ACCENT", styles.ACCENT)
            btn.setIcon(make_swatch_icon(hex_c, 14))

    def _refresh_icon(self):
        """Re-color every vector icon for the active theme / accent."""
        if not hasattr(self, "_stack"):
            return
        if hasattr(self, "_server_refresh_btn"):
            self._server_refresh_btn.setIcon(
                self._make_refresh_icon(18, styles.BTN_TEXT)
            )
        if hasattr(self, "_palette_btn"):
            self._palette_btn.setIcon(make_icon("command", 19, styles.TEXT_DIM))
        if hasattr(self, "_shortcuts_btn"):
            self._shortcuts_btn.setIcon(make_icon("keyboard", 19, styles.TEXT_DIM))
        if hasattr(self, "_settings_btn"):
            on = self._stack.currentIndex() == 1
            self._settings_btn.setIcon(
                make_icon("settings", 18, styles.ACCENT if on else styles.TEXT_DIM)
            )
        if hasattr(self, "_settings_nav_btns"):
            for _key, (btn, icon_name) in self._settings_nav_btns.items():
                active = btn.objectName() == "settingsNavBtnActive"
                btn.setIcon(make_icon(icon_name, 18, styles.ACCENT if active else styles.TEXT_DIM))
        if hasattr(self, "_settings_back_btn"):
            self._settings_back_btn.setIcon(make_icon("back", 16, styles.TEXT_DIM))
        if hasattr(self, "_settings_shortcuts_btn"):
            self._settings_shortcuts_btn.setIcon(make_icon("keyboard", 16, styles.TEXT_DIM))
        for attr, icon_name in (("s_theme_dark", "moon"), ("s_theme_light", "sun")):
            btn = getattr(self, attr, None)
            if btn is not None:
                col = styles.BTN_TEXT if btn.objectName() == "accentBtn" else styles.TEXT
                btn.setIcon(make_icon(icon_name, 16, col))
        for attr in ("s_player_vlc", "s_player_mpv"):
            btn = getattr(self, attr, None)
            if btn is not None:
                col = styles.BTN_TEXT if btn.objectName() == "accentBtn" else styles.TEXT
                btn.setIcon(make_icon("player", 16, col))
        for attr in ("_vlc_browse_btn", "_mpv_browse_btn"):
            btn = getattr(self, attr, None)
            if btn is not None:
                btn.setIcon(make_icon("folder", 16, styles.TEXT_DIM))

    def _refresh_all_cards_theme(self):
        lay = self._server_list_layout
        for i in range(lay.count()):
            item = lay.itemAt(i)
            if item and item.widget():
                w = item.widget()
                if isinstance(w, ServerCard):
                    w.refresh_theme()

    def _set_theme(self, name: str):
        styles.set_theme(name)
        self.setStyleSheet(styles.get_style())
        self._qsettings.setValue("theme", name)
        self._set_obj_name(self.s_theme_dark, "accentBtn" if name == "dark" else "")
        self._set_obj_name(self.s_theme_light, "accentBtn" if name != "dark" else "")

        self._refresh_icon()
        self._refresh_accent_buttons()

        if self._scan_progress_widget:
            self._scan_progress_widget.refresh_styles()
        if self._loading_dialog:
            self._loading_dialog.refresh_styles()
        if self._room_window:
            self._room_window.refresh_theme()

        self._refresh_all_cards_theme()
        self._update_best_widgets(self._all_servers)

    def _apply_accent(self, name: str):
        styles.set_accent(name)
        self._local_store.set_accent(name)
        self.setStyleSheet(styles.get_style())
        self._refresh_accent_buttons()
        self._refresh_icon()
        if self._scan_progress_widget:
            self._scan_progress_widget.refresh_styles()
        if self._loading_dialog:
            self._loading_dialog.refresh_styles()
        if self._room_window:
            self._room_window.refresh_theme()
        self._refresh_all_cards_theme()
        self._update_best_widgets(self._all_servers)
        label = styles.ACCENT_THEMES.get(styles.current_accent(), {}).get("label", name)
        self._toast(f"Accent set to {label}.", "success", 1600)

    def _set_compact_mode(self, enabled: bool):
        self._compact = bool(enabled)
        self._local_store.set_compact_mode(self._compact)
        self.setProperty("compact", self._compact)
        self.setStyleSheet(styles.get_style())
        if hasattr(self, "_top_bar"):
            self._top_bar.setFixedHeight(56 if self._compact else 60)
        self._host_form_wrap.setFixedWidth(330 if self._compact else 372)
        if hasattr(self, "_settings_nav"):
            self._settings_nav.setFixedWidth(184 if self._compact else 220)
        self._refresh_toggle(self._compact_btn, self._compact)
        if self._all_servers:
            self._rebuild_server_cards(
                self._all_servers, self._server_search.text().strip().lower()
            )
        if self._room_window and hasattr(self._room_window, "set_compact_mode"):
            try:
                self._room_window.set_compact_mode(self._compact)
            except Exception:
                pass
        self._toast(
            "Compact mode enabled." if self._compact else "Compact mode disabled.",
            "info", 1600,
        )

    def _set_reduced_motion_mode(self, enabled: bool):
        styles.set_reduced_motion(bool(enabled))
        self._local_store.set_reduced_motion(bool(enabled))
        self._refresh_toggle(self._motion_btn, bool(styles.REDUCED_MOTION))
        self._toast(
            "Reduced motion enabled." if styles.REDUCED_MOTION else "Full motion restored.",
            "info", 1600,
        )

    def _toggle_srv_share_info(self):
        self._h_srv_share_on = not self._h_srv_share_on
        self._refresh_toggle(self.h_srv_share_info_btn, self._h_srv_share_on)

    def _toggle_srv_features(self):
        self._h_srv_features_on = not self._h_srv_features_on
        self._refresh_toggle(self.h_srv_features_btn, self._h_srv_features_on)

    @staticmethod
    def _refresh_toggle(btn: QPushButton, on: bool):
        btn.setText("Enabled" if on else "Disabled")
        btn.setObjectName("toggleOn" if on else "toggleOff")
        btn.style().unpolish(btn)
        btn.style().polish(btn)

    def _browse_vlc(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select VLC Executable", "",
            "Executables (*.exe);;All Files (*)",
        )
        if path:
            self.s_vlc.setText(path)

    def _browse_mpv(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select MPV Executable", "",
            "Executables (*.exe);;All Files (*)",
        )
        if path:
            self.s_mpv.setText(path)

    def _set_player(self, choice: str):
        """Set the active player (vlc or mpv) and update button highlights."""
        self._player_choice = choice
        if choice == "vlc":
            self._set_obj_name(self.s_player_vlc, "accentBtn")
            self._set_obj_name(self.s_player_mpv, "plainBtn")
        else:
            self._set_obj_name(self.s_player_vlc, "plainBtn")
            self._set_obj_name(self.s_player_mpv, "accentBtn")
        self._refresh_icon()

    # ──────────────────────────────────────────────────────
    #  Shortcuts / Command palette / Toasts
    # ──────────────────────────────────────────────────────

    def _shortcuts_list(self):
        return [
            ("Ctrl + K", "Open the command palette"),
            ("F5", "Refresh and rescan the server list"),
            ("Ctrl + 1", "Main screen — focus Room setup"),
            ("Ctrl + 2", "Main screen — jump to the Room invite token"),
            ("Ctrl + 3", "Open Settings"),
            ("Ctrl + F", "Focus the server search field"),
            ("Ctrl + Shift + F", "Toggle the favorites-only server filter"),
            ("Ctrl + ,", "Open Settings"),
            ("F1", "Show this keyboard shortcuts sheet"),
            ("Esc", "Close dialogs and overlays"),
        ]

    def _wire_shortcuts(self):
        def bind(seq, slot):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.WindowShortcut)
            sc.activated.connect(slot)
            return sc

        self._shortcut_refs = [
            bind("Ctrl+K", self._open_command_palette),
            bind("F5", lambda: self._refresh_server_list(force=True)),
            bind("Ctrl+1", lambda: self._switch(0)),
            bind("Ctrl+2", lambda: self._switch(1)),
            bind("Ctrl+3", lambda: self._switch(2)),
            bind("Ctrl+F", self._focus_server_search),
            bind("Ctrl+Shift+F", self._toggle_favorite_filter),
            bind("Ctrl+,", lambda: self._switch(2)),
            bind("F1", self._open_shortcuts),
        ]

    def _focus_server_search(self):
        self._switch(0)
        self._server_search.setFocus()
        self._server_search.selectAll()

    def _toast(self, message: str, kind: str = "info",
               duration: int = 2200, title: str | None = None):
        try:
            if hasattr(self, "_toast_manager"):
                return self._toast_manager.show(message, kind, duration, title)
        except Exception:
            pass
        return None

    def _open_shortcuts(self):
        try:
            ShortcutsOverlay(self, self._shortcuts_list(), "SyncWatch Shortcuts").exec()
        except Exception as exc:
            log.debug("Shortcuts overlay failed: %s", exc)

    def _open_command_palette(self):
        cmds = [
            {"title": "Host a room", "subtitle": "Set up a watch party on the selected server",
             "keywords": "host create server new room setup", "hint": "Ctrl+1",
             "callback": self._focus_host_setup},
            {"title": "Join a room", "subtitle": "Paste an invite token in the Room invite card",
             "keywords": "join enter invite token", "hint": "Ctrl+2",
             "callback": lambda: self._switch(1)},
            {"title": "Settings", "subtitle": "Appearance, player paths and GitHub server source",
             "keywords": "settings preferences options config", "hint": "Ctrl+3",
             "callback": lambda: self._switch(2)},
            {"title": "Appearance & UI settings",
             "subtitle": "Theme, accent color, compact mode and motion",
             "keywords": "appearance interface theme accent compact motion ui",
             "callback": lambda: self._open_settings_category("appearance")},
            {"title": "Player & path settings",
             "subtitle": "Default player and VLC / MPV executable paths",
             "keywords": "player vlc mpv path executable browse",
             "callback": lambda: self._open_settings_category("player")},
            {"title": "GitHub server settings",
             "subtitle": "Official server list or your own GitHub source",
             "keywords": "github server source repo branch json list",
             "callback": lambda: self._open_settings_category("servers")},
            {"title": "Refresh server list", "subtitle": "Re-fetch and rescan latency",
             "keywords": "refresh reload rescan servers", "hint": "F5",
             "callback": lambda: self._refresh_server_list(force=True)},
            {"title": "Focus server search", "subtitle": "Jump to the server filter field",
             "keywords": "search find filter servers", "hint": "Ctrl+F",
             "callback": self._focus_server_search},
            {"title": "Toggle favorites-only filter",
             "subtitle": "Show only pinned servers in the server list",
             "keywords": "favorite star pinned filter", "hint": "Ctrl+Shift+F",
             "callback": self._toggle_favorite_filter},
            {"title": "Paste invite token from clipboard",
             "subtitle": "Paste what\u2019s on your clipboard into Room invite",
             "keywords": "paste clipboard join token",
             "callback": self._cmd_paste_token},
            {"title": "Toggle compact mode",
             "subtitle": "Tighter spacing across the app",
             "keywords": "compact density small layout",
             "callback": lambda: self._set_compact_mode(not self._compact)},
            {"title": "Toggle reduced motion",
             "subtitle": "Turn fades and pulses on or off",
             "keywords": "motion animation reduce accessibility",
             "callback": lambda: self._set_reduced_motion_mode(not styles.REDUCED_MOTION)},
            {"title": "Toggle dark / light theme",
             "subtitle": "Obsidian dark is the default look",
             "keywords": "theme dark light appearance",
             "callback": lambda: self._set_theme(
                 "light" if styles.current_theme() == "dark" else "dark")},
        ]
        if self._best_server:
            best_name = server_short_name(self._best_server)
            ping = self._best_server.get("ping_ms", 0)
            cmds.append({
                "title": "Select Best Server",
                "subtitle": f"{best_name} \u00B7 {int(round(float(ping)))} ms",
                "keywords": "best fastest server ping select",
                "callback": self._use_best_server,
            })
        for key, info in styles.ACCENT_THEMES.items():
            label = info.get("label", key.title())
            cmds.append({
                "title": f"Accent: {label}",
                "subtitle": "Switch the UI accent color",
                "keywords": f"accent color theme {label} {key}",
                "callback": lambda n=key: self._apply_accent(n),
            })
        cmds.append({
            "title": "Keyboard shortcuts",
            "subtitle": "View all available shortcuts",
            "keywords": "shortcuts keys help hotkeys", "hint": "F1",
            "callback": self._open_shortcuts,
        })
        if self._last_summary:
            cmds.append({
                "title": "Show last session summary",
                "subtitle": f"Room \u201C{self._last_summary.get('room', 'Room')}\u201D",
                "keywords": "session summary stats last report",
                "callback": self._show_session_summary,
            })

        try:
            dlg = CommandPalette(self)
            dlg.set_commands(cmds)
            self._palette_dialog = dlg
            dlg.exec()
        except Exception as exc:
            log.debug("Command palette failed: %s", exc)

    def _cmd_paste_token(self):
        self._switch(1)
        self._paste_join_token()

    # ──────────────────────────────────────────────────────
    #  Session summary
    # ──────────────────────────────────────────────────────

    def _show_session_summary(self):
        summary = self._last_summary
        if not summary:
            return
        try:
            dlg = SessionSummaryDialog(self, summary)
            self._summary_dialog = dlg
            dlg.show()
            dlg.raise_()
        except Exception as exc:
            log.debug("Session summary failed: %s", exc)
    def _on_host_server(self):
        username = self.h_user_server.text().strip()
        room = self.h_room_server.text().strip()
        password = self.h_pass_server.text()
        max_users = self.h_max_server.value()
        share_info = self._h_srv_share_on
        features_enabled = self._h_srv_features_on

        if not self._selected_server.get("url"):
            QMessageBox.warning(self, "Missing", "Select a server from the list.")
            return
        if not username:
            QMessageBox.warning(self, "Missing", "Enter a username.")
            return
        if not room:
            QMessageBox.warning(self, "Missing", "Enter a room name.")
            return

        # Force-disconnect any stale client/thread before starting a new connection
        if self._room_window:
            old_client = getattr(self._room_window, '_client', None)
            if old_client:
                old_client.disconnect()
            old_vlc = getattr(self._room_window, '_vlc', None)
            if old_vlc:
                old_vlc.close()
            self._room_window.close()
            self._room_window = None
        if self._val_client:
            self._val_client.disconnect()
            self._val_client = None

        self._save_settings()
        self.btn_host_server.setEnabled(False)

        server_url = self._selected_server["url"]
        server_port = self._selected_server.get("port", 8765)

        # Build the WebSocket URL from server entry
        connect_url = server_url
        if not connect_url.startswith(("ws://", "wss://")):
            if connect_url.startswith("https://"):
                connect_url = "wss://" + connect_url[8:]
            elif connect_url.startswith("http://"):
                connect_url = "ws://" + connect_url[7:]
            else:
                connect_url = "ws://" + connect_url

        self._server_connect_url = connect_url

        # Extract the base server URL (without ws:// prefix) for token generation
        token = encode_server_token(server_url, room, password)

        self._val_params = {
            'username': username, 'room': room,
            'password': password, 'max_users': max_users,
            'is_host': True, 'share_info': share_info,
            'features_enabled': features_enabled,
            'server_url': server_url, 'connect_url': connect_url,
            'is_server_mode': True,
            'room_token': token,
            'public_url': token,
        }
        self._val_handled = False
        self._show_loading("Creating Room on Server", "Connecting to server\u2026")

        self._open_room_validated(
            is_host=True, username=username, room_name=room,
            password=password, public_url=token, connect_url=connect_url,
            share_info=share_info, features_enabled=features_enabled,
            is_server_mode=True, room_token=token,
        )

    # ──────────────────────────────────────────────────────
    #  JOIN ACTION
    # ──────────────────────────────────────────────────────

    def _on_join(self):
        token = self.j_url.text().strip()
        username = self.j_user.text().strip()
        password = self.j_pass.text()

        if not token:
            QMessageBox.warning(self, "Missing", "Enter the room token.")
            return
        if not username:
            QMessageBox.warning(self, "Missing", "Enter a username.")
            return

        # Decode token to URL
        try:
            url = decode_token(token)
        except Exception:
            QMessageBox.warning(self, "Invalid Token", "The room token is invalid or corrupted.")
            return

        # Normalise URL
        if url.startswith("https://"):
            url = "wss://" + url[8:]
        elif url.startswith("http://"):
            url = "ws://" + url[7:]
        elif not url.startswith(("ws://", "wss://")):
            url = "wss://" + url

        # Extract room name from server token URL (NOT password — user MUST type it)
        room_name = ""
        join_url = url
        fallback_url = None
        if "/?" in url:
            base, qs = url.split("/?", 1)
            join_url = base
            params = {}
            for part in qs.split("&"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    params[k] = v
            room_name = params.get("room", "")
            # ⚠ Password is NEVER extracted from token — user must enter it manually

            # Try localhost fallback if same-machine connection (avoid hairpin NAT)
            import re as _re
            port_match = _re.search(r':(\d+)', join_url)
            port = int(port_match.group(1)) if port_match else 8765
            fallback_url = f"ws://localhost:{port}"

        self._save_settings()
        self.btn_join.setEnabled(False)

        self._local_store.add_recent_token(token)
        self._refresh_recent_tokens()

        self._val_params = {
            'username': username, 'password': password,
            'url': join_url, 'token': token, 'is_host': False,
            'room': room_name, 'connect_url': join_url,
            '_fallback_url': fallback_url,
        }
        self._val_handled = False
        self._show_loading("Joining Room", "Connecting to server\u2026")

        self._open_room_validated(
            is_host=False, username=username, room_name=room_name,
            password=password, public_url=token, connect_url=join_url,
        )

    # ──────────────────────────────────────────────────────
    #  ROOM (validated)
    # ──────────────────────────────────────────────────────

    def _open_room_validated(self, *, is_host, username, room_name,
                              password, public_url, connect_url,
                              share_info=True, features_enabled=False,
                              is_server_mode=False,
                              room_token=""):
        """Create room window (hidden) and validate the connection before showing."""
        player_choice = getattr(self, '_player_choice', 'vlc')
        if player_choice == 'mpv':
            mpv_path = self.s_mpv.text().strip() or None
            player = MPVController(mpv_path=mpv_path)
        else:
            vlc_path = self.s_vlc.text().strip() or None
            player = VLCController(vlc_path=vlc_path)
        client = SyncClient()

        # Pass room config in server mode
        max_users = 10
        if is_server_mode and is_host:
            max_users = self._val_params.get("max_users", 10)
            share_info = self._val_params.get("share_info", True)
            features_enabled = self._val_params.get("features_enabled", False)

        self._room_window = RoomWindow(
            client=client, vlc=player, is_host=is_host,
            username=username, room_name=room_name,
            password=password, public_url=public_url,
            share_info=share_info, features_enabled=features_enabled,
        )
        self._room_window.closed.connect(self._on_room_closed)
        self._room_window.about_to_close.connect(self._on_room_about_to_close)
        if hasattr(self._room_window, "session_ended"):
            self._room_window.session_ended.connect(self._on_session_ended)

        # Wire validation signals (room already wires its own in __init__)
        self._val_client = client
        client.welcome_received.connect(self._on_val_welcome)
        client.error_received.connect(self._on_val_error)
        client.disconnected.connect(self._on_val_disconnected)

        # Start timeout
        self._val_timer = QTimer(self)
        self._val_timer.setSingleShot(True)
        self._val_timer.timeout.connect(self._on_val_timeout)
        self._val_timer.start(15000)

        client.connect_to_server(
            connect_url, username, room_name, password,
            is_host=is_host,
            max_users=max_users,
            share_info=share_info,
            features_enabled=features_enabled,
            room_token=room_token,
        )

    # ── Validation handlers ───────────────────────────────

    def _on_val_welcome(self, _data):
        """Server accepted the join — fade out main, show the room."""
        if self._val_handled:
            return
        self._val_handled = True
        if self._val_timer:
            self._val_timer.stop()
        self._disconnect_val_signals()
        self._dismiss_loading()

        # Fade main window out, then reveal the room (respect reduced motion)
        def _show_room():
            self.hide()
            try:
                self.setGraphicsEffect(None)
            except Exception:
                pass
            if self._room_window:
                self._room_window.show()
                self._room_window.raise_()
                self._room_window.activateWindow()
                fade_in(self._room_window, styles.MOTION_NORMAL)

        dur = styles.motion_duration(styles.MOTION_NORMAL)
        if dur <= 0:
            _show_room()
            return

        self._main_fade_effect = QGraphicsOpacityEffect(self)
        self._main_fade_effect.setOpacity(1.0)
        self.setGraphicsEffect(self._main_fade_effect)
        self._main_fade_anim = QPropertyAnimation(self._main_fade_effect, b"opacity")
        self._main_fade_anim.setDuration(dur)
        self._main_fade_anim.setStartValue(1.0)
        self._main_fade_anim.setEndValue(0.0)
        self._main_fade_anim.setEasingCurve(QEasingCurve.OutQuad)
        self._main_fade_anim.finished.connect(_show_room)
        self._main_fade_anim.start()

    def _on_val_error(self, msg: str):
        """Server rejected the join or sent an error."""
        if self._val_handled:
            return

        # Connection-level errors (refused, offline) should try fallback URL
        is_connection_error = any(keyword in msg.lower() for keyword in [
            "connection refused", "connection error", "offline",
            "connection rejected", "server may be offline",
        ])

        if is_connection_error:
            retry_url = self._val_params.get("_fallback_url")
            if retry_url:
                log.info("Connection failed, trying fallback URL: %s", retry_url)
                # Prevent both _on_val_error AND _on_val_disconnected from
                # trying to start a fallback connection at the same time
                self._val_handled = True
                if self._val_timer:
                    self._val_timer.stop()
                self._disconnect_val_signals()
                if self._room_window:
                    self._room_window.close()
                    self._room_window = None
                params = dict(self._val_params)
                params["connect_url"] = retry_url
                params.pop("_fallback_url", None)
                self._val_params = params
                # Reset handled so the next connection can succeed
                self._val_handled = False
                if self._loading_dialog:
                    self._loading_dialog.set_status("Trying alternate connection\u2026")
                self._open_room_validated(
                    is_host=params.get("is_host", True),
                    username=params.get("username", ""),
                    room_name=params.get("room", ""),
                    password=params.get("password", ""),
                    public_url=params.get("public_url", ""),
                    connect_url=retry_url,
                    share_info=params.get("share_info", True),
                    features_enabled=params.get("features_enabled", False),
                    is_server_mode=params.get("is_server_mode", False),
                    room_token=params.get("room_token", ""),
                )
                return

        # ── Business logic errors (room not found, auth failure, etc.)
        #    Show immediately — no fallback ──
        self._val_handled = True
        if self._val_timer:
            self._val_timer.stop()
        self._disconnect_val_signals()
        self._dismiss_loading()
        if self._room_window:
            self._room_window.close()
            self._room_window = None
        QMessageBox.critical(self, "Connection Error", msg)

    def _on_val_disconnected(self):
        """Connection lost before welcome arrived.
        
        NOTE: Fallback URL is handled by _on_val_error which fires BEFORE
        disconnected. Do NOT retry fallback here — it creates a race condition
        with the fallback connection already in progress.
        """
        if self._val_handled:
            return

        self._val_handled = True
        if self._val_timer:
            self._val_timer.stop()
        self._disconnect_val_signals()
        self._dismiss_loading()
        if self._room_window:
            self._room_window.close()
            self._room_window = None
        QMessageBox.critical(
            self, "Connection Error",
            "Disconnected from server.\n"
            "Please check the token and try again.",
        )

    def _on_val_timeout(self):
        """Validation timed out."""
        if self._val_handled:
            return
        self._val_handled = True
        self._disconnect_val_signals()
        self._dismiss_loading()
        if self._val_client:
            self._val_client.disconnect()
            self._val_client = None
        if self._room_window:
            self._room_window.close()
            self._room_window = None
        QMessageBox.critical(
            self, "Timeout",
            "Connection timed out.\n"
            "Please check the token and try again.",
        )

    def _disconnect_val_signals(self):
        """Safely disconnect validation signal handlers."""
        if not self._val_client:
            return
        for sig, slot in [
            (self._val_client.welcome_received, self._on_val_welcome),
            (self._val_client.error_received, self._on_val_error),
            (self._val_client.disconnected, self._on_val_disconnected),
        ]:
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._val_client = None

    # ── Loading helpers ───────────────────────────────────

    def _show_loading(self, title: str, status: str = ""):
        self._dismiss_loading()
        self._loading_dialog = LoadingDialog(self)
        self._loading_dialog.set_title(title)
        self._loading_dialog.set_status(status)
        self._loading_dialog.show()

    def _dismiss_loading(self):
        if self._loading_dialog:
            self._loading_dialog.close()
            self._loading_dialog.deleteLater()
            self._loading_dialog = None

    # ── Local IP detection for server connection ──────────

    # ── Cleanup helpers ───────────────────────────────────

    def _on_cleanup_result(self, data: dict):
        """Handle automatic cleanup response (silent — refresh if servers were removed)."""
        removed = data.get("removed", 0)
        log.info("Auto-cleanup result: %d servers removed", removed)
        if removed > 0:
            # Re-fetch silently to reflect the cleaned list
            self._refresh_server_list(force=True)

    def _on_session_ended(self, summary: dict):
        """Receive the final local-only session summary from RoomWindow."""
        if isinstance(summary, dict) and summary:
            self._last_summary = dict(summary)

    def _on_room_about_to_close(self):
        """Room started fading out (direct user click) — start fading Main in immediately.

        Main appears with 0 opacity and fades in (200ms) while Room fades out (200ms).
        No delay — both start simultaneously so Room doesn't flash "under" Main.
        """
        # Prepare main window state immediately
        self._val_handled = True
        self._disconnect_val_signals()
        if self._room_window:
            old_client = getattr(self._room_window, '_client', None)
            if old_client:
                old_client.disconnect()
            old_vlc = getattr(self._room_window, '_vlc', None)
            if old_vlc:
                old_vlc.close()

        self._all_servers = []
        self._selected_server = {}
        self._best_server = None
        self._clear_server_cards()
        self._update_best_widgets([])
        self._server_info_label.setText("Select a server from the list above")
        self._server_search.clear()

        self.btn_host_server.setEnabled(True)
        self.btn_host_server.setText("Create Room")
        self.btn_join.setEnabled(True)
        self.btn_join.setText("Join Room")

        self.show()
        self.raise_()
        self.activateWindow()

        dur = styles.motion_duration(styles.MOTION_NORMAL)
        if dur <= 0:
            self.setWindowOpacity(1.0)
            return

        # Show with 0 opacity — will fade in while Room fades out
        self.setWindowOpacity(0.0)
        self._fade_in_anim = QPropertyAnimation(self, b"windowOpacity")
        self._fade_in_anim.setDuration(dur)
        self._fade_in_anim.setStartValue(0.0)
        self._fade_in_anim.setEndValue(1.0)
        self._fade_in_anim.setEasingCurve(QEasingCurve.OutQuad)

        def _on_fade_done():
            self.setWindowOpacity(1.0)
            # Don't refresh servers yet — _on_room_closed will do that

        self._fade_in_anim.finished.connect(_on_fade_done)
        self._fade_in_anim.start()

    def _on_room_closed(self):
        """Room window fully closed — refresh the server list and show summary."""
        self._room_window = None
        # _on_room_about_to_close already showed Main and faded in
        # Now refresh servers (with a slight delay so fade-in finishes)
        QTimer.singleShot(50, lambda: self._refresh_server_list(force=True))
        if self._last_summary:
            QTimer.singleShot(320, self._show_session_summary)

    @staticmethod
    def _make_refresh_icon(size: int, color_str: str) -> QIcon:
        """Draw a professional circular refresh icon (like iOS refresh icon) using QPainter."""
        # Create pixmap with higher DPI scaling for clarity
        pix = QPixmap(size * 2, size * 2)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        
        color = QColor(color_str)
        pen = QPen(color, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)

        cx, cy = size, size  # Center at (size, size) since pix is 2x size
        r = size - 4  # arc radius

        # ─── Upper arc (from right to left, clockwise) ───
        p.drawArc(int(cx - r), int(cy - r), int(r * 2), int(r * 2), 0 * 16, 180 * 16)

        # ─── Upper arrow head (pointing upper-right) ───
        arrow_len = 5
        arrow_x_top = cx + r - 2
        arrow_y_top = cy - r + 1
        p.drawLine(int(arrow_x_top - arrow_len), int(arrow_y_top - arrow_len), int(arrow_x_top), int(arrow_y_top))
        p.drawLine(int(arrow_x_top + arrow_len), int(arrow_y_top - arrow_len), int(arrow_x_top), int(arrow_y_top))

        # ─── Lower arc (from left to right, clockwise) ───
        p.drawArc(int(cx - r), int(cy - r), int(r * 2), int(r * 2), 180 * 16, 180 * 16)

        # ─── Lower arrow head (pointing lower-left) ───
        arrow_x_bottom = cx - r + 2
        arrow_y_bottom = cy + r - 1
        p.drawLine(int(arrow_x_bottom + arrow_len), int(arrow_y_bottom + arrow_len), int(arrow_x_bottom), int(arrow_y_bottom))
        p.drawLine(int(arrow_x_bottom - arrow_len), int(arrow_y_bottom + arrow_len), int(arrow_x_bottom), int(arrow_y_bottom))

        p.end()
        
        # Scale down to original size for high-quality result
        scaled = pix.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        return QIcon(scaled)

    def closeEvent(self, event):
        self._val_handled = True
        self._dismiss_loading()
        self._scanning = False
        if self._val_timer:
            self._val_timer.stop()
        if self._room_window:
            old_client = getattr(self._room_window, '_client', None)
            if old_client:
                old_client.disconnect()
            self._room_window.close()
        event.accept()
        # Only close app when MainWindow is closed, not RoomWindow
        QApplication.quit()