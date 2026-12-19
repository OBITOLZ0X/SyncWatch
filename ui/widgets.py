"""
SyncWatch - Reusable modern UI components.

Includes motion helpers, toast notifications, ping sparklines, a local QR
encoder + invite dialog, sync health panel, command palette, keyboard
shortcuts overlay, session summary and a QSettings-backed local store for
favorites / recent servers / recent files / UI preferences.

Everything here is local-only: no extra server requests are ever made.
"""
from __future__ import annotations

import json
import time

from PySide6.QtCore import (
    Qt, QObject, QEvent, QPoint, QPointF, QRectF, QSize, QTimer, QSettings,
    QPropertyAnimation, QEasingCurve, QParallelAnimationGroup, Signal,
)
from PySide6.QtGui import (
    QColor, QPainter, QPen, QBrush, QLinearGradient, QPainterPath, QFont,
    QKeySequence, QPixmap,
)
from PySide6.QtWidgets import (
    QWidget, QFrame, QLabel, QVBoxLayout, QHBoxLayout, QPushButton, QLineEdit,
    QListWidget, QListWidgetItem, QGraphicsOpacityEffect,
    QGraphicsDropShadowEffect, QDialog, QSizePolicy, QApplication, QGridLayout,
    QFileDialog,
)

from . import styles
from .icons import make_icon, make_swatch_icon
from core.paths import get_settings_path


# ══════════════════════════════════════════════════════════
#  Local persistent store (QSettings, JSON-encoded lists)
# ══════════════════════════════════════════════════════════

class LocalStore:
    """Small QSettings wrapper for local-only UI preferences and history."""

    def __init__(self):
        self._s = QSettings(get_settings_path(), QSettings.IniFormat)

    # ── generic helpers ──
    def _get_json(self, key, default):
        raw = self._s.value(key, "")
        if not raw:
            return default
        try:
            val = json.loads(str(raw))
            return val if isinstance(val, type(default)) else default
        except Exception:
            return default

    def _set_json(self, key, value):
        try:
            self._s.setValue(key, json.dumps(value))
            self._s.sync()
        except Exception:
            pass

    def _get_bool(self, key, default=False):
        raw = self._s.value(key, default)
        if isinstance(raw, bool):
            return raw
        return str(raw).strip().lower() in ("1", "true", "yes", "on")

    # ── favorites ──
    def favorites(self) -> list:
        return [str(x) for x in self._get_json("ui_favorites", [])]

    def is_favorite(self, url: str) -> bool:
        return bool(url) and url in self.favorites()

    def set_favorites(self, urls):
        self._set_json("ui_favorites", list(dict.fromkeys(str(u) for u in urls if u)))

    def toggle_favorite(self, url: str) -> bool:
        if not url:
            return False
        favs = self.favorites()
        if url in favs:
            favs.remove(url)
            state = False
        else:
            favs.append(url)
            state = True
        self.set_favorites(favs)
        return state

    # ── recent servers ──
    def recent_servers(self) -> list:
        return [str(x) for x in self._get_json("ui_recent_servers", [])]

    def add_recent_server(self, url: str, limit: int = 6):
        if not url:
            return
        rec = [u for u in self.recent_servers() if u != url]
        rec.insert(0, url)
        self._set_json("ui_recent_servers", rec[:limit])

    # ── recent join tokens ──
    def recent_tokens(self) -> list:
        return [str(x) for x in self._get_json("ui_recent_tokens", [])]

    def add_recent_token(self, token: str, limit: int = 5):
        token = (token or "").strip()
        if not token:
            return
        rec = [t for t in self.recent_tokens() if t != token]
        rec.insert(0, token)
        self._set_json("ui_recent_tokens", rec[:limit])

    # ── ping history ──
    def ping_history(self) -> dict:
        data = self._get_json("ui_ping_history", {})
        return data if isinstance(data, dict) else {}

    def add_ping(self, url: str, ping_ms, limit: int = 24) -> list:
        if not url or not isinstance(ping_ms, (int, float)) or ping_ms < 0:
            return self.history_for(url)
        hist = self.ping_history()
        values = list(hist.get(url, []))
        values.append(int(round(float(ping_ms))))
        values = values[-limit:]
        hist[url] = values
        self._set_json("ui_ping_history", hist)
        return values

    def history_for(self, url: str) -> list:
        hist = self.ping_history()
        vals = hist.get(url, [])
        return list(vals) if isinstance(vals, list) else []

    # ── recent files ──
    def recent_files(self) -> list:
        return [str(x) for x in self._get_json("ui_recent_files", [])]

    def add_recent_file(self, path: str, limit: int = 8):
        if not path:
            return
        items = [p for p in self.recent_files() if p != path]
        items.insert(0, path)
        self._set_json("ui_recent_files", items[:limit])

    # ── preferences ──
    def accent(self) -> str:
        val = str(self._s.value("accent", "mono") or "mono").lower()
        return val if val in styles.ACCENT_THEMES else "mono"

    def set_accent(self, name: str):
        self._s.setValue("accent", name)
        self._s.sync()

    def compact_mode(self) -> bool:
        return self._get_bool("compact_mode", False)

    def set_compact_mode(self, enabled: bool):
        self._s.setValue("compact_mode", bool(enabled))
        self._s.sync()

    def reduced_motion(self) -> bool:
        return self._get_bool("reduce_motion", False)

    def set_reduced_motion(self, enabled: bool):
        self._s.setValue("reduce_motion", bool(enabled))
        self._s.sync()


# ══════════════════════════════════════════════════════════
#  Motion helpers
# ══════════════════════════════════════════════════════════

def motion_enabled() -> bool:
    return not styles.REDUCED_MOTION


def _clear_effect(widget, effect):
    try:
        if widget.graphicsEffect() is effect:
            widget.setGraphicsEffect(None)
    except RuntimeError:
        pass


def fade_in(widget: QWidget, duration: int | None = None):
    """Fade a widget in smoothly (no-op when reduced motion is enabled)."""
    if widget is None:
        return None
    dur = styles.motion_duration(duration if duration is not None else styles.MOTION_NORMAL)
    if dur <= 0:
        return None
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(0.0)
    widget.setGraphicsEffect(effect)
    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(dur)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.OutCubic)
    anim.finished.connect(lambda: _clear_effect(widget, effect))
    widget._fade_anim = anim
    anim.start()
    return anim


def pulse(widget: QWidget, strength: float = 0.55, duration: int = 260):
    """Quick attention pulse (opacity dip + recover)."""
    if widget is None:
        return None
    dur = styles.motion_duration(duration)
    if dur <= 0:
        return None
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(1.0)
    widget.setGraphicsEffect(effect)
    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(dur)
    anim.setKeyValueAt(0.0, 1.0)
    anim.setKeyValueAt(0.35, strength)
    anim.setKeyValueAt(1.0, 1.0)
    anim.setEasingCurve(QEasingCurve.InOutQuad)
    anim.finished.connect(lambda: _clear_effect(widget, effect))
    widget._pulse_anim = anim
    anim.start()
    return anim


def attach_hover_lift(widget: QWidget, color: str | None = None):
    """Attach a subtle animated drop shadow that responds to hover events."""
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(0.0)
    effect.setOffset(0.0, 0.0)
    c = QColor(color or styles.ACCENT)
    c.setAlpha(120)
    effect.setColor(c)
    widget.setGraphicsEffect(effect)
    widget._hover_effect = effect
    widget._hover_anims = []
    return effect


def animate_hover_lift(widget: QWidget, enter: bool):
    effect = getattr(widget, "_hover_effect", None)
    if effect is None:
        return
    dur = styles.motion_duration(styles.MOTION_FAST + 20)
    target_blur = 24.0 if enter else 0.0
    target_off = 6.0 if enter else 0.0
    if dur <= 0:
        try:
            effect.setBlurRadius(target_blur)
            effect.setOffset(0.0, target_off)
        except RuntimeError:
            pass
        return
    try:
        anims = getattr(widget, "_hover_anims", [])
        for a in anims:
            a.stop()
        c = QColor(styles.ACCENT)
        c.setAlpha(120 if enter else 90)
        effect.setColor(c)
        a1 = QPropertyAnimation(effect, b"blurRadius", widget)
        a1.setDuration(dur)
        a1.setStartValue(float(effect.blurRadius()))
        a1.setEndValue(target_blur)
        a1.setEasingCurve(QEasingCurve.OutCubic)
        a2 = QPropertyAnimation(effect, b"offset", widget)
        a2.setDuration(dur)
        a2.setStartValue(effect.offset())
        a2.setEndValue(QPointF(0.0, target_off))
        a2.setEasingCurve(QEasingCurve.OutCubic)
        widget._hover_anims = [a1, a2]
        a1.start()
        a2.start()
    except RuntimeError:
        pass


# ══════════════════════════════════════════════════════════
#  Formatting / quality helpers
# ══════════════════════════════════════════════════════════

_COUNTRY_CODE_MAP = {
    "france": "FR", "united states": "US", "united states of america": "US",
    "usa": "US", "singapore": "SG", "romania": "RO", "germany": "DE",
    "united kingdom": "GB", "netherlands": "NL", "canada": "CA",
    "japan": "JP", "australia": "AU", "india": "IN", "brazil": "BR",
    "poland": "PL", "spain": "ES", "italy": "IT", "sweden": "SE",
    "switzerland": "CH", "finland": "FI", "norway": "NO", "belgium": "BE",
    "austria": "AT", "ireland": "IE", "turkey": "TR", "egypt": "EG",
    "saudi arabia": "SA", "united arab emirates": "AE", "algeria": "DZ",
    "morocco": "MA", "tunisia": "TN", "china": "CN", "south korea": "KR",
    "russia": "RU", "ukraine": "UA", "south africa": "ZA", "mexico": "MX",
    "argentina": "AR", "chile": "CL", "indonesia": "ID", "malaysia": "MY",
    "thailand": "TH", "vietnam": "VN", "philippines": "PH", "new zealand": "NZ",
}


def country_code_for(server: dict) -> str:
    code = str(server.get("country_code") or "").strip().upper()
    if len(code) == 2 and code.isalpha():
        return code
    country = str(server.get("country") or "").strip().lower()
    if country in _COUNTRY_CODE_MAP:
        return _COUNTRY_CODE_MAP[country]
    if len(country) >= 2 and country[:2].isalpha():
        return country[:2].upper()
    return "??"


def server_short_name(server: dict) -> str:
    """Human-friendly server label (country name, falling back to masked host)."""
    if not isinstance(server, dict):
        return "Server"
    country = str(server.get("country") or "").strip()
    if country and country.lower() not in ("unknown", "none", "n/a"):
        return country
    try:
        from core.display import server_display_addr
        addr = server_display_addr(server)
        if addr:
            return addr
    except Exception:
        pass
    return str(server.get("host") or server.get("url") or "Server")


def quality_info(rtt_ms, connected: bool = True) -> tuple[str, str]:
    """Return (label, colour) describing connection quality from RTT."""
    if not connected:
        return ("Offline", styles.TEXT_MUTED)
    try:
        rtt = float(rtt_ms)
    except (TypeError, ValueError):
        rtt = 0.0
    if rtt <= 0:
        return ("Measuring", styles.TEXT_DIM)
    if rtt < 80:
        return ("Excellent", styles.GREEN)
    if rtt < 180:
        return ("Good", styles.ACCENT)
    return ("High Latency", styles.YELLOW)


def quality_for_ping(ping_ms) -> tuple[str, str]:
    if not isinstance(ping_ms, (int, float)) or ping_ms < 0:
        return ("Offline", styles.TEXT_MUTED)
    if ping_ms < 80:
        return ("Excellent", styles.GREEN)
    if ping_ms < 180:
        return ("Good", styles.ACCENT)
    return ("High Latency", styles.YELLOW)


def best_server(servers: list) -> dict | None:
    """Return the online server with the lowest ping (no extra requests)."""
    online = [
        s for s in (servers or [])
        if s.get("status", "online") == "online"
        and isinstance(s.get("ping_ms"), (int, float))
        and s.get("ping_ms", -1) >= 0
    ]
    if not online:
        return None
    return min(online, key=lambda s: (s.get("ping_ms", 99999), s.get("rooms") or 99999))


def format_duration(seconds: float) -> str:
    s = max(0, int(seconds))
    h, r = divmod(s, 3600)
    m, sec = divmod(r, 60)
    if h:
        return f"{h}:{m:02}:{sec:02}"
    return f"{m}:{sec:02}"


def rel_time(iso_text: str) -> str:
    """Return a short relative time label from an ISO timestamp."""
    if not iso_text:
        return ""
    try:
        from datetime import datetime, timezone
        t = str(iso_text).replace("Z", "+00:00")
        dt = datetime.fromisoformat(t)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        diff = max(0.0, (datetime.now(timezone.utc) - dt).total_seconds())
        if diff < 60:
            return "just now"
        if diff < 3600:
            return f"{int(diff // 60)}m ago"
        if diff < 86400:
            return f"{int(diff // 3600)}h ago"
        return f"{int(diff // 86400)}d ago"
    except Exception:
        return ""


# ══════════════════════════════════════════════════════════
#  Toast notifications
# ══════════════════════════════════════════════════════════

class _Toast(QFrame):
    closed = Signal(object)

    def __init__(self, parent: QWidget, message: str, kind: str, title: str | None):
        super().__init__(parent)
        self.setObjectName("toast")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        self._closed = False
        self._duration = 2600

        palette = {
            "info": styles.ACCENT,
            "success": styles.GREEN,
            "warning": styles.YELLOW,
            "error": styles.RED,
        }
        accent = palette.get(kind, styles.ACCENT)

        self.setStyleSheet(f"""
            QFrame#toast {{
                background-color: {styles.BG_ELEVATED};
                border: 1px solid {styles.BORDER};
                border-radius: 11px;
            }}
            QLabel {{ background: transparent; }}
            QPushButton {{
                background: transparent;
                border: none;
                color: {styles.TEXT_MUTED};
                padding: 2px 4px;
                font-weight: 700;
            }}
            QPushButton:hover {{ color: {styles.TEXT}; }}
        """)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 9, 8, 9)
        lay.setSpacing(10)

        bar = QFrame()
        bar.setFixedWidth(3)
        bar.setStyleSheet(f"background-color: {accent}; border-radius: 1px;")
        lay.addWidget(bar)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(1)
        if title:
            t = QLabel(title)
            t.setStyleSheet(f"color: {accent}; font-size: 10px; font-weight: 800; letter-spacing: 0.8px;")
            text_col.addWidget(t)
        lbl = QLabel(message)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(f"color: {styles.TEXT}; font-size: 12px; font-weight: 600;")
        text_col.addWidget(lbl)
        lay.addLayout(text_col, stretch=1)

        btn = QPushButton("\u2715")
        btn.setCursor(Qt.PointingHandCursor)
        btn.setFixedSize(22, 22)
        btn.clicked.connect(self.fade_out)
        lay.addWidget(btn, alignment=Qt.AlignTop)

        self.setFixedWidth(360)

    def start(self, duration: int):
        self._duration = max(800, int(duration))
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.fade_out)
        self._timer.start(self._duration)
        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(0.0)
        self.setGraphicsEffect(self._effect)
        dur = styles.motion_duration(styles.MOTION_NORMAL)
        if dur <= 0:
            self._effect.setOpacity(1.0)
            return
        anim = QPropertyAnimation(self._effect, b"opacity", self)
        anim.setDuration(dur)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        self._in_anim = anim
        anim.start()

    def fade_out(self):
        if self._closed:
            return
        self._closed = True
        dur = styles.motion_duration(styles.MOTION_FAST + 20)
        if dur <= 0:
            self._finish()
            return
        effect = self.graphicsEffect()
        if not isinstance(effect, QGraphicsOpacityEffect):
            effect = QGraphicsOpacityEffect(self)
            effect.setOpacity(1.0)
            self.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(dur)
        anim.setStartValue(effect.opacity())
        anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve.InCubic)
        anim.finished.connect(self._finish)
        self._out_anim = anim
        anim.start()

    def _finish(self):
        self.closed.emit(self)
        self.hide()
        self.deleteLater()


class ToastManager(QObject):
    """Stacks animated toast notifications at the bottom-right of a window."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._window = parent
        self._toasts: list[_Toast] = []
        try:
            parent.installEventFilter(self)
        except RuntimeError:
            pass

    def eventFilter(self, obj, event):
        if obj is self._window and event.type() in (QEvent.Resize, QEvent.Show):
            self._reposition()
        return False

    def show(self, message: str, kind: str = "info",
             duration: int = 2600, title: str | None = None):
        try:
            if self._window is None or not self._window.isVisible():
                # Avoid creating hidden overlay widgets for background states.
                if not getattr(self, "_force_even_hidden", False):
                    return None
            toast = _Toast(self._window, message, kind, title)
            toast.adjustSize()
            h = max(46, toast.sizeHint().height())
            toast.resize(360, h)
            self._toasts.append(toast)
            toast.closed.connect(self._remove)
            self._reposition(new_toast=toast)
            toast.show()
            toast.raise_()
            toast.start(duration)
            return toast
        except RuntimeError:
            return None

    def _remove(self, toast):
        if toast in self._toasts:
            self._toasts.remove(toast)
        self._reposition()

    def _reposition(self, new_toast=None):
        try:
            w = self._window.width()
            h = self._window.height()
        except RuntimeError:
            return
        margin = 16
        y_cursor = h - margin
        for toast in reversed(self._toasts):
            tw = toast.width()
            th = toast.height()
            target = QPoint(max(margin, w - margin - tw), max(margin, y_cursor - th))
            y_cursor = target.y() - 8
            if toast is new_toast:
                toast.move(target + QPoint(0, 14))
                dur = styles.motion_duration(styles.MOTION_NORMAL)
                if dur > 0:
                    anim = QPropertyAnimation(toast, b"pos", toast)
                    anim.setDuration(dur)
                    anim.setStartValue(target + QPoint(0, 14))
                    anim.setEndValue(target)
                    anim.setEasingCurve(QEasingCurve.OutCubic)
                    toast._slide_anim = anim
                    anim.start()
                else:
                    toast.move(target)
            else:
                if toast.pos() != target:
                    dur = styles.motion_duration(styles.MOTION_FAST)
                    if dur <= 0:
                        toast.move(target)
                    else:
                        anim = QPropertyAnimation(toast, b"pos", toast)
                        anim.setDuration(dur)
                        anim.setStartValue(toast.pos())
                        anim.setEndValue(target)
                        anim.setEasingCurve(QEasingCurve.OutCubic)
                        toast._slide_anim = anim
                        anim.start()

    def clear(self):
        for t in list(self._toasts):
            try:
                t.hide()
                t.deleteLater()
            except RuntimeError:
                pass
        self._toasts.clear()


# ══════════════════════════════════════════════════════════
#  Elided label (responsive server cards)
# ══════════════════════════════════════════════════════════

class ElidedLabel(QLabel):
    """A QLabel that shortens its painted text with an ellipsis when narrow.

    ``text()`` always returns the full original text and the full text is
    also exposed as the tooltip; only the displayed text is elided.  Size
    hints are capped and the minimum width is zero so the label can shrink
    inside constrained layouts (e.g. the server card) without pushing
    sibling widgets outside the viewport.
    """

    def __init__(self, text: str = "", parent=None, mode=Qt.ElideMiddle,
                 max_hint_width: int = 150):
        super().__init__(parent)
        self._full_text = ""
        self._shown_text = None
        self._mode = mode
        self._max_hint_width = max(24, int(max_hint_width))
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(0)
        self.setText(text or "")

    def setText(self, text: str):
        self._full_text = text or ""
        self.setToolTip(self._full_text)
        self._apply_elide()
        self.updateGeometry()

    def text(self) -> str:
        return self._full_text

    def fullText(self) -> str:
        return self._full_text

    def _apply_elide(self):
        fm = self.fontMetrics()
        avail = self.width()
        if avail <= 0:
            shown = self._full_text
        else:
            shown = fm.elidedText(self._full_text, self._mode, avail)
        if shown != self._shown_text:
            self._shown_text = shown
            super().setText(shown)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_elide()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.FontChange, QEvent.StyleChange):
            self._apply_elide()

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        width = min(fm.horizontalAdvance(self._full_text) + 4, self._max_hint_width)
        height = max(super().sizeHint().height(), fm.height())
        return QSize(width, height)

    def minimumSizeHint(self) -> QSize:
        fm = self.fontMetrics()
        return QSize(0, max(super().minimumSizeHint().height(), fm.height()))


# ══════════════════════════════════════════════════════════
#  Sparkline
# ══════════════════════════════════════════════════════════

class SparklineWidget(QWidget):
    """Tiny pressure-free line chart for ping history."""

    def __init__(self, values=None, parent=None, height: int = 28):
        super().__init__(parent)
        self._values = [int(v) for v in (values or []) if isinstance(v, (int, float))]
        self.setFixedHeight(height)
        self.setMinimumWidth(54)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_values(self, values):
        self._values = [int(v) for v in (values or []) if isinstance(v, (int, float))]
        self.update()

    def set_color(self, color: str):
        self._color_override = color
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(2, 4, -2, -4)
        vals = self._values
        color = QColor(getattr(self, "_color_override", styles.ACCENT))
        if not vals:
            pen = QPen(QColor(styles.TEXT_MUTED))
            pen.setWidthF(1.0)
            pen.setStyle(Qt.DotLine)
            p.setPen(pen)
            y = rect.center().y()
            p.drawLine(rect.left(), y, rect.right(), y)
            p.end()
            return

        lo = min(vals)
        hi = max(vals)
        if hi == lo:
            hi = lo + 1
        span = max(1.0, float(hi - lo))
        n = len(vals)
        pts = []
        for i, v in enumerate(vals):
            x = rect.left() + (rect.width() * (i / max(1, n - 1)) if n > 1 else rect.width() / 2)
            y = rect.bottom() - ((v - lo) / span) * rect.height()
            pts.append(QPointF(x, y))

        if n >= 2:
            fill_path = QPainterPath()
            fill_path.moveTo(pts[0].x(), rect.bottom() + 2)
            for pt in pts:
                fill_path.lineTo(pt)
            fill_path.lineTo(pts[-1].x(), rect.bottom() + 2)
            fill_path.closeSubpath()
            grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
            c1 = QColor(color)
            c1.setAlpha(70)
            c2 = QColor(color)
            c2.setAlpha(0)
            grad.setColorAt(0.0, c1)
            grad.setColorAt(1.0, c2)
            p.fillPath(fill_path, QBrush(grad))

            pen = QPen(color, 1.8)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            line = QPainterPath()
            line.moveTo(pts[0])
            for pt in pts[1:]:
                line.lineTo(pt)
            p.drawPath(line)

        # Last point marker
        last = pts[-1]
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(color))
        p.drawEllipse(last, 2.4, 2.4)
        p.end()


# ══════════════════════════════════════════════════════════
#  Sync health panel
# ══════════════════════════════════════════════════════════

class SyncHealthPanel(QFrame):
    """Compact visual panel for local sync telemetry."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("healthCard")
        self._metrics = {
            "drift": 0.0, "rtt": 0.0, "offset": 0.0, "seq": 0,
            "paused": True, "proto": 2, "connected": False,
        }
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 12)
        lay.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(6)
        title = QLabel("SYNC HEALTH")
        title.setObjectName("tinyLabel")
        head.addWidget(title)
        head.addStretch()
        self._state_lbl = QLabel("\u25CF Waiting")
        self._state_lbl.setStyleSheet(f"color: {styles.TEXT_MUTED}; font-size: 11px; font-weight: 700;")
        head.addWidget(self._state_lbl)
        lay.addLayout(head)

        self._quality_lbl = QLabel("Measuring")
        self._quality_lbl.setStyleSheet(
            f"color: {styles.TEXT_DIM}; font-size: 11px; font-weight: 700;"
        )
        lay.addWidget(self._quality_lbl)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        self._value_labels = {}
        specs = [
            ("drift", "DRIFT"), ("rtt", "RTT"),
            ("offset", "CLOCK OFFSET"), ("seq", "SEQ"),
        ]
        for idx, (key, caption) in enumerate(specs):
            box = QFrame()
            box.setObjectName("metricCard")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(8, 6, 8, 6)
            bl.setSpacing(1)
            cap = QLabel(caption)
            cap.setStyleSheet(f"color: {styles.TEXT_MUTED}; font-size: 8px; font-weight: 700; letter-spacing: 0.8px;")
            bl.addWidget(cap)
            val = QLabel("--")
            val.setStyleSheet(f"color: {styles.TEXT}; font-size: 12px; font-weight: 700;")
            bl.addWidget(val)
            self._value_labels[key] = val
            grid.addWidget(box, idx // 2, idx % 2)
        lay.addLayout(grid)

    def set_metrics(self, *, drift=None, rtt=0.0, offset=0.0, seq=0,
                    paused=True, proto=2, connected=True):
        self._metrics = {
            "drift": drift, "rtt": rtt, "offset": offset, "seq": seq,
            "paused": paused, "proto": proto, "connected": connected,
        }
        self._render()

    def _render(self):
        m = self._metrics
        connected = bool(m.get("connected"))
        q_text, q_color = quality_info(m.get("rtt", 0.0), connected)
        self._quality_lbl.setText(f"\u25C6 {q_text}")
        self._quality_lbl.setStyleSheet(f"color: {q_color}; font-size: 11px; font-weight: 700;")

        if connected:
            if m.get("paused", True):
                self._state_lbl.setText("\u25CF Paused")
                self._state_lbl.setStyleSheet(f"color: {styles.TEXT_DIM}; font-size: 11px; font-weight: 700;")
            else:
                self._state_lbl.setText("\u25CF Playing")
                self._state_lbl.setStyleSheet(f"color: {styles.GREEN}; font-size: 11px; font-weight: 700;")
        else:
            self._state_lbl.setText("\u25CF Waiting")
            self._state_lbl.setStyleSheet(f"color: {styles.TEXT_MUTED}; font-size: 11px; font-weight: 700;")

        # Drift
        drift = m.get("drift")
        if drift is None:
            drift_txt, drift_clr = "--", styles.TEXT_MUTED
        else:
            ad = abs(float(drift))
            drift_txt = f"{float(drift):+.2f} s"
            drift_clr = styles.GREEN if ad < 0.25 else (styles.YELLOW if ad < 1.5 else styles.RED)
        self._set_metric("drift", drift_txt, drift_clr)

        # RTT
        rtt = m.get("rtt", 0.0) or 0.0
        self._set_metric("rtt", f"{int(round(float(rtt)))} ms" if rtt else "--", q_color if connected else styles.TEXT_MUTED)

        # Offset
        offset = m.get("offset", 0.0) or 0.0
        self._set_metric("offset", f"{float(offset):+.0f} ms", styles.TEXT)

        # Seq / protocol
        seq = int(m.get("seq", 0) or 0)
        proto = int(m.get("proto", 1) or 1)
        self._set_metric("seq", f"{seq}  \u00B7  v{proto}", styles.ACCENT if proto >= 2 else styles.TEXT_DIM)

    def _set_metric(self, key: str, text: str, color: str):
        lbl = self._value_labels.get(key)
        if lbl is not None:
            lbl.setText(text)
            lbl.setStyleSheet(f"color: {color}; font-size: 12px; font-weight: 700;")

    def refresh_theme(self):
        # Object-name QSS covers frames; inline colours need a re-render.
        self._render()


# ══════════════════════════════════════════════════════════
#  QR code encoder (byte mode, EC level M, versions 1..10)
# ══════════════════════════════════════════════════════════

_QR_ECC_PER_BLOCK_M = [None, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26]
_QR_BLOCKS_M = [None, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5]
_QR_TOTAL_CODEWORDS = {
    1: 26, 2: 44, 3: 70, 4: 100, 5: 134,
    6: 172, 7: 196, 8: 242, 9: 292, 10: 346,
}
_QR_ALIGN = {
    1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30],
    6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50],
}


def _gf_mul(x: int, y: int) -> int:
    z = 0
    for i in range(7, -1, -1):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z & 0xFF


def _rs_remainder(data: list, degree: int) -> list:
    # Build generator polynomial (high degree first): prod (x + alpha^i)
    gen = [1]
    root = 1
    for _ in range(degree):
        ng = [0] * (len(gen) + 1)
        for j, coeff in enumerate(gen):
            ng[j] ^= coeff
            ng[j + 1] ^= _gf_mul(coeff, root)
        gen = ng
        root = _gf_mul(root, 2)
    rem = [0] * degree
    for b in data:
        factor = b ^ rem[0]
        rem = rem[1:] + [0]
        for j in range(degree):
            rem[j] ^= _gf_mul(gen[j + 1], factor)
    return rem


def _qr_mask_condition(mask: int, x: int, y: int) -> bool:
    if mask == 0:
        return (x + y) % 2 == 0
    if mask == 1:
        return y % 2 == 0
    if mask == 2:
        return x % 3 == 0
    if mask == 3:
        return (x + y) % 3 == 0
    if mask == 4:
        return (x // 3 + y // 2) % 2 == 0
    if mask == 5:
        return (x * y) % 2 + (x * y) % 3 == 0
    if mask == 6:
        return ((x * y) % 2 + (x * y) % 3) % 2 == 0
    return ((x + y) % 2 + (x * y) % 3) % 2 == 0


def _qr_penalty(modules: list, size: int) -> int:
    score = 0
    # Rule 1: runs of 5+ same-colour modules
    for y in range(size):
        run_color = modules[y][0]
        run_len = 1
        for x in range(1, size):
            if modules[y][x] == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    score += 3 + (run_len - 5)
                run_color = modules[y][x]
                run_len = 1
        if run_len >= 5:
            score += 3 + (run_len - 5)
    for x in range(size):
        run_color = modules[0][x]
        run_len = 1
        for y in range(1, size):
            if modules[y][x] == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    score += 3 + (run_len - 5)
                run_color = modules[y][x]
                run_len = 1
        if run_len >= 5:
            score += 3 + (run_len - 5)

    # Rule 2: 2x2 same-colour blocks
    for y in range(size - 1):
        row0 = modules[y]
        row1 = modules[y + 1]
        for x in range(size - 1):
            c = row0[x]
            if row0[x + 1] == c and row1[x] == c and row1[x + 1] == c:
                score += 3

    # Rule 3: finder-like pattern 1:1:3:1:1 with 4 light modules
    pattern = [True, False, True, True, True, False, True]

    def _count_pattern(seq):
        count = 0
        n = len(seq)
        for i in range(n - 6):
            if seq[i:i + 7] == pattern:
                before = seq[max(0, i - 4):i]
                after = seq[i + 7:i + 11]
                if (len(before) == 4 and not any(before)) or (len(after) == 4 and not any(after)):
                    count += 1
        return count

    for y in range(size):
        score += 40 * _count_pattern(modules[y])
    for x in range(size):
        score += 40 * _count_pattern([modules[y][x] for y in range(size)])

    # Rule 4: dark balance
    dark = sum(1 for row in modules for v in row if v)
    total = size * size
    if total:
        k = abs((dark * 100) // total - 50) // 5
        score += k * 10
    return score


def qr_encode(text: str) -> list | None:
    """Encode *text* as a QR code matrix (list of rows of 0/1). Returns None on failure."""
    try:
        raw = str(text).encode("utf-8")
    except Exception:
        return None
    if not raw:
        return None

    version = None
    for v in range(1, 11):
        data_cw = _QR_TOTAL_CODEWORDS[v] - _QR_ECC_PER_BLOCK_M[v] * _QR_BLOCKS_M[v]
        header_bits = 4 + (8 if v <= 9 else 16)
        if header_bits + 8 * len(raw) <= data_cw * 8:
            version = v
            break
    if version is None:
        # Token is longer than 213 bytes: truncate as a last-resort fallback.
        raw = raw[:213]
        version = 10

    data_cw_count = _QR_TOTAL_CODEWORDS[version] - _QR_ECC_PER_BLOCK_M[version] * _QR_BLOCKS_M[version]

    # Bit stream: mode 0100 (byte), char count, payload, terminator, padding
    bits = []

    def _append(val, length):
        for i in range(length - 1, -1, -1):
            bits.append((val >> i) & 1)

    _append(0b0100, 4)
    _append(len(raw), 8 if version <= 9 else 16)
    for b in raw:
        _append(b, 8)
    for _ in range(4):
        if len(bits) < data_cw_count * 8:
            bits.append(0)
    while len(bits) % 8:
        bits.append(0)
    codewords = []
    for i in range(0, len(bits), 8):
        val = 0
        for b in bits[i:i + 8]:
            val = (val << 1) | b
        codewords.append(val)
    pad = (0xEC, 0x11)
    pi = 0
    while len(codewords) < data_cw_count:
        codewords.append(pad[pi % 2])
        pi += 1

    # Reed-Solomon blocks + interleave
    num_blocks = _QR_BLOCKS_M[version]
    ecc_len = _QR_ECC_PER_BLOCK_M[version]
    raw_cw = _QR_TOTAL_CODEWORDS[version]
    num_short = num_blocks - raw_cw % num_blocks
    short_len = raw_cw // num_blocks
    blocks = []
    k = 0
    for i in range(num_blocks):
        dat_len = short_len - ecc_len + (0 if i < num_short else 1)
        dat = list(codewords[k:k + dat_len])
        k += dat_len
        ecc = _rs_remainder(dat, ecc_len)
        if i < num_short:
            dat.append(0)  # dummy byte skipped during interleaving
        blocks.append(dat + ecc)
    all_cw = []
    for i in range(short_len + 1):
        for j in range(num_blocks):
            if i == short_len - ecc_len and j < num_short:
                continue
            if i < len(blocks[j]):
                all_cw.append(blocks[j][i])

    size = version * 4 + 17
    modules = [[False] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(x, y, dark):
        if 0 <= x < size and 0 <= y < size:
            modules[y][x] = bool(dark)
            is_func[y][x] = True

    def draw_finder(cx, cy):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                dist = max(abs(dx), abs(dy))
                set_func(cx + dx, cy + dy, dist != 2 and dist != 4)

    def draw_format(mask):
        ecl_bits = 0b00  # EC level M
        data = (ecl_bits << 3) | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        fb = ((data << 10) | rem) ^ 0x5412
        for i in range(0, 6):
            set_func(8, i, (fb >> i) & 1)
        set_func(8, 7, (fb >> 6) & 1)
        set_func(8, 8, (fb >> 7) & 1)
        set_func(7, 8, (fb >> 8) & 1)
        for i in range(9, 15):
            set_func(14 - i, 8, (fb >> i) & 1)
        for i in range(0, 8):
            set_func(size - 1 - i, 8, (fb >> i) & 1)
        for i in range(8, 15):
            set_func(8, size - 15 + i, (fb >> i) & 1)
        set_func(8, size - 8, True)

    def draw_version():
        if version < 7:
            return
        rem = version
        for _ in range(12):
            rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
        vb = (version << 12) | rem
        for i in range(18):
            bit = (vb >> i) & 1
            a = size - 11 + i % 3
            b = i // 3
            set_func(a, b, bit)
            set_func(b, a, bit)

    # Timing patterns
    for i in range(size):
        set_func(6, i, i % 2 == 0)
        set_func(i, 6, i % 2 == 0)
    # Finder patterns + separators
    draw_finder(3, 3)
    draw_finder(size - 4, 3)
    draw_finder(3, size - 4)
    # Alignment patterns
    apos = _QR_ALIGN[version]
    n = len(apos)
    for i in range(n):
        for j in range(n):
            if (i == 0 and j == 0) or (i == 0 and j == n - 1) or (i == n - 1 and j == 0):
                continue
            cx, cy = apos[i], apos[j]
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    dist = max(abs(dx), abs(dy))
                    set_func(cx + dx, cy + dy, dist != 1)
    # Reserve format / version areas before placing data
    draw_format(0)
    draw_version()

    total_bits = len(all_cw) * 8

    def place_data(mask):
        for y in range(size):
            for x in range(size):
                if not is_func[y][x]:
                    modules[y][x] = False
        bit_idx = 0
        for right in range(size - 1, 0, -2):
            if right <= 6:
                right -= 1
            for vert in range(size):
                for j in range(2):
                    x = right - j
                    upward = ((right + 1) & 2) == 0
                    y = (size - 1 - vert) if upward else vert
                    if is_func[y][x]:
                        continue
                    dark = False
                    if bit_idx < total_bits:
                        dark = ((all_cw[bit_idx >> 3] >> (7 - (bit_idx & 7))) & 1) != 0
                        bit_idx += 1
                    if _qr_mask_condition(mask, x, y):
                        dark = not dark
                    modules[y][x] = dark

    best = None
    best_score = None
    for mask in range(8):
        place_data(mask)
        draw_format(mask)
        score = _qr_penalty(modules, size)
        if best_score is None or score < best_score:
            best_score = score
            best = [row[:] for row in modules]

    return [[1 if v else 0 for v in row] for row in best] if best else None


class QRCodeWidget(QWidget):
    """Paints a real, scannable QR code for the invite token."""

    def __init__(self, text: str = "", parent=None, pixel_size: int = 200):
        super().__init__(parent)
        self._matrix = None
        self._text = ""
        self.setFixedSize(pixel_size, pixel_size)
        if text:
            self.set_text(text)

    def set_text(self, text: str):
        self._text = text or ""
        self._matrix = qr_encode(self._text) if self._text else None
        self.update()

    def has_data(self) -> bool:
        return self._matrix is not None

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        side = min(self.width(), self.height())
        pad = max(8, side // 16)
        p.fillRect(self.rect(), QColor("#FFFFFF"))
        if not self._matrix:
            p.setPen(QColor("#6B7280"))
            p.drawText(self.rect(), Qt.AlignCenter, "No QR data")
            p.end()
            return
        n = len(self._matrix)
        quiet = 2  # modules of quiet zone inside white padding
        cell = (side - pad * 2) / float(n + quiet * 2)
        ox = (self.width() - cell * (n + quiet * 2)) / 2.0 + cell * quiet
        oy = (self.height() - cell * (n + quiet * 2)) / 2.0 + cell * quiet
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0B0F12"))
        for y in range(n):
            row = self._matrix[y]
            run_start = None
            for x in range(n + 1):
                dark = x < n and row[x] == 1
                if dark and run_start is None:
                    run_start = x
                elif not dark and run_start is not None:
                    p.drawRect(QRectF(ox + run_start * cell, oy + y * cell,
                                      (x - run_start) * cell + 0.35, cell + 0.35))
                    run_start = None
        p.end()

    def render_pixmap(self, scale: int = 8) -> QPixmap:
        n = len(self._matrix) if self._matrix else 0
        if not n:
            return QPixmap()
        quiet = 4
        total = (n + quiet * 2) * scale
        pix = QPixmap(total, total)
        pix.fill(QColor("#FFFFFF"))
        p = QPainter(pix)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0B0F12"))
        for y in range(n):
            row = self._matrix[y]
            for x in range(n):
                if row[x] == 1:
                    p.drawRect((x + quiet) * scale, (y + quiet) * scale, scale, scale)
        p.end()
        return pix


# ══════════════════════════════════════════════════════════
#  Invite dialog (sheet with QR)
# ══════════════════════════════════════════════════════════

class InviteDialog(QDialog):
    """Modern invite sheet with QR code and copy actions."""

    def __init__(self, parent, *, token: str, password: str = "",
                 room_name: str = "", share_info: bool = True):
        super().__init__(parent)
        self._token = token or ""
        self._password = password or ""
        self._room = room_name or "Room"
        self._share_info = share_info
        self.setWindowTitle("Invite to Room")
        self.setModal(True)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet(styles.get_style())
        self._build()

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("dialogCard")
        outer.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(24, 22, 24, 22)
        lay.setSpacing(12)

        title = QLabel("Invite to Room")
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        sub = QLabel(f"Share this invite for \u201C{self._room}\u201D")
        sub.setObjectName("pageSubtitle")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        qr_box = QFrame()
        qr_box.setObjectName("inviteQrBox")
        qr_box.setFixedSize(224, 224)
        ql = QVBoxLayout(qr_box)
        ql.setContentsMargins(12, 12, 12, 12)
        ql.setAlignment(Qt.AlignCenter)
        self.qr = QRCodeWidget(self._token if self._token else "", pixel_size=200)
        ql.addWidget(self.qr, alignment=Qt.AlignCenter)
        lay.addWidget(qr_box, alignment=Qt.AlignCenter)

        caption = QLabel("Scan with your phone camera to copy the room token")
        caption.setObjectName("mutedLabel")
        caption.setAlignment(Qt.AlignCenter)
        lay.addWidget(caption)

        # Token row
        tok_lbl = QLabel("ROOM TOKEN")
        tok_lbl.setObjectName("fieldLabel")
        lay.addWidget(tok_lbl)
        tok_row = QHBoxLayout()
        tok_row.setSpacing(8)
        self.token_edit = QLineEdit(self._token)
        self.token_edit.setReadOnly(True)
        tok_row.addWidget(self.token_edit, stretch=1)
        copy_tok = QPushButton("Copy")
        copy_tok.setObjectName("accentBtn")
        copy_tok.setCursor(Qt.PointingHandCursor)
        copy_tok.clicked.connect(self._copy_token)
        tok_row.addWidget(copy_tok)
        lay.addLayout(tok_row)

        if self._password and self._share_info:
            pw_lbl = QLabel("PASSWORD")
            pw_lbl.setObjectName("fieldLabel")
            lay.addWidget(pw_lbl)
            pw_row = QHBoxLayout()
            pw_row.setSpacing(8)
            self.pw_edit = QLineEdit(self._password)
            self.pw_edit.setReadOnly(True)
            self.pw_edit.setEchoMode(QLineEdit.Password)
            pw_row.addWidget(self.pw_edit, stretch=1)
            show_btn = QPushButton("Show")
            show_btn.setObjectName("plainBtn")
            show_btn.setCursor(Qt.PointingHandCursor)
            show_btn.clicked.connect(lambda: self._toggle_pw(show_btn))
            pw_row.addWidget(show_btn)
            copy_pw = QPushButton("Copy")
            copy_pw.setObjectName("accentBtn")
            copy_pw.setCursor(Qt.PointingHandCursor)
            copy_pw.clicked.connect(self._copy_password)
            pw_row.addWidget(copy_pw)
            lay.addLayout(pw_row)
        else:
            self.pw_edit = None

        self._status = QLabel("")
        self._status.setStyleSheet(f"color: {styles.GREEN}; font-size: 11px; font-weight: 700;")
        self._status.setAlignment(Qt.AlignCenter)
        lay.addWidget(self._status)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        copy_invite = QPushButton("Copy Invite Text")
        copy_invite.setObjectName("accentBtn")
        copy_invite.setCursor(Qt.PointingHandCursor)
        copy_invite.clicked.connect(self._copy_invite)
        btn_row.addWidget(copy_invite, stretch=1)

        save_qr = QPushButton("Save QR")
        save_qr.setObjectName("plainBtn")
        save_qr.setCursor(Qt.PointingHandCursor)
        save_qr.clicked.connect(self._save_qr)
        btn_row.addWidget(save_qr)

        close_btn = QPushButton("Close")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

        self.setFixedWidth(470)
        self.adjustSize()

    def _toggle_pw(self, btn):
        if not self.pw_edit:
            return
        if self.pw_edit.echoMode() == QLineEdit.Password:
            self.pw_edit.setEchoMode(QLineEdit.Normal)
            btn.setText("Hide")
        else:
            self.pw_edit.setEchoMode(QLineEdit.Password)
            btn.setText("Show")

    def _flash(self, msg: str):
        self._status.setText(msg)

    def _copy_token(self):
        QApplication.clipboard().setText(self._token)
        self._flash("Token copied to clipboard")

    def _copy_password(self):
        QApplication.clipboard().setText(self._password)
        self._flash("Password copied to clipboard")

    def _invite_text(self) -> str:
        lines = [f"Join my SyncWatch room \u201C{self._room}\u201D!", f"Token: {self._token}"]
        if self._password and self._share_info:
            lines.append(f"Password: {self._password}")
        return "\n".join(lines)

    def _copy_invite(self):
        QApplication.clipboard().setText(self._invite_text())
        self._flash("Invite copied to clipboard")

    def _save_qr(self):
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        if not self.qr.has_data():
            QMessageBox.warning(self, "Save QR", "No QR code to save.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Invite QR", f"syncwatch-{self._room}-invite.png",
            "PNG Image (*.png)",
        )
        if not path:
            return
        pix = self.qr.render_pixmap(scale=10)
        if pix.save(path, "PNG"):
            self._flash("QR code saved")
        else:
            self._flash("Could not save QR code")

    def showEvent(self, event):
        super().showEvent(event)
        par = self.parentWidget()
        if par is not None:
            geo = par.geometry()
            self.move(
                geo.x() + (geo.width() - self.width()) // 2,
                geo.y() + (geo.height() - self.height()) // 2,
            )


# ══════════════════════════════════════════════════════════
#  Command palette (Ctrl+K)
# ══════════════════════════════════════════════════════════

class CommandPalette(QDialog):
    """Frameless command palette with fuzzy substring filtering."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Command Palette")
        self.setModal(True)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet(styles.get_style())
        self._commands = []
        self._filtered = []
        self.setFixedSize(580, 430)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("paletteFrame")
        outer.addWidget(frame)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._search = QLineEdit()
        self._search.setObjectName("paletteSearch")
        self._search.setPlaceholderText("Type a command or search\u2026")
        self._search.textChanged.connect(self._apply_filter)
        self._search.installEventFilter(self)
        lay.addWidget(self._search)

        self._list = QListWidget()
        self._list.setObjectName("paletteList")
        self._list.setFocusPolicy(Qt.NoFocus)
        self._list.itemClicked.connect(self._on_item_clicked)
        lay.addWidget(self._list, stretch=1)

        footer = QLabel("  \u2191\u2193  Navigate    \u21B5  Run    Esc  Close")
        footer.setObjectName("mutedLabel")
        footer.setStyleSheet(
            f"color: {styles.TEXT_MUTED}; font-size: 10px; font-weight: 600; "
            f"padding: 8px 14px; border-top: 1px solid {styles.BORDER};"
        )
        lay.addWidget(footer)

    def set_commands(self, commands: list):
        """commands: list of dicts {title, subtitle, keywords, callback, hint}."""
        self._commands = list(commands)
        self._search.clear()
        self._apply_filter("")

    def _apply_filter(self, text: str):
        q = (text or "").strip().lower()
        self._list.clear()
        self._filtered = []
        for cmd in self._commands:
            hay = " ".join([
                str(cmd.get("title", "")),
                str(cmd.get("subtitle", "")),
                str(cmd.get("keywords", "")),
            ]).lower()
            if q and not all(tok in hay for tok in q.split()):
                continue
            self._filtered.append(cmd)
            title = str(cmd.get("title", ""))
            subtitle = str(cmd.get("subtitle", ""))
            hint = str(cmd.get("hint", ""))
            text_line = f"{title}    {hint}" if hint else title
            item = QListWidgetItem(f"{text_line}\n{subtitle}" if subtitle else text_line)
            item.setSizeHint(QSize(0, 48 if subtitle else 36))
            self._list.addItem(item)
        if self._filtered:
            self._list.setCurrentRow(0)

    def _on_item_clicked(self, item):
        self._activate(self._list.row(item))

    def _activate(self, row: int):
        if row < 0 or row >= len(self._filtered):
            return
        cb = self._filtered[row].get("callback")
        self.accept()
        if callable(cb):
            QTimer.singleShot(0, cb)

    def eventFilter(self, obj, event):
        if obj is self._search and event.type() == QEvent.KeyPress:
            key = event.key()
            if key in (Qt.Key_Down, Qt.Key_Up):
                row = self._list.currentRow()
                count = self._list.count()
                if count:
                    if key == Qt.Key_Down:
                        row = (row + 1) % count
                    else:
                        row = (row - 1) % count
                    self._list.setCurrentRow(row)
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self._activate(self._list.currentRow())
                return True
            if key == Qt.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.reject()
        else:
            super().keyPressEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        par = self.parentWidget()
        if par is not None:
            geo = par.geometry()
            self.move(
                geo.x() + (geo.width() - self.width()) // 2,
                geo.y() + max(60, (geo.height() - self.height()) // 3),
            )
        self._search.setFocus()
        self._search.selectAll()


# ══════════════════════════════════════════════════════════
#  Shortcuts overlay
# ══════════════════════════════════════════════════════════

class ShortcutsOverlay(QDialog):
    """Modal keyboard-shortcuts cheat sheet."""

    def __init__(self, parent, shortcuts: list, title: str = "Keyboard Shortcuts"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet(styles.get_style())

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("dialogCard")
        outer.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(12)

        head = QHBoxLayout()
        title_lbl = QLabel(title)
        title_lbl.setObjectName("pageTitle")
        head.addWidget(title_lbl)
        head.addStretch()
        close_btn = QPushButton("\u2715")
        close_btn.setObjectName("iconBtn")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        head.addWidget(close_btn)
        lay.addLayout(head)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(9)
        for row, (keys, desc) in enumerate(shortcuts):
            key_lbl = QLabel(keys)
            key_lbl.setStyleSheet(
                f"color: {styles.ACCENT}; background-color: {styles.BG_OVERLAY}; "
                f"border: 1px solid {styles.BORDER}; border-radius: 6px; "
                f"padding: 4px 9px; font-family: 'Cascadia Mono', 'Consolas', monospace; "
                f"font-size: 11px; font-weight: 700;"
            )
            key_lbl.setAlignment(Qt.AlignCenter)
            desc_lbl = QLabel(desc)
            desc_lbl.setStyleSheet(f"color: {styles.TEXT_DIM}; font-size: 12px;")
            grid.addWidget(key_lbl, row, 0, Qt.AlignLeft)
            grid.addWidget(desc_lbl, row, 1, Qt.AlignLeft)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)

        hint = QLabel("Press Esc or click \u2715 to close")
        hint.setObjectName("mutedLabel")
        hint.setAlignment(Qt.AlignCenter)
        lay.addWidget(hint)

        self.setFixedWidth(460)
        self.adjustSize()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Question):
            self.accept()
        else:
            super().keyPressEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        par = self.parentWidget()
        if par is not None:
            geo = par.geometry()
            self.move(
                geo.x() + (geo.width() - self.width()) // 2,
                geo.y() + (geo.height() - self.height()) // 2,
            )


# ══════════════════════════════════════════════════════════
#  Session summary dialog
# ══════════════════════════════════════════════════════════

class SessionSummaryDialog(QDialog):
    """Non-blocking post-session summary card."""

    def __init__(self, parent, summary: dict):
        super().__init__(parent)
        self._summary = dict(summary or {})
        self.setWindowTitle("Session Summary")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setStyleSheet(styles.get_style())
        self._build()

    def _build(self):
        s = self._summary
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("dialogCard")
        outer.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(12)

        title = QLabel("Session Summary")
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        room = str(s.get("room", "Room"))
        sub = QLabel(f"Room \u201C{room}\u201D \u00B7 Thanks for watching together")
        sub.setObjectName("pageSubtitle")
        lay.addWidget(sub)

        grid = QGridLayout()
        grid.setSpacing(8)
        duration = format_duration(float(s.get("duration_s", 0) or 0))
        avg_drift = float(s.get("avg_drift_s", 0) or 0)
        max_drift = float(s.get("max_drift_s", 0) or 0)
        cards = [
            ("WATCH TIME", duration, styles.ACCENT),
            ("AVG DRIFT", f"{avg_drift * 1000:+.0f} ms" if s.get("drift_samples") else "0 ms", styles.GREEN),
            ("MAX DRIFT", f"{max_drift * 1000:.0f} ms" if s.get("drift_samples") else "0 ms", styles.YELLOW),
            ("DISCONNECTS", str(int(s.get("disconnects", 0) or 0)), styles.TEXT),
            ("PARTICIPANTS", str(int(s.get("users", 0) or 0)), styles.TEXT),
            ("READY TOGGLES", str(int(s.get("ready_toggles", 0) or 0)), styles.TEXT),
        ]
        for idx, (caption, value, color) in enumerate(cards):
            box = QFrame()
            box.setObjectName("metricCard")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(12, 10, 12, 10)
            bl.setSpacing(2)
            cap = QLabel(caption)
            cap.setStyleSheet(f"color: {styles.TEXT_MUTED}; font-size: 9px; font-weight: 700; letter-spacing: 0.8px;")
            bl.addWidget(cap)
            val = QLabel(value)
            val.setStyleSheet(f"color: {color}; font-size: 18px; font-weight: 800;")
            bl.addWidget(val)
            grid.addWidget(box, idx // 3, idx % 3)
        lay.addLayout(grid)

        msg_info = s.get("messages") or {}
        if isinstance(msg_info, dict) and msg_info:
            traffic = QLabel(
                f"Protocol v{int(s.get('proto', 1) or 1)} \u00B7 "
                f"in {int(msg_info.get('messages_in', 0) or 0)} / out {int(msg_info.get('messages_out', 0) or 0)} messages"
            )
            traffic.setObjectName("mutedLabel")
            traffic.setAlignment(Qt.AlignCenter)
            lay.addWidget(traffic)

        btn = QPushButton("Done")
        btn.setObjectName("accentBtn")
        btn.setMinimumHeight(38)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(self.accept)
        lay.addWidget(btn)

        self.setFixedWidth(500)
        self.adjustSize()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter):
            self.accept()
        else:
            super().keyPressEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        par = self.parentWidget()
        if par is not None and par.isVisible():
            geo = par.geometry()
            self.move(
                geo.x() + (geo.width() - self.width()) // 2,
                geo.y() + (geo.height() - self.height()) // 2,
            )


# ══════════════════════════════════════════════════════════
#  Room-side settings dialog (theme, accent, player, paths)
# ══════════════════════════════════════════════════════════

class RoomSettingsDialog(QDialog):
    """Change appearance, active player and player paths from inside a room.

    Theme and accent apply instantly (and are persisted). Player choice and
    executable paths are stored in the existing INI settings and take effect
    the next time a room is opened.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._store = LocalStore()
        self._qsettings = QSettings(get_settings_path(), QSettings.IniFormat)
        self.setWindowTitle("Room Settings")
        self.setModal(True)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet(styles.get_style())

        player = str(self._qsettings.value("player", "vlc") or "vlc").lower()
        self._player_choice = player if player in ("vlc", "mpv") else "vlc"
        self._orig_theme = styles.current_theme()
        self._orig_accent = styles.current_accent()
        self._saved = False
        self._build()
        self._refresh_controls()
        self.adjustSize()

    @staticmethod
    def _set_obj(widget, name: str):
        if widget.objectName() == name:
            return
        widget.setObjectName(name)
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    # ── UI ──
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("dialogCard")
        outer.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(10)

        title = QLabel("Room Settings")
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        sub = QLabel(
            "Theme and accent apply instantly to this room. Player choice and "
            "paths are saved for the next room you open."
        )
        sub.setObjectName("pageSubtitle")
        sub.setWordWrap(True)
        lay.addWidget(sub)
        lay.addSpacing(4)

        # ── Appearance ──
        sec_app = QLabel("APPEARANCE")
        sec_app.setObjectName("tinyLabel")
        lay.addWidget(sec_app)

        theme_lbl = QLabel("THEME")
        theme_lbl.setObjectName("fieldLabel")
        lay.addWidget(theme_lbl)
        theme_row = QHBoxLayout()
        theme_row.setSpacing(8)
        self._dark_btn = QPushButton("  Dark Mode")
        self._dark_btn.setCursor(Qt.PointingHandCursor)
        self._dark_btn.setMinimumHeight(34)
        self._dark_btn.setIconSize(QSize(15, 15))
        self._dark_btn.clicked.connect(lambda: self._apply_theme("dark"))
        theme_row.addWidget(self._dark_btn)
        self._light_btn = QPushButton("  Light Mode")
        self._light_btn.setCursor(Qt.PointingHandCursor)
        self._light_btn.setMinimumHeight(34)
        self._light_btn.setIconSize(QSize(15, 15))
        self._light_btn.clicked.connect(lambda: self._apply_theme("light"))
        theme_row.addWidget(self._light_btn)
        theme_row.addStretch(1)
        lay.addLayout(theme_row)
        lay.addSpacing(4)

        accent_lbl = QLabel("ACCENT COLOR")
        accent_lbl.setObjectName("fieldLabel")
        lay.addWidget(accent_lbl)
        accent_row = QHBoxLayout()
        accent_row.setSpacing(6)
        self._accent_btns = {}
        for key, info in styles.ACCENT_THEMES.items():
            btn = QPushButton("  " + info.get("label", key.title()))
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(32)
            btn.setIconSize(QSize(13, 13))
            btn.clicked.connect(lambda _=False, n=key: self._apply_accent(n))
            accent_row.addWidget(btn)
            self._accent_btns[key] = btn
        accent_row.addStretch(1)
        lay.addLayout(accent_row)
        lay.addSpacing(6)

        sep = QFrame()
        sep.setObjectName("separator")
        sep.setFixedHeight(1)
        lay.addWidget(sep)
        lay.addSpacing(2)

        # ── Player & paths ──
        sec_player = QLabel("PLAYER & PATHS")
        sec_player.setObjectName("tinyLabel")
        lay.addWidget(sec_player)

        player_lbl = QLabel("DEFAULT PLAYER")
        player_lbl.setObjectName("fieldLabel")
        lay.addWidget(player_lbl)
        player_row = QHBoxLayout()
        player_row.setSpacing(8)
        self._vlc_btn = QPushButton("  VLC")
        self._vlc_btn.setCursor(Qt.PointingHandCursor)
        self._vlc_btn.setMinimumHeight(34)
        self._vlc_btn.setIconSize(QSize(15, 15))
        self._vlc_btn.clicked.connect(lambda: self._set_player("vlc"))
        player_row.addWidget(self._vlc_btn)
        self._mpv_btn = QPushButton("  MPV")
        self._mpv_btn.setCursor(Qt.PointingHandCursor)
        self._mpv_btn.setMinimumHeight(34)
        self._mpv_btn.setIconSize(QSize(15, 15))
        self._mpv_btn.clicked.connect(lambda: self._set_player("mpv"))
        player_row.addWidget(self._mpv_btn)
        player_row.addStretch(1)
        lay.addLayout(player_row)
        lay.addSpacing(2)

        vlc_lbl = QLabel("VLC PATH")
        vlc_lbl.setObjectName("fieldLabel")
        lay.addWidget(vlc_lbl)
        vlc_row = QHBoxLayout()
        vlc_row.setSpacing(8)
        self.vlc_edit = QLineEdit(str(self._qsettings.value("vlc_path", "") or ""))
        self.vlc_edit.setPlaceholderText("Auto-detected or browse manually")
        vlc_row.addWidget(self.vlc_edit, stretch=1)
        self._vlc_browse = QPushButton("  Browse")
        self._vlc_browse.setObjectName("plainBtn")
        self._vlc_browse.setCursor(Qt.PointingHandCursor)
        self._vlc_browse.setFixedHeight(36)
        self._vlc_browse.setIconSize(QSize(15, 15))
        self._vlc_browse.clicked.connect(lambda: self._browse(self.vlc_edit, "Select VLC Executable"))
        vlc_row.addWidget(self._vlc_browse)
        lay.addLayout(vlc_row)
        lay.addSpacing(2)

        mpv_lbl = QLabel("MPV PATH")
        mpv_lbl.setObjectName("fieldLabel")
        lay.addWidget(mpv_lbl)
        mpv_row = QHBoxLayout()
        mpv_row.setSpacing(8)
        self.mpv_edit = QLineEdit(str(self._qsettings.value("mpv_path", "") or ""))
        self.mpv_edit.setPlaceholderText("Auto-detected or browse manually")
        mpv_row.addWidget(self.mpv_edit, stretch=1)
        self._mpv_browse = QPushButton("  Browse")
        self._mpv_browse.setObjectName("plainBtn")
        self._mpv_browse.setCursor(Qt.PointingHandCursor)
        self._mpv_browse.setFixedHeight(36)
        self._mpv_browse.setIconSize(QSize(15, 15))
        self._mpv_browse.clicked.connect(lambda: self._browse(self.mpv_edit, "Select MPV Executable"))
        mpv_row.addWidget(self._mpv_browse)
        lay.addLayout(mpv_row)
        lay.addSpacing(8)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        hint = QLabel("Preferences are stored on this device only.")
        hint.setObjectName("infoLabel")
        hint.setWordWrap(True)
        footer.addWidget(hint, stretch=1)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("plainBtn")
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.setFixedHeight(38)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self._save_btn = QPushButton("Save Settings")
        self._save_btn.setObjectName("accentBtn")
        self._save_btn.setCursor(Qt.PointingHandCursor)
        self._save_btn.setFixedHeight(38)
        self._save_btn.setFont(QFont("Segoe UI", 11, QFont.Bold))
        self._save_btn.clicked.connect(self._save)
        footer.addWidget(self._save_btn)
        lay.addLayout(footer)

        self.setFixedWidth(540)

    # ── Actions ──
    def _apply_theme(self, name: str):
        styles.set_theme(name)
        self._qsettings.setValue("theme", name)
        self._qsettings.sync()
        self._restyle()

    def _apply_accent(self, name: str):
        styles.set_accent(name)
        self._store.set_accent(name)
        self._restyle()

    def _set_player(self, choice: str):
        self._player_choice = "mpv" if choice == "mpv" else "vlc"
        self._refresh_controls()

    def _browse(self, field: QLineEdit, title: str):
        path, _ = QFileDialog.getOpenFileName(
            self, title, "", "Executables (*.exe);;All Files (*)",
        )
        if path:
            field.setText(path)

    def _restyle(self):
        self.setStyleSheet(styles.get_style())
        self._refresh_controls()
        parent = self.parent()
        if parent is not None and hasattr(parent, "refresh_theme"):
            try:
                parent.refresh_theme()
            except RuntimeError:
                pass

    def _refresh_controls(self):
        theme = styles.current_theme()
        accent = styles.current_accent()
        self._set_obj(self._dark_btn, "accentBtn" if theme == "dark" else "plainBtn")
        self._set_obj(self._light_btn, "accentBtn" if theme != "dark" else "plainBtn")
        for btn, icon_name in ((self._dark_btn, "moon"), (self._light_btn, "sun")):
            col = styles.BTN_TEXT if btn.objectName() == "accentBtn" else styles.TEXT
            btn.setIcon(make_icon(icon_name, 15, col))
        for key, btn in self._accent_btns.items():
            self._set_obj(btn, "accentBtn" if key == accent else "plainBtn")
            hex_c = styles.ACCENT_THEMES.get(key, {}).get(theme, {}).get("ACCENT", styles.ACCENT)
            btn.setIcon(make_swatch_icon(hex_c, 13))
        self._set_obj(self._vlc_btn, "accentBtn" if self._player_choice == "vlc" else "plainBtn")
        self._set_obj(self._mpv_btn, "accentBtn" if self._player_choice == "mpv" else "plainBtn")
        for btn in (self._vlc_btn, self._mpv_btn):
            col = styles.BTN_TEXT if btn.objectName() == "accentBtn" else styles.TEXT
            btn.setIcon(make_icon("player", 15, col))
        for btn in (self._vlc_browse, self._mpv_browse):
            btn.setIcon(make_icon("folder", 15, styles.TEXT_DIM))

    def _save(self):
        s = self._qsettings
        s.setValue("player", self._player_choice)
        s.setValue("vlc_path", self.vlc_edit.text().strip())
        s.setValue("mpv_path", self.mpv_edit.text().strip())
        s.sync()
        self._saved = True
        self.accept()

    def reject(self):
        """Cancel: revert the live theme/accent preview and close."""
        changed = False
        if styles.current_theme() != self._orig_theme:
            styles.set_theme(self._orig_theme)
            self._qsettings.setValue("theme", self._orig_theme)
            self._qsettings.sync()
            changed = True
        if styles.current_accent() != self._orig_accent:
            styles.set_accent(self._orig_accent)
            self._store.set_accent(self._orig_accent)
            changed = True
        if changed:
            self._restyle()
        super().reject()

    def showEvent(self, event):
        super().showEvent(event)
        par = self.parentWidget()
        if par is not None and par.isVisible():
            geo = par.geometry()
            self.move(
                geo.x() + (geo.width() - self.width()) // 2,
                geo.y() + (geo.height() - self.height()) // 2,
            )
