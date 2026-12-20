"""
SyncWatch - Room session window (Obsidian UI, selectable accents).
"""
import html
import os
import re
import logging
import shutil
import time
from datetime import datetime
from hashlib import md5
from threading import Thread
from urllib.request import Request, urlopen
from urllib.error import URLError

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QTextEdit, QListWidget, QListWidgetItem, QFileDialog,
    QMessageBox, QSplitter, QFrame, QMenu, QApplication, QSizePolicy,
    QStyledItemDelegate, QStyle, QGraphicsOpacityEffect,
)
from PySide6.QtCore import (
    Qt, Signal, QTimer, QSize, QRect, QModelIndex, QUrl, QPropertyAnimation,
    QEasingCurve, QSettings,
)
from PySide6.QtGui import (
    QFont, QColor, QTextCursor, QPen, QMovie, QTextDocument, QImage,
    QKeySequence, QShortcut,
)

from . import styles
from .icons import make_icon
from .widgets import (
    LocalStore, ToastManager, SyncHealthPanel, InviteDialog,
    ShortcutsOverlay, RoomSettingsDialog, fade_in, pulse,
)
from core.paths import get_gif_cache_dir, get_settings_path
from core.vlc_controller import VLCController
from core.mpv_controller import MPVController
from .win_utils import clear_title_bar_icon

log = logging.getLogger(__name__)

# Prefix role + color role for custom delegate
_ROLE_PREFIX = Qt.UserRole + 1
_ROLE_PREFIX_COLOR = Qt.UserRole + 2
_ROLE_NAME_COLOR = Qt.UserRole + 3
_ROLE_FILE_LINE = Qt.UserRole + 4

# GIF URL detection
_GIF_URL_RE = re.compile(
    r'(https?://[^\s<>"]+\.gif\b(?:\?[^\s<>"]*)?)'                              # any direct .gif URL
    r'|(https?://(?:media\.giphy\.com|media\d*\.tenor\.com|i\.imgur\.com'         # known GIF hosts
    r'|cdn\.discordapp\.com|media\.discordapp\.net'                               # Discord CDN
    r'|c\.tenor\.com|media\.tenor\.com'                                           # Tenor variants
    r')/[^\s<>"]+)'
    r'|(https?://giphy\.com/gifs/[^\s<>"]+)'                                     # Giphy page URL
    r'|(https?://tenor\.com/(?:view|[a-z]{2}/view)/[^\s<>"]+)',                  # Tenor page URL
    re.IGNORECASE,
)
_MAX_GIF_SIZE = 10 * 1024 * 1024  # 10 MB
_MAX_ACTIVE_GIFS = 15


def _resolve_gif_url(url: str) -> str:
    """Convert page URLs (giphy.com/gifs, tenor.com/view) to direct media URLs."""
    # Giphy page: https://giphy.com/gifs/...-{id} -> direct media URL
    m = re.match(r'https?://giphy\.com/gifs/(?:.*-)?([a-zA-Z0-9]+)$', url)
    if m:
        return f"https://media.giphy.com/media/{m.group(1)}/giphy.gif"
    # Tenor page: scrape og:image from the HTML
    if re.match(r'https?://tenor\.com/', url):
        try:
            req = Request(url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            })
            with urlopen(req, timeout=10) as resp:
                html = resp.read(128 * 1024).decode("utf-8", errors="ignore")
            # Try any og:image (modern Tenor may serve .gif, .png, or .webp)
            og = re.search(
                r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
                html, re.IGNORECASE,
            )
            if not og:
                og = re.search(
                    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
                    html, re.IGNORECASE,
                )
            if og:
                return og.group(1)
        except Exception as e:
            log.debug("Tenor page scrape failed: %s", e)
    return url


class _UserItemDelegate(QStyledItemDelegate):
    """Draws user items with an orange prefix and status-colored name."""

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(painter.RenderHint.Antialiasing)

        # Draw selection / hover background
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor(styles.BG_ELEVATED))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(option.rect, QColor(styles.BG_OVERLAY))

        rect = option.rect.adjusted(10, 0, -6, 0)
        prefix = index.data(_ROLE_PREFIX) or ""
        prefix_color = index.data(_ROLE_PREFIX_COLOR) or styles.ORANGE
        name_color = index.data(_ROLE_NAME_COLOR) or styles.TEXT
        display = index.data(Qt.DisplayRole) or ""
        file_line = index.data(_ROLE_FILE_LINE) or ""

        # --- Draw prefix (orange) ---
        font = painter.font()
        font.setPointSize(11)
        painter.setFont(font)
        painter.setPen(QPen(QColor(prefix_color)))
        prefix_rect = QRect(rect.x(), rect.y(), 20, rect.height() if not file_line else rect.height() // 2 + 4)
        painter.drawText(prefix_rect, Qt.AlignLeft | Qt.AlignVCenter, prefix)

        # --- Draw name + tag (status colour) ---
        name_font = QFont(font)
        name_font.setPointSize(10)
        is_bold = index.data(Qt.FontRole)
        if is_bold:
            name_font.setBold(True)
        painter.setFont(name_font)
        painter.setPen(QPen(QColor(name_color)))
        name_rect = QRect(rect.x() + 22, rect.y(), rect.width() - 22, rect.height() if not file_line else rect.height() // 2 + 4)
        painter.drawText(name_rect, Qt.AlignLeft | Qt.AlignVCenter, display)

        # --- Draw file line (dim) ---
        if file_line:
            file_font = QFont(font)
            file_font.setPointSize(8)
            painter.setFont(file_font)
            painter.setPen(QPen(QColor(styles.TEXT_DIM)))
            file_rect = QRect(rect.x() + 22, rect.y() + rect.height() // 2 + 2, rect.width() - 22, rect.height() // 2 - 4)
            painter.drawText(file_rect, Qt.AlignLeft | Qt.AlignVCenter, file_line)

        painter.restore()

    def sizeHint(self, option, index):
        file_line = index.data(_ROLE_FILE_LINE)
        return QSize(0, 48 if file_line else 30)


class RoomWindow(QWidget):
    """Main session window for a SyncWatch room."""

    closed = Signal()
    about_to_close = Signal()  # Emitted BEFORE fade — MainWindow should start showing immediately
    session_ended = Signal(dict)  # Final local-only session summary
    _gif_ready = Signal(str, str, str)  # local_path, username, gif_url

    def __init__(
        self,
        client,
        vlc,
        is_host: bool,
        username: str,
        room_name: str,
        password: str,
        public_url: str,
        share_info: bool = True,
        features_enabled: bool = False,
    ):
        super().__init__()
        self._client = client
        self._vlc = vlc
        self._player_prefs = self._read_player_prefs()
        self._is_host = is_host
        self._username = username
        self._room_name = room_name or "Room"
        self._password = password
        self._public_url = public_url
        self._share_info = share_info
        self._features_enabled = features_enabled

        # ── Local-only UI state (no extra server traffic) ──
        self._local_store = LocalStore()
        self._compact = self._local_store.compact_mode()
        self._toast_manager = None
        self._health_panel = None
        self._pending_file = None
        self._invite_dialog = None
        self._right_tab = 0
        self._activity_entries: list = []
        self._activity_sources: list = []
        self._activity_mono: list = []
        self._last_activity_text = ""
        self._last_activity_ts = 0.0
        self._session_started_at = time.monotonic()
        self._session_disconnects = 0
        self._session_drift_samples: list = []
        self._session_max_drift = 0.0
        self._session_ready_toggles = 0
        self._session_max_users = 0
        self._session_summary = None
        self._fading_out = False
        self._torn_down = False
        self._closed_emitted = False
        self._session_ended_emitted = False

        self._users: dict = {}
        self._is_ready = False
        self._host_username = username if is_host else ""
        self._host_file_name = ""
        self._host_file_size = 0
        self._syncing = False
        self._sync_gen = 0
        self._file_loaded = False
        self._all_ready = False

        self._last_sync_paused: bool = True
        self._last_sync_position: float = 0.0

        # ── Protocol v2 timeline / scheduling / telemetry state ──
        self._timeline_position = 0.0
        self._timeline_server_ts_ms = 0
        self._timeline_paused = True
        self._timeline_seq = 0
        self._timeline_play_at_ms = 0
        self._timeline_set_by = ""
        self._server_playing = False
        self._pending_sync = None
        self._sync_apply_scheduled = False
        self._scheduled_play_active = False
        self._play_generation = 0
        self._rate_applied = 1.0
        self._telemetry_enabled = os.environ.get("SYNCWATCH_TELEMETRY", "").strip() == "1"
        self._last_telemetry_log = 0.0
        self._last_drift_seek = 0.0

        # Delayed start timer for scheduled playback (play_at)
        self._play_timer = QTimer(self)
        self._play_timer.setSingleShot(True)
        self._play_timer.timeout.connect(self._on_play_timer)

        # Local soft drift correction timer
        self._drift_timer = QTimer(self)
        self._drift_timer.setInterval(1000)
        self._drift_timer.timeout.connect(self._soft_drift_check)

        # Chat mute state
        self._chat_muted: bool = False

        # GIF support
        self._gif_movies: dict = {}  # resource_name -> QMovie
        self._gif_counter = 0
        self._gif_dir = get_gif_cache_dir()

        # Periodic sync heartbeat timer
        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(1000)
        self._sync_timer.timeout.connect(self._sync_heartbeat)

        # Periodic file label refresh (updates position/duration in real time)
        self._file_label_timer = QTimer(self)
        self._file_label_timer.setInterval(500)
        self._file_label_timer.timeout.connect(self._refresh_file_label)

        self.setWindowTitle(" ")
        self.setMinimumSize(620, 500)
        self.resize(1100, 720)
        self.setStyleSheet(styles.get_style())

        self._build_ui()
        self._refresh_icon()
        self._wire_signals()
        self._refresh_ready_btn()
        self._refresh_host_pill()
        self._set_connection_pill(self._client_connected())
        self._set_right_tab(0)
        self._update_ready_all_btn()
        self._update_chat_muted_ui()
        self._update_telemetry_tooltip()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, lambda: clear_title_bar_icon(self))

    # ══════════════════════════════════════════════════════
    #  UI
    # ══════════════════════════════════════════════════════

    def _build_ui(self):
        self.setProperty("compact", bool(self._compact))
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Top bar ──
        top = QFrame()
        top.setObjectName("topBar")
        top_lay = QVBoxLayout(top)
        top_lay.setContentsMargins(16, 10, 16, 10)
        top_lay.setSpacing(8)

        head_row = QHBoxLayout()
        head_row.setSpacing(10)

        self._room_lbl = QLabel(self._room_name)
        self._room_lbl.setObjectName("roomTitle")
        head_row.addWidget(self._room_lbl)

        self._host_pill = QLabel("HOST" if self._is_host else "GUEST")
        self._host_pill.setObjectName("hostPill" if self._is_host else "guestPill")
        head_row.addWidget(self._host_pill)

        self._conn_pill = QLabel("\u25CF Offline")
        self._conn_pill.setObjectName("offlinePill")
        head_row.addWidget(self._conn_pill)
        head_row.addStretch(1)

        self._invite_btn = QPushButton("\u2709  Invite")
        self._invite_btn.setObjectName("inviteBtn")
        self._invite_btn.setCursor(Qt.PointingHandCursor)
        self._invite_btn.setToolTip("Invite people \u2014 shows the room token, password and a QR code (Ctrl+I)")
        self._invite_btn.clicked.connect(self._open_invite_dialog)
        self._invite_btn.setVisible(
            bool(self._public_url) and (self._is_host or self._share_info)
        )
        head_row.addWidget(self._invite_btn)

        self._shortcuts_btn = QPushButton("?")
        self._shortcuts_btn.setObjectName("iconBtn")
        self._shortcuts_btn.setCursor(Qt.PointingHandCursor)
        self._shortcuts_btn.setFixedSize(30, 30)
        self._shortcuts_btn.setToolTip("Keyboard shortcuts (F1)")
        self._shortcuts_btn.setFont(QFont("Segoe UI", 12, QFont.Bold))
        self._shortcuts_btn.clicked.connect(self._open_shortcuts)
        head_row.addWidget(self._shortcuts_btn)

        self._settings_btn = QPushButton()
        self._settings_btn.setObjectName("iconBtn")
        self._settings_btn.setCursor(Qt.PointingHandCursor)
        self._settings_btn.setFixedSize(30, 30)
        self._settings_btn.setIconSize(QSize(16, 16))
        self._settings_btn.setToolTip("Settings \u2014 theme, player and paths (Ctrl+,)")
        self._settings_btn.clicked.connect(self._open_settings_dialog)
        head_row.addWidget(self._settings_btn)
        top_lay.addLayout(head_row)
        root.addWidget(top)

        # ── Splitter ──
        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(1)
        splitter.setChildrenCollapsible(False)

        # ── Left panel (participants + sync health) ──
        left = QFrame()
        left.setObjectName("usersPanel")
        self._users_panel = left
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(14, 12, 14, 14)
        left_lay.setSpacing(10)

        users_header = QHBoxLayout()
        users_header.setSpacing(8)
        users_lbl = QLabel("Participants")
        users_lbl.setObjectName("sectionLabel")
        users_header.addWidget(users_lbl)
        users_header.addStretch()
        self.status_label = QLabel("0/0 ready")
        self.status_label.setStyleSheet(
            f"color: {styles.GREEN}; font-size: 12px; font-weight: 600;"
        )
        users_header.addWidget(self.status_label)
        left_lay.addLayout(users_header)

        self._ready_all_btn = QPushButton("Ready All")
        self._ready_all_btn.setObjectName("accentBtn")
        self._ready_all_btn.setProperty("compactAction", True)
        self._ready_all_btn.setCursor(Qt.PointingHandCursor)
        self._ready_all_btn.setFixedHeight(30)
        self._ready_all_btn.setToolTip("Toggle Ready for every participant")
        self._ready_all_btn.clicked.connect(self._toggle_ready_all)
        self._ready_all_btn.setVisible(self._is_host)
        left_lay.addWidget(self._ready_all_btn)

        self.user_list = QListWidget()
        self.user_list.setAcceptDrops(False)
        self.user_list.setItemDelegate(_UserItemDelegate(self.user_list))
        self.user_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.user_list.customContextMenuRequested.connect(self._user_context_menu)
        self.user_list.setMinimumWidth(190 if self._compact else 230)
        self.user_list.setMouseTracking(True)
        left_lay.addWidget(self.user_list, stretch=1)

        self._health_panel = SyncHealthPanel()
        left_lay.addWidget(self._health_panel)
        splitter.addWidget(left)

        # ── Right panel (chat / activity) ──
        right = QFrame()
        right.setObjectName("chatPanel")
        self._chat_panel = right
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(14, 12, 14, 14)
        right_lay.setSpacing(10)

        chat_header = QHBoxLayout()
        chat_header.setSpacing(6)

        self._chat_tab_btn = QPushButton("Chat")
        self._chat_tab_btn.setObjectName("tabBtnActive")
        self._chat_tab_btn.setCursor(Qt.PointingHandCursor)
        self._chat_tab_btn.setToolTip("Room chat (Ctrl+1)")
        self._chat_tab_btn.clicked.connect(lambda: self._set_right_tab(0))
        chat_header.addWidget(self._chat_tab_btn)

        self._activity_tab_btn = QPushButton("Activity")
        self._activity_tab_btn.setObjectName("tabBtn")
        self._activity_tab_btn.setCursor(Qt.PointingHandCursor)
        self._activity_tab_btn.setToolTip("Session activity feed (Ctrl+2)")
        self._activity_tab_btn.clicked.connect(lambda: self._set_right_tab(1))
        chat_header.addWidget(self._activity_tab_btn)
        chat_header.addStretch()

        # Host-only buttons (always created but visibility controlled by _is_host)
        self._mute_btn = QPushButton("Mute All")
        self._mute_btn.setObjectName("accentBtn")
        self._mute_btn.setProperty("compactAction", True)
        self._mute_btn.setCursor(Qt.PointingHandCursor)
        self._mute_btn.setFixedHeight(28)
        self._mute_btn.setFixedWidth(110)
        self._mute_btn.clicked.connect(self._toggle_mute_chat)
        self._mute_btn.setVisible(self._is_host)
        chat_header.addWidget(self._mute_btn)
        right_lay.addLayout(chat_header)

        self.chat_box = QTextEdit()
        self.chat_box.setObjectName("chatBox")
        self.chat_box.setReadOnly(True)
        self.chat_box.setAcceptDrops(False)
        self.chat_box.setFont(QFont("Consolas", 10))
        right_lay.addWidget(self.chat_box, stretch=1)

        self.activity_box = QTextEdit()
        self.activity_box.setObjectName("activityBox")
        self.activity_box.setReadOnly(True)
        self.activity_box.setAcceptDrops(False)
        self.activity_box.setFont(QFont("Segoe UI", 10))
        self.activity_box.setVisible(False)
        right_lay.addWidget(self.activity_box, stretch=1)

        self._chat_input_bar = QWidget()
        self._chat_input_bar.setObjectName("shareBar")
        self._chat_input_bar.setStyleSheet(
            "QWidget#shareBar { background: transparent; border: none; }"
        )
        input_row = QHBoxLayout(self._chat_input_bar)
        input_row.setContentsMargins(0, 0, 0, 0)
        input_row.setSpacing(8)
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Type a message\u2026")
        self.chat_input.setAcceptDrops(False)
        self.chat_input.returnPressed.connect(self._send_chat)
        input_row.addWidget(self.chat_input, stretch=1)

        btn_send = QPushButton("Send")
        btn_send.setObjectName("accentBtn")
        btn_send.setCursor(Qt.PointingHandCursor)
        btn_send.clicked.connect(self._send_chat)
        btn_send.setFixedWidth(72)
        input_row.addWidget(btn_send)
        right_lay.addWidget(self._chat_input_bar)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([330, 770])

        root.addWidget(splitter, stretch=1)

        # ── Bottom bar ──
        bottom = QFrame()
        bottom.setObjectName("bottomBar")
        bot = QHBoxLayout(bottom)
        bot.setContentsMargins(20, 10, 20, 10)
        bot.setSpacing(12)

        self.file_label = QLabel("No file loaded")
        self.file_label.setObjectName("infoLabel")
        self.file_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        bot.addWidget(self.file_label)

        self._drop_hint = QLabel("Drop a file anywhere to load")
        self._drop_hint.setObjectName("tinyLabel")
        self._drop_hint.setVisible(not self._compact)
        bot.addWidget(self._drop_hint)

        btn_load = QPushButton("Load File")
        btn_load.setObjectName("plainBtn")
        btn_load.setCursor(Qt.PointingHandCursor)
        btn_load.setToolTip("Load a media file (Ctrl+L)")
        btn_load.clicked.connect(self._load_file)
        bot.addWidget(btn_load)

        self.btn_ready = QPushButton("Ready")
        self.btn_ready.setObjectName("readyBtn")
        self.btn_ready.setCursor(Qt.PointingHandCursor)
        self.btn_ready.setMinimumWidth(130)
        self.btn_ready.clicked.connect(self._toggle_ready)
        bot.addWidget(self.btn_ready)

        root.addWidget(bottom)

        # ── Drag & drop overlay ──
        self._drop_overlay = QFrame(self)
        self._drop_overlay.setObjectName("dropOverlay")
        self._drop_overlay.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        drop_lay = QVBoxLayout(self._drop_overlay)
        drop_lay.setAlignment(Qt.AlignCenter)
        drop_lay.setSpacing(6)
        self._drop_icon = QLabel("\u21E9")
        self._drop_icon.setFont(QFont("Segoe UI", 34, QFont.Bold))
        self._drop_icon.setAlignment(Qt.AlignCenter)
        self._drop_icon.setStyleSheet(f"color: {styles.ACCENT};")
        drop_lay.addWidget(self._drop_icon)
        self._drop_title = QLabel("Drop to load media")
        self._drop_title.setFont(QFont("Segoe UI", 16, QFont.Bold))
        self._drop_title.setAlignment(Qt.AlignCenter)
        self._drop_title.setStyleSheet(f"color: {styles.TEXT};")
        drop_lay.addWidget(self._drop_title)
        drop_sub = QLabel("Release anywhere in this window")
        drop_sub.setObjectName("mutedLabel")
        drop_sub.setAlignment(Qt.AlignCenter)
        drop_lay.addWidget(drop_sub)
        self._drop_overlay.setVisible(False)

        self._toast_manager = ToastManager(self)
        self.setAcceptDrops(True)

    # ══════════════════════════════════════════════════════
    #  SIGNAL WIRING
    # ══════════════════════════════════════════════════════

    def _wire_signals(self):
        c = self._client
        c.connected.connect(self._on_connected)
        c.disconnected.connect(self._on_disconnected)
        c.error_received.connect(self._on_error)
        c.welcome_received.connect(self._on_welcome)
        c.user_joined.connect(self._on_user_joined)
        c.user_left.connect(self._on_user_left)
        c.sync_received.connect(self._on_sync)
        c.chat_received.connect(self._on_chat_received)
        c.user_updated.connect(self._on_user_updated)
        c.kicked.connect(self._on_kicked)
        c.permission_updated.connect(self._on_permission_updated)
        c.chat_muted_changed.connect(self._on_chat_muted_changed)
        c.all_ready.connect(self._on_all_ready)
        c.host_transferred.connect(self._on_host_transferred)
        if hasattr(c, "latency_updated"):
            c.latency_updated.connect(self._on_latency_updated)

        self._wire_player()
        self._gif_ready.connect(self._on_gif_downloaded)
        self._wire_room_shortcuts()

    def _wire_player(self):
        """Connect the active player controller's signals to room slots."""
        v = self._vlc
        v.state_changed.connect(self._on_vlc_state)
        v.file_changed.connect(self._on_vlc_file_changed)
        v.vlc_closed.connect(self._on_vlc_closed)
        v.vlc_ready.connect(self._on_vlc_ready)

    @staticmethod
    def _read_player_prefs() -> tuple:
        """Read persisted player choice and paths (local-only, no server I/O)."""
        try:
            s = QSettings(get_settings_path(), QSettings.IniFormat)
            choice = str(s.value("player", "vlc") or "vlc").lower()
            return (
                "mpv" if choice == "mpv" else "vlc",
                str(s.value("vlc_path", "") or "").strip(),
                str(s.value("mpv_path", "") or "").strip(),
            )
        except Exception:
            return ("vlc", "", "")

    # ══════════════════════════════════════════════════════
    #  MODERN UI HELPERS (local only)
    # ══════════════════════════════════════════════════════

    def _wire_room_shortcuts(self):
        def bind(seq, slot):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.WindowShortcut)
            sc.activated.connect(slot)
            return sc

        self._shortcut_refs = [
            bind("F1", self._open_shortcuts),
            bind("Ctrl+I", self._open_invite_dialog),
            bind("Ctrl+L", self._load_file),
            bind("Ctrl+R", self._toggle_ready),
            bind("Ctrl+1", lambda: self._set_right_tab(0)),
            bind("Ctrl+2", lambda: self._set_right_tab(1)),
            bind("Ctrl+,", self._open_settings_dialog),
        ]

    def _open_settings_dialog(self):
        """Open the room-side settings dialog (theme, accent, player, paths)."""
        try:
            dlg = RoomSettingsDialog(self)
            self._settings_dialog = dlg
            dlg.exec()
            saved = bool(getattr(dlg, "_saved", False))
            self._refresh_icon()
            self.refresh_theme()
            if saved:
                switched = self._apply_player_settings(
                    getattr(dlg, "_player_choice", "vlc"),
                    dlg.vlc_edit.text().strip(),
                    dlg.mpv_edit.text().strip(),
                )
                if switched:
                    self._toast(
                        f"Player switched to {self._player_name}.", "success", 1700
                    )
                else:
                    self._toast("Settings saved.", "success", 1500)
        except Exception as exc:
            log.debug("Room settings dialog failed: %s", exc)

    def _apply_player_settings(self, choice: str, vlc_path: str, mpv_path: str) -> bool:
        """Install the player selected in Room Settings for this room.

        Local-only (no server traffic). Replaces the current controller when the
        player choice or the active player's executable path changed. If a file
        was already playing, the new player is launched with that same file and
        re-synced through the normal ready/pending-file flow.
        """
        new_choice = "mpv" if str(choice).lower() == "mpv" else "vlc"
        new_prefs = (new_choice, (vlc_path or "").strip(), (mpv_path or "").strip())
        old_prefs = getattr(self, "_player_prefs", None) or ("vlc", "", "")
        if new_prefs == old_prefs:
            return False
        self._player_prefs = new_prefs

        old_player = self._vlc
        old_choice = "mpv" if isinstance(old_player, MPVController) else "vlc"
        if new_choice == old_choice:
            # Only the inactive player's path changed — nothing to swap now.
            idx = 2 if new_choice == "mpv" else 1
            if new_prefs[idx] == old_prefs[idx]:
                return False

        # Remember a playing file so the replacement player can resume it.
        pending_path = ""
        if getattr(old_player, "connected", False) and self._file_loaded:
            pending_path = str(getattr(old_player, "file_path", "") or "")

        # Detach and stop the previous controller quietly (not a user close).
        for sig_name, slot in (
            ("state_changed", self._on_vlc_state),
            ("file_changed", self._on_vlc_file_changed),
            ("vlc_closed", self._on_vlc_closed),
            ("vlc_ready", self._on_vlc_ready),
        ):
            try:
                getattr(old_player, sig_name).disconnect(slot)
            except Exception:
                pass
        try:
            old_player.close()
        except Exception:
            pass
        try:
            old_player.deleteLater()
        except Exception:
            pass

        if new_choice == "mpv":
            player = MPVController(mpv_path=new_prefs[2] or None)
        else:
            player = VLCController(vlc_path=new_prefs[1] or None)
        self._vlc = player
        self._wire_player()

        if pending_path and os.path.isfile(pending_path):
            self._file_loaded = False
            self._is_ready = False
            self._all_ready = False
            self._server_playing = False
            self._cancel_scheduled_play()
            self._reset_player_rate()
            self._refresh_ready_btn()
            ok = player.launch(file_path=pending_path)
            if ok:
                self._pending_file = pending_path
                self._refresh_file_label()
            else:
                self._pending_file = None
                self._sys_msg(
                    f"Failed to launch {self._player_name}. Check Settings.", styles.RED
                )
                self._log_activity(
                    f"Failed to launch {self._player_name}", "error", toast=True
                )
        else:
            self._pending_file = None
            self._refresh_file_label()
        self._refresh_osd_state()
        return True

    def _refresh_icon(self):
        if hasattr(self, "_settings_btn"):
            self._settings_btn.setIcon(make_icon("settings", 16, styles.TEXT_DIM))

    def _shortcuts_list(self):
        return [
            ("Ctrl + I", "Open the invite sheet (token, password, QR code)"),
            ("Ctrl + L", "Load a media file"),
            ("Ctrl + R", "Toggle Ready"),
            ("Ctrl + 1 / 2", "Switch between Chat and Activity"),
            ("Ctrl + ,", "Open Room Settings (theme, player, paths)"),
            ("F1", "Show this keyboard shortcuts sheet"),
            ("Ctrl + K", "Open the command palette (main window)"),
            ("Esc", "Close dialogs and overlays"),
        ]

    def _open_shortcuts(self):
        try:
            ShortcutsOverlay(self, self._shortcuts_list(), "Room Shortcuts").exec()
        except Exception as exc:
            log.debug("Room shortcuts overlay failed: %s", exc)

    def _open_invite_dialog(self):
        show_token = bool(self._public_url) and (self._is_host or self._share_info)
        if not show_token:
            self._toast("No invite token to share.", "info", 1600)
            return
        try:
            dlg = InviteDialog(
                self,
                token=self._public_url,
                password=self._password if (self._is_host or self._share_info) else "",
                room_name=self._room_name,
                share_info=self._share_info,
            )
            self._invite_dialog = dlg
            dlg.exec()
        except Exception as exc:
            log.debug("Invite dialog failed: %s", exc)

    def _set_invite_visible(self, visible: bool):
        btn = getattr(self, "_invite_btn", None)
        if btn is not None:
            btn.setVisible(bool(visible))

    def _toast(self, message: str, kind: str = "info",
               duration: int = 2200, title: str | None = None):
        if kind == "warn":
            kind = "warning"
        try:
            if self._toast_manager is not None:
                return self._toast_manager.show(message, kind, duration, title)
        except Exception:
            pass
        return None

    _ACTIVITY_STOPWORDS = frozenset({
        "the", "a", "an", "is", "are", "was", "were", "to", "of", "for",
        "as", "by", "be", "in", "on", "at", "and", "or", "it", "their",
        "them", "they", "this", "that", "with", "has", "have", "had",
        "now", "new", "your", "my", "me", "we", "our", "from", "into",
        "then", "than", "but", "so", "if", "else", "will", "can", "just",
        "got", "up", "out", "everyone", "not", "no", "longer",
        "never", "without",
    })
    _ACTIVITY_NEG_RE = re.compile(r"\b(?:not|no longer|never|without)\b")
    _ACTIVITY_JOIN_RE = re.compile(r"\b(?:join|joined|joins)\b")
    _ACTIVITY_LEAVE_RE = re.compile(r"\b(?:left|leave|leaves)\b")
    _ACTIVITY_YOU_RE = re.compile(r"\byou(?:'re|'ve|'ll|'d|r)?\b|\byour\b")
    _ACTIVITY_TOKEN_RE = re.compile(r"[a-z0-9]+")

    def _activity_normalize(self, text: str) -> str:
        low = (text or "").lower()
        me = (getattr(self, "_username", "") or "").lower()
        if me:
            low = self._ACTIVITY_YOU_RE.sub(me, low)
        return low

    def _activity_tokens(self, text: str) -> set:
        return {
            tok for tok in self._ACTIVITY_TOKEN_RE.findall(self._activity_normalize(text))
            if len(tok) > 1 and tok not in self._ACTIVITY_STOPWORDS
        }

    _ACTIVITY_SHARED_LOCAL_PREFIXES = (
        "playback ", "all users ", "seeked ", "chat was ", "host ",
    )

    def _activity_actors(self, text: str, source: str = "system") -> set:
        """Known room usernames explicitly mentioned in *text*.

        Local events without an explicit username are attributed to this
        client unless they describe shared playback/room state.
        """
        norm = self._activity_normalize(text)
        words = set(self._ACTIVITY_TOKEN_RE.findall(norm))
        known = {str(u).lower() for u in getattr(self, "_users", {})}
        me = str(getattr(self, "_username", "") or "").lower()
        host = str(getattr(self, "_host_username", "") or "").lower()
        for name in (me, host):
            if name:
                known.add(name)
        actors = words & known
        if (not actors and source == "local" and me
                and not norm.lstrip().startswith(self._ACTIVITY_SHARED_LOCAL_PREFIXES)):
            actors = {me}
        return actors

    @staticmethod
    def _activity_is_negated(text: str) -> bool:
        return bool(RoomWindow._ACTIVITY_NEG_RE.search((text or "").lower()))

    def _activity_matches(self, a: str, b: str, a_source: str = "system",
                          b_source: str = "local") -> bool:
        """True when two activity lines describe the same event."""
        if self._activity_is_negated(a) != self._activity_is_negated(b):
            return False
        la, lb = (a or "").lower(), (b or "").lower()
        if ((self._ACTIVITY_JOIN_RE.search(la) and self._ACTIVITY_LEAVE_RE.search(lb))
                or (self._ACTIVITY_LEAVE_RE.search(la) and self._ACTIVITY_JOIN_RE.search(lb))):
            return False
        aa = self._activity_actors(a, a_source)
        ab = self._activity_actors(b, b_source)
        if aa and ab and not (aa & ab):
            return False
        ta, tb = self._activity_tokens(a), self._activity_tokens(b)
        if not ta or not tb:
            return False
        return len(ta & tb) >= 2

    def _log_activity(self, text: str, kind: str = "info", *,
                      toast: bool = False, toast_kind: str | None = None,
                      duration: int = 2000, title: str | None = None,
                      source: str = "local"):
        """Append a local-only entry to the activity feed (never sent).

        *source* is "local" for events produced by this client's state
        handlers and "system" for server "System" chat broadcasts.  When both
        report the same event within a few seconds, only one line is kept
        (local wording wins).
        """
        if not text:
            return
        kind = (kind or "info").lower()
        source = "system" if source == "system" else "local"
        now = time.monotonic()
        if (
            text == self._last_activity_text
            and (now - self._last_activity_ts) < 1.2
        ):
            if toast:
                self._toast(text, toast_kind or kind, duration, title)
            return

        # Cross-source duplicate suppression (server System vs local events).
        other_source = "local" if source == "system" else "system"
        matched = []
        for i in range(len(self._activity_entries) - 1, -1, -1):
            try:
                if now - self._activity_mono[i] > 3.0:
                    break
            except IndexError:
                break
            if self._activity_sources[i] != other_source:
                continue
            if self._activity_matches(
                text, self._activity_entries[i][1],
                source, self._activity_sources[i],
            ):
                matched.append(i)
        if matched:
            if source == "system":
                if toast:
                    self._toast(text, toast_kind or kind, duration, title)
                return
            for i in matched:
                try:
                    self._activity_entries.pop(i)
                    self._activity_sources.pop(i)
                    self._activity_mono.pop(i)
                except IndexError:
                    pass
            try:
                self._render_activity_feed()
            except Exception:
                pass

        self._last_activity_text = text
        self._last_activity_ts = now
        ts = datetime.now().strftime("%H:%M")
        self._activity_entries.append((ts, text, kind))
        self._activity_sources.append(source)
        self._activity_mono.append(now)
        if len(self._activity_entries) > 200:
            self._activity_entries = self._activity_entries[-200:]
            self._activity_sources = self._activity_sources[-200:]
            self._activity_mono = self._activity_mono[-200:]
        try:
            self.activity_box.append(self._activity_html(ts, text, kind))
            self.activity_box.moveCursor(QTextCursor.End)
        except RuntimeError:
            pass
        if toast:
            self._toast(
                text, toast_kind or kind, duration, title,
            )

    @staticmethod
    def _activity_color(kind: str) -> str:
        return {
            "info": styles.ACCENT,
            "success": styles.GREEN,
            "warning": styles.YELLOW,
            "warn": styles.YELLOW,
            "error": styles.RED,
            "file": styles.CYAN,
        }.get(kind, styles.ACCENT)

    def _activity_html(self, ts: str, text: str, kind: str) -> str:
        color = self._activity_color(kind)
        dot = "\u25CF"
        msg = html.escape(text)
        return (
            f'<div style="margin-bottom:4px;">'
            f'<span style="color:{styles.TEXT_MUTED};">[{ts}]</span> '
            f'<span style="color:{color};">{dot}</span> '
            f'<span style="color:{styles.TEXT};">{msg}</span>'
            f'</div>'
        )

    def _render_activity_feed(self):
        box = getattr(self, "activity_box", None)
        if box is None:
            return
        try:
            box.clear()
            for ts, text, kind in self._activity_entries:
                box.append(self._activity_html(ts, text, kind))
            box.moveCursor(QTextCursor.End)
        except RuntimeError:
            pass

    def _set_right_tab(self, index: int):
        index = 0 if index == 0 else 1
        self._right_tab = index
        try:
            self.chat_box.setVisible(index == 0)
            self._chat_input_bar.setVisible(index == 0)
            self.activity_box.setVisible(index == 1)
            for btn, active in (
                (self._chat_tab_btn, index == 0),
                (self._activity_tab_btn, index == 1),
            ):
                btn.setObjectName("tabBtnActive" if active else "tabBtn")
                btn.style().unpolish(btn)
                btn.style().polish(btn)
            if index == 1:
                self.activity_box.moveCursor(QTextCursor.End)
        except RuntimeError:
            pass

    def _refresh_host_pill(self):
        pill = getattr(self, "_host_pill", None)
        if pill is None:
            return
        pill.setText("\u2605 HOST" if self._is_host else "GUEST")
        pill.setObjectName("hostPill" if self._is_host else "guestPill")
        pill.style().unpolish(pill)
        pill.style().polish(pill)

    def _set_connection_pill(self, connected: bool):
        pill = getattr(self, "_conn_pill", None)
        if pill is None:
            return
        pill.setText("\u25CF Connected" if connected else "\u25CF Offline")
        pill.setObjectName("onlinePill" if connected else "offlinePill")
        pill.style().unpolish(pill)
        pill.style().polish(pill)

    def _client_connected(self) -> bool:
        fn = getattr(self._client, "is_connected", None)
        try:
            if callable(fn):
                return bool(fn())
            if isinstance(fn, bool):
                return fn
        except Exception:
            pass
        return False

    def _refresh_health_panel(self, snap: dict | None = None, drift=None):
        panel = getattr(self, "_health_panel", None)
        if panel is None:
            return
        if snap is None:
            snap_fn = getattr(self._client, "telemetry_snapshot", None)
            try:
                snap = snap_fn() if callable(snap_fn) else {}
            except Exception:
                snap = {}
        if not isinstance(snap, dict):
            snap = {}
        if drift is None and self._vlc.connected and self._file_loaded and self._is_v2_timeline():
            try:
                drift = self._vlc.position - self._timeline_target_ms()
            except Exception:
                drift = None
        try:
            panel.set_metrics(
                drift=drift,
                rtt=float(snap.get("rtt_ms", 0.0) or 0.0),
                offset=float(snap.get("clock_offset_ms", 0.0) or 0.0),
                live_rtt=snap.get("sample_rtt_ms"),
                live_offset=snap.get("sample_clock_offset_ms"),
                seq=int(self._timeline_seq or 0),
                paused=bool(self._timeline_paused),
                proto=int(snap.get("proto", 2 if self._is_v2_timeline() else 1) or 1),
                connected=self._client_connected(),
            )
        except Exception:
            pass

    def set_compact_mode(self, enabled: bool):
        self._compact = bool(enabled)
        self.setProperty("compact", self._compact)
        self.setStyleSheet(styles.get_style())
        try:
            self.user_list.setMinimumWidth(190 if self._compact else 230)
            if hasattr(self, "_drop_hint"):
                self._drop_hint.setVisible(not self._compact)
        except RuntimeError:
            pass
        self._set_right_tab(getattr(self, "_right_tab", 0))
        self._refresh_host_pill()
        self._refresh_ready_btn()
        self._update_ready_all_btn()
        self._refresh_all_activity_ui()

    def _refresh_all_activity_ui(self):
        self._render_activity_feed()

    # ── Drag & drop media loading ─────────────────────────

    def _show_drop_overlay(self):
        ov = getattr(self, "_drop_overlay", None)
        if ov is None:
            return
        self._position_drop_overlay()
        ov.setVisible(True)
        ov.raise_()

    def _hide_drop_overlay(self):
        ov = getattr(self, "_drop_overlay", None)
        if ov is not None:
            ov.setVisible(False)

    def _position_drop_overlay(self):
        ov = getattr(self, "_drop_overlay", None)
        if ov is None:
            return
        ov.setGeometry(self.rect().adjusted(18, 78, -18, -70))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_drop_overlay()

    @staticmethod
    def _first_local_drop(mime) -> str:
        try:
            if mime is None or not mime.hasUrls():
                return ""
            for url in mime.urls():
                if url.isLocalFile():
                    path = url.toLocalFile()
                    if path:
                        return path
        except Exception:
            pass
        return ""

    def dragEnterEvent(self, event):
        if self._first_local_drop(event.mimeData()):
            event.acceptProposedAction()
            self._show_drop_overlay()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._first_local_drop(event.mimeData()):
            event.acceptProposedAction()
            if not self._drop_overlay.isVisible():
                self._show_drop_overlay()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._hide_drop_overlay()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._hide_drop_overlay()
        path = self._first_local_drop(event.mimeData())
        if not path:
            event.ignore()
            return
        event.acceptProposedAction()
        self._load_dropped_path(path)

    def _load_dropped_path(self, path: str):
        if not path or not os.path.isfile(path):
            self._sys_msg("Dropped file was not found.", styles.RED)
            self._log_activity("Dropped file was not found", "error", toast=True)
            return
        name = os.path.basename(path)
        if not self._vlc.connected:
            ok = self._vlc.launch(file_path=path)
            if not ok:
                self._sys_msg(
                    f"Failed to launch {self._player_name}. Check Settings.", styles.RED
                )
                self._log_activity(f"Failed to launch {self._player_name}", "error", toast=True)
                return
            self._pending_file = path
            self._log_activity(f"Launching {self._player_name} with {name}", "file", toast=True)
            return
        self._log_activity(f"Dropped file: {name}", "file")
        self._do_load_file(path)

    # ══════════════════════════════════════════════════════
    #  PLAYER HANDLERS
    # ══════════════════════════════════════════════════════

    @property
    def _player_name(self) -> str:
        """Return 'VLC' or 'MPV' depending on controller type."""
        return "MPV" if isinstance(self._vlc, MPVController) else "VLC"

    def _on_vlc_ready(self):
        self._sys_msg(f"{self._player_name} is ready.", styles.GREEN)
        self._log_activity(f"{self._player_name} is ready", "info")
        pending = getattr(self, "_pending_file", None)
        if pending:
            self._pending_file = None
            self._file_loaded = True
            self._is_ready = False
            self._all_ready = False
            self._reset_player_rate()
            self._cancel_scheduled_play()
            self._refresh_ready_btn()

            name = os.path.basename(pending)
            size = os.path.getsize(pending) if os.path.isfile(pending) else 0
            self._client.send_file_info(name, size, 0.0)
            self._client.send_ready(False)
            self._refresh_file_label()
            self._sys_msg(f"Loaded: {name}")
            self._local_store.add_recent_file(pending)
            self._log_activity(f"Loaded file: {name}", "file", toast=True, duration=2200)
            self._refresh_osd_state()

    def _on_vlc_closed(self):
        self._sys_msg(f"{self._player_name} was closed.", styles.RED)
        self._log_activity(f"{self._player_name} was closed", "error", toast=True)
        self._file_loaded = False
        self._is_ready = False
        self._all_ready = False
        self._server_playing = False
        self._cancel_scheduled_play()
        self._reset_player_rate()
        self._refresh_ready_btn()
        self._client.send_file_info("", 0, 0.0)
        self._client.send_ready(False)
        self._refresh_file_label()

    # ── Protocol / timeline helpers ───────────────────────

    def _supports(self, capability: str) -> bool:
        fn = getattr(self._client, "supports", None)
        try:
            return bool(fn(capability)) if callable(fn) else False
        except Exception:
            return False

    def _is_v2_timeline(self) -> bool:
        return self._supports("sched")

    def _now_server_ms(self) -> float:
        fn = getattr(self._client, "server_now_ms", None)
        try:
            if callable(fn):
                return float(fn())
        except Exception:
            pass
        return time.time() * 1000.0

    def _timeline_target_ms(self, now_ms: float = None) -> float:
        """Expected authoritative playback position (seconds) at *now_ms*."""
        if now_ms is None:
            now_ms = self._now_server_ms()
        if self._timeline_paused:
            return max(0.0, self._timeline_position)
        elapsed = max(0.0, (now_ms - self._timeline_server_ts_ms) / 1000.0)
        return max(0.0, self._timeline_position + elapsed)

    def _hold_syncing(self, ms: int):
        self._sync_gen = getattr(self, "_sync_gen", 0) + 1
        gen = self._sync_gen
        self._syncing = True
        QTimer.singleShot(max(0, int(ms)), lambda: self._clear_syncing_gen(gen))

    def _clear_syncing_gen(self, gen: int):
        if gen == self._sync_gen:
            self._syncing = False

    def _reset_player_rate(self):
        if abs(getattr(self, "_rate_applied", 1.0) - 1.0) > 0.001:
            setter = getattr(self._vlc, "set_rate", None)
            if callable(setter):
                try:
                    setter(1.0)
                except Exception:
                    pass
        self._rate_applied = 1.0

    def _users_all_ready(self) -> bool:
        return (not self._users) or all(
            bool(u.get("is_ready")) for u in self._users.values()
        )

    def _enforce_local_pause(self):
        """Authoritative local pause: cancel any scheduled/verified play and
        force the player paused immediately."""
        self._cancel_scheduled_play()
        self._reset_player_rate()
        self._server_playing = False
        if self._vlc.connected and self._file_loaded:
            # Always issue the pause request: this also invalidates any
            # pending seek verification that could later resume playback.
            self._vlc.set_paused(True)

    def _cancel_scheduled_play(self):
        self._play_generation = getattr(self, "_play_generation", 0) + 1
        try:
            self._play_timer.stop()
        except Exception:
            pass
        self._scheduled_play_active = False

    def _on_vlc_state(self, paused: bool, position: float):
        if self._file_loaded:
            self._refresh_file_label()
        # SAFETY: Always enforce pause whenever the room should not be
        # playing (nobody ready yet, or authoritative timeline is paused),
        # regardless of local syncing windows or stale seek timers.
        if self._is_v2_timeline():
            should_pause = (
                self._timeline_paused
                or not self._server_playing
                or not self._users_all_ready()
            )
        else:
            should_pause = not self._all_ready
        if not paused and should_pause:
            self._vlc.set_paused(True)
            self._hold_syncing(1500)
            self._client.send_state(position, False)
            self._refresh_osd_state()
            return
        if self._syncing:
            # If position differs significantly from the last sync while
            # syncing, assume a manual seek — clear syncing and propagate.
            if abs(position - self._last_sync_position) > 5.0:
                self._syncing = False
            else:
                return
        if self._is_v2_timeline():
            now_ms = self._now_server_ms()
            if not self._timeline_paused:
                # Scheduled lead: player is intentionally paused while the
                # timeline is already "playing".
                if paused and self._timeline_play_at_ms and now_ms < self._timeline_play_at_ms + 300:
                    return
                if not paused:
                    expected = self._timeline_target_ms(now_ms)
                    if abs(position - expected) <= 2.0:
                        # Normal progress — no extra non-heartbeat state needed.
                        return
            else:
                if paused and abs(position - self._timeline_position) <= 2.0:
                    return  # echo of a server-directed pause/seek
        self._client.send_state(position, paused)

    def _on_vlc_file_changed(self, name: str, size: int, duration: float):
        if self._file_loaded and name == os.path.basename(self._vlc.file_path):
            return
        self._file_loaded = True
        self._is_ready = False
        self._all_ready = False
        self._server_playing = False
        self._cancel_scheduled_play()
        self._reset_player_rate()
        self._refresh_ready_btn()
        self._client.send_ready(False)
        self._client.send_file_info(name, size, duration)
        self._refresh_file_label()
        self._sys_msg(f"File changed to: {name}")
        self._log_activity(f"File changed to: {name}", "file")
        self._vlc.set_paused(True)
        self._refresh_osd_state()

    # ══════════════════════════════════════════════════════
    #  CLIENT HANDLERS
    # ══════════════════════════════════════════════════════

    def _on_connected(self):
        self._sys_msg("Connected to server.", styles.GREEN)
        self._set_connection_pill(True)
        self._log_activity("Connected to server", "success")
        self._sync_timer.start()
        self._file_label_timer.start()
        self._drift_timer.start()
        self._update_telemetry_tooltip()

    def _on_disconnected(self):
        fading = bool(getattr(self, "_fading_out", False))
        self._sys_msg("Disconnected from server.", styles.RED)
        if not fading:
            self._session_disconnects += 1
            self._set_connection_pill(False)
            self._log_activity("Disconnected from server", "error", toast=True, toast_kind="error")
        self._sync_timer.stop()
        self._file_label_timer.stop()
        self._drift_timer.stop()
        self._server_playing = False
        self._cancel_scheduled_play()
        self._reset_player_rate()
        if self._vlc.connected:
            self._vlc.set_paused(True)
            self._vlc.show_osd("Disconnected from server", 7.0)

    def _on_latency_updated(self, rtt_ms: int, offset_ms: float):
        self._update_telemetry_tooltip()
        if self._telemetry_enabled:
            log.debug("SYNCWATCH_TELEMETRY clock rtt=%sms offset=%.1fms", rtt_ms, offset_ms)

    def _update_telemetry_tooltip(self):
        """Refresh local-only diagnostics tooltip (never sent to the server)."""
        snap_fn = getattr(self._client, "telemetry_snapshot", None)
        try:
            snap = snap_fn() if callable(snap_fn) else {}
        except Exception:
            snap = {}
        if not isinstance(snap, dict):
            snap = {}
        drift = None
        if self._vlc.connected and self._file_loaded and self._is_v2_timeline():
            try:
                drift = self._vlc.position - self._timeline_target_ms()
            except Exception:
                drift = None
        lines = [
            "SyncWatch diagnostics (local only)",
            f"Protocol: v{snap.get('proto', 1)}  caps: {','.join(snap.get('caps', [])) or '-'}",
            f"Clock RTT: best {snap.get('rtt_ms', 0)} ms / last {snap.get('sample_rtt_ms', 0)} ms  "
            f"offset: best {snap.get('clock_offset_ms', 0)} ms / last {snap.get('sample_clock_offset_ms', 0)} ms",
            f"Sync seq: {self._timeline_seq}  state: {'paused' if self._timeline_paused else 'playing'}",
            f"Drift: {drift:+.2f} s  rate: {self._rate_applied:.3f}" if drift is not None else "Drift: --",
            f"Messages in/out: {snap.get('messages_in', 0)}/{snap.get('messages_out', 0)}  "
            f"batches: {snap.get('batches_in', 0)}/{snap.get('batches_out', 0)}",
        ]
        tip = "\n".join(lines)
        for widget_name in ("status_label", "file_label"):
            widget = getattr(self, widget_name, None)
            if widget is not None:
                try:
                    widget.setToolTip(tip)
                except Exception:
                    pass
        if getattr(self, "_health_panel", None) is not None:
            try:
                self._refresh_health_panel(snap, drift)
            except Exception:
                pass

    def _on_error(self, msg: str):
        self._sys_msg(f"Error: {msg}", styles.RED)
        self._log_activity(f"Error: {msg}", "error", toast=True)

    def _on_welcome(self, data: dict):
        self._room_name = data.get("room", self._room_name)
        host_from_welcome = data.get("host", "")
        self._host_username = host_from_welcome
        self._host_file_name = data.get("host_file_name", "")
        self._host_file_size = data.get("host_file_size", 0)

        # Update share_info from server for non-host users
        if not self._is_host:
            self._share_info = data.get("share_info", True)
            self._features_enabled = data.get("features_enabled", False)

        # If welcome says we are the host (e.g. from server mode), update our status
        if host_from_welcome and host_from_welcome == self._username and not self._is_host:
            self._is_host = True
            self._host_username = self._username
            self._update_host_buttons_visibility()

        # Update chat muted state
        self._chat_muted = data.get("chat_muted", False)
        self._update_chat_muted_ui()

        for name, udict in data.get("users", {}).items():
            self._users[name] = udict
        self._session_max_users = max(self._session_max_users, len(self._users))
        self._all_ready = bool(self._users) and all(
            u.get("is_ready") for u in self._users.values()
        )

        self.setWindowTitle(" ")
        self._room_lbl.setText(self._room_name)
        self._refresh_host_pill()
        self._refresh_user_list()
        self._sys_msg(f'Joined room "{self._room_name}" as {self._username}.', styles.GREEN)
        self._log_activity(
            f'Joined room "{self._room_name}"', "success", toast=True, duration=2200
        )

        log.info("WELCOME received: room=%s, users=%s",
                 self._room_name, list(self._users.keys()))

        pos = data.get("position", 0)
        paused = data.get("paused", True)
        if self._is_v2_timeline():
            self._timeline_seq = 0
            self._timeline_server_ts_ms = 0
            self._apply_sync_v2({
                "position": pos,
                "paused": paused,
                "server_ts": data.get("server_ts", 0),
                "seq": data.get("seq", 0),
                "play_at": data.get("play_at", 0),
                "set_by": data.get("set_by", host_from_welcome or "System"),
            })
        else:
            self._last_sync_paused = paused
            self._last_sync_position = pos
            if self._vlc.connected:
                self._syncing = True
                self._vlc.seek_to(pos, paused)
                QTimer.singleShot(1500, self._clear_syncing)
        self._update_ready_all_btn()
        self._update_telemetry_tooltip()

    def _on_user_joined(self, data: dict):
        uname = data.get("username", "")
        self._users[uname] = data.get("user", {})
        self._session_max_users = max(self._session_max_users, len(self._users))
        # Recalculate all_ready — only false if someone isn't ready
        self._all_ready = all(u.get("is_ready") for u in self._users.values())
        if not self._all_ready:
            # A new user joined → the server pauses the room.
            if self._is_v2_timeline():
                self._timeline_paused = True
            self._enforce_local_pause()
        self._refresh_user_list()
        self._sys_msg(f"{uname} joined the room.")
        self._log_activity(f"{uname} joined the room", "info")
        log.info("USER_JOINED: %s, total users: %s", uname, list(self._users.keys()))
        if self._vlc.connected:
            self._vlc.show_osd(f"{uname} joined — waiting for them", 6.0)
            self._refresh_osd_state()

    def _on_user_left(self, username: str):
        self._users.pop(username, None)
        # Recalculate all_ready after removing user
        self._all_ready = bool(self._users) and all(
            u.get("is_ready") for u in self._users.values()
        )
        self._server_playing = False
        self._cancel_scheduled_play()
        self._reset_player_rate()
        self._refresh_user_list()
        self._log_activity(f"{username} left the room", "warning")
        if self._vlc.connected:
            self._vlc.set_paused(True)
            self._vlc.show_osd(f"{username} left the room -- paused", 7.0)
            self._refresh_osd_state()

    def _on_sync(self, data: dict):
        """Coalesce bursty SYNC messages: only the newest one is applied."""
        seq = int(data.get("seq") or 0)
        ts = int(data.get("server_ts") or 0)
        pending = self._pending_sync
        if pending is not None:
            p_seq = int(pending.get("seq") or 0)
            p_ts = int(pending.get("server_ts") or 0)
            if seq and p_seq:
                if seq < p_seq:
                    return
                if seq == p_seq and ts and p_ts and ts < p_ts:
                    return
        self._pending_sync = data
        if not self._sync_apply_scheduled:
            self._sync_apply_scheduled = True
            QTimer.singleShot(0, self._process_pending_sync)

    def _process_pending_sync(self):
        self._sync_apply_scheduled = False
        data = self._pending_sync
        self._pending_sync = None
        if data is not None:
            self._apply_sync(data)

    def _apply_sync(self, data: dict):
        if self._is_v2_timeline():
            self._apply_sync_v2(data)
        else:
            self._apply_sync_legacy(data)

    def _apply_sync_legacy(self, data: dict):
        """Original protocol v1 behaviour (for legacy servers)."""
        pos = data.get("position", 0)
        paused = data.get("paused", True)
        was_paused = self._last_sync_paused
        was_pos = self._last_sync_position
        self._last_sync_paused = paused
        self._last_sync_position = pos
        self._server_playing = not paused

        if self._vlc.connected and self._file_loaded:
            pos_diff = abs(self._vlc.position - pos)
            if paused:
                # Pause command is critical — always enforce it immediately
                self._syncing = True
                self._vlc.set_paused(True)
                if pos_diff >= 1.0:
                    self._vlc.seek_to(pos, True)
                QTimer.singleShot(1500, self._clear_syncing)
            elif pos_diff < 1.0:
                # Small drift — just fix pause state, no heavy seek needed
                self._syncing = True
                if self._vlc.paused != paused:
                    self._vlc.set_paused(paused)
                QTimer.singleShot(500, self._clear_syncing)
            else:
                # Significant difference — full seek with verification
                self._syncing = True
                self._vlc.seek_to(pos, paused)
                QTimer.singleShot(1500, self._clear_syncing)

        if paused != was_paused:
            if paused:
                self._log_activity("Playback paused", "warning", toast=True, duration=1500)
            else:
                self._log_activity("Playback resumed", "success", toast=True, duration=1500)
        elif paused and abs(float(pos) - float(was_pos)) > 1.0:
            self._log_activity(
                f"Seeked to {self._fmt_time(float(pos))}", "info", toast=True, duration=1400
            )

    def _apply_sync_v2(self, data: dict):
        """Clock-synced timeline + scheduled playback (protocol v2)."""
        seq = int(data.get("seq") or 0)
        server_ts = int(data.get("server_ts") or 0) or int(self._now_server_ms())
        pos = float(data.get("position", 0) or 0)
        paused = bool(data.get("paused", True))
        play_at = 0 if paused else int(data.get("play_at") or 0)
        set_by = str(data.get("set_by") or "")

        # Never follow a "playing" timeline while a room member is known to
        # be not ready (protects against out-of-order/stale timeline updates).
        if not paused and not self._users_all_ready():
            paused = True
            play_at = 0

        # Ignore stale / out-of-order timeline updates.  Equal seq is allowed
        # when it carries a newer server_ts (server drift correction).
        if seq and self._timeline_seq:
            if seq < self._timeline_seq:
                return
            if seq == self._timeline_seq and server_ts < self._timeline_server_ts_ms:
                return

        had_prev = bool(self._timeline_seq or self._timeline_server_ts_ms)
        was_paused = self._timeline_paused
        was_pos = self._timeline_position
        prev_ts = self._timeline_server_ts_ms

        self._timeline_position = pos
        self._timeline_server_ts_ms = server_ts
        self._timeline_paused = paused
        if seq:
            self._timeline_seq = max(seq, self._timeline_seq)
        self._timeline_play_at_ms = play_at
        self._timeline_set_by = set_by
        self._server_playing = not paused
        self._last_sync_position = pos
        self._last_sync_paused = paused
        self._update_telemetry_tooltip()

        # Local-only activity feed + toasts for meaningful state changes.
        try:
            if had_prev and paused == was_paused:
                if paused:
                    old_expected = float(was_pos)
                else:
                    old_expected = float(was_pos) + max(0.0, (server_ts - prev_ts) / 1000.0)
                if abs(pos - old_expected) > 1.0:
                    by = f" by {set_by}" if set_by and set_by.lower() != "system" else ""
                    self._log_activity(
                        f"Seeked to {self._fmt_time(pos)}{by}", "info",
                        toast=True, duration=1400,
                    )
            if not paused and (was_paused or not had_prev):
                by = f" by {set_by}" if set_by and set_by.lower() != "system" else ""
                label = "Playback resumed" if had_prev else "Playback started"
                self._log_activity(
                    f"{label}{by}", "success", toast=True, duration=1500
                )
            elif paused and had_prev and not was_paused:
                self._log_activity(
                    "Playback paused", "warning", toast=True, duration=1500
                )
        except Exception:
            pass

        if not (self._vlc.connected and self._file_loaded):
            if paused:
                self._cancel_scheduled_play()
                self._reset_player_rate()
            return

        now_ms = self._now_server_ms()
        if paused:
            self._cancel_scheduled_play()
            self._reset_player_rate()
            # Force the pause immediately (invalidates any pending seek
            # verification that could otherwise resume playback later).
            self._vlc.set_paused(True)
            diff = self._vlc.position - pos
            if abs(diff) >= 0.75:
                self._hold_syncing(1500)
                self._vlc.seek_to(pos, True)
            return

        # Playing: scheduled start (play_at in the future) → pre-seek paused,
        # then unpause exactly at play_at.
        if play_at and play_at > now_ms + 20:
            self._cancel_scheduled_play()
            target_at_play = max(0.0, pos + (play_at - server_ts) / 1000.0)
            self._hold_syncing(int(max(0, play_at - now_ms)) + 1600)
            self._reset_player_rate()
            # Must remain paused until play_at; also invalidates stale seeks.
            self._vlc.set_paused(True)
            if abs(self._vlc.position - target_at_play) >= 0.5:
                self._vlc.seek_to(target_at_play, True)
            self._scheduled_play_active = True
            self._play_timer.start(int(max(0, play_at - now_ms)))
            return

        self._cancel_scheduled_play()
        target = self._timeline_target_ms(now_ms)
        diff = self._vlc.position - target  # positive = ahead of timeline
        if self._vlc.paused:
            if abs(diff) > 0.5:
                self._hold_syncing(1500)
                self._vlc.seek_to(target, False)
            else:
                self._hold_syncing(800)
                self._vlc.set_paused(False)
            self._reset_player_rate()
        elif abs(diff) > 1.5:
            self._hold_syncing(1500)
            self._vlc.seek_to(target, False)
            self._reset_player_rate()
        elif abs(diff) > 0.25:
            self._apply_soft_rate(diff)
        else:
            self._reset_player_rate()

    def _on_play_timer(self):
        """Scheduled playback start reached play_at."""
        if not self._scheduled_play_active:
            return
        self._scheduled_play_active = False
        if self._timeline_paused or not self._server_playing:
            return
        if not self._users_all_ready():
            self._enforce_local_pause()
            return
        if not (self._vlc.connected and self._file_loaded):
            return
        now_ms = self._now_server_ms()
        target = self._timeline_target_ms(now_ms)
        diff = self._vlc.position - target
        self._hold_syncing(1500)
        self._reset_player_rate()
        if self._vlc.paused:
            if abs(diff) > 0.75:
                self._vlc.seek_to(target, False)
            else:
                self._vlc.set_paused(False)
        elif abs(diff) > 1.5:
            self._vlc.seek_to(target, False)

    def _apply_soft_rate(self, drift: float):
        setter = getattr(self._vlc, "set_rate", None)
        if not callable(setter):
            return
        # positive drift (ahead) → slow down slightly; negative → speed up
        rate = round(1.0 - max(-0.05, min(0.05, drift * 0.05)), 3)
        if abs(rate - self._rate_applied) < 0.004:
            return
        try:
            setter(rate)
            self._rate_applied = rate
        except Exception:
            pass

    def _soft_drift_check(self):
        """Local-only soft drift correction against the v2 timeline.

        Also refreshes the Sync Health panel every tick (even while paused or
        before a file is loaded) so its values stay live instead of frozen.
        """
        try:
            self._soft_drift_check_inner()
        finally:
            try:
                self._update_telemetry_tooltip()
            except Exception:
                pass

    def _soft_drift_check_inner(self):
        if not self._is_v2_timeline():
            return
        if self._telemetry_enabled and self._vlc.connected and self._file_loaded:
            now = time.monotonic()
            if now - self._last_telemetry_log >= 5.0:
                self._last_telemetry_log = now
                try:
                    snap = self._client.telemetry_snapshot()
                except Exception:
                    snap = {}
                snap.update({
                    "timeline_drift_s": round(self._vlc.position - self._timeline_target_ms(), 3),
                    "timeline_paused": self._timeline_paused,
                    "seq": self._timeline_seq,
                    "scheduled": self._scheduled_play_active,
                    "rate_applied": self._rate_applied,
                })
                log.info("SYNCWATCH_TELEMETRY %s", snap)
        if not (self._vlc.connected and self._file_loaded):
            return
        if (self._syncing or self._timeline_paused or not self._server_playing
                or not self._users_all_ready()):
            self._reset_player_rate()
            return
        now_ms = self._now_server_ms()
        if self._timeline_play_at_ms and now_ms < self._timeline_play_at_ms + 300:
            return
        if self._vlc.paused:
            return
        expected = self._timeline_target_ms(now_ms)
        drift = self._vlc.position - expected
        # Local-only session stats (signed average + max absolute drift)
        try:
            self._session_drift_samples.append(float(drift))
            if len(self._session_drift_samples) > 20000:
                self._session_drift_samples = self._session_drift_samples[-20000:]
            if abs(drift) > self._session_max_drift:
                self._session_max_drift = abs(drift)
        except Exception:
            pass
        if abs(drift) > 1.5:
            self._hold_syncing(1500)
            self._reset_player_rate()
            self._vlc.seek_to(expected, False)
            self._last_drift_seek = time.monotonic()
        elif abs(drift) > 0.25:
            self._apply_soft_rate(drift)
        elif abs(drift) < 0.1:
            self._reset_player_rate()

    def _on_chat_received(self, username: str, message: str):
        if username == "System":
            # Server system notices belong to the Activity feed, not Chat.
            self._log_activity(
                message, self._system_msg_kind(message), source="system"
            )
            if self._vlc.connected and any(
                kw in message for kw in ("paused", "resumed", "seeked", "left the room")
            ):
                self._vlc.show_osd(message, 6.0)
        else:
            gif_match = _GIF_URL_RE.search(message)
            if gif_match:
                gif_url = gif_match.group(1) or gif_match.group(2) or gif_match.group(3) or gif_match.group(4)
                display_msg = message.replace(gif_url, "").strip()
                if display_msg:
                    self._chat_msg(username, display_msg)
                else:
                    # Only show username + timestamp, no text
                    ts = datetime.now().strftime("%H:%M")
                    name_clr = styles.COLOR_HOST if username == self._host_username else styles.TEXT
                    self.chat_box.append(
                        f'<span style="color:{styles.TEXT_DIM};">[{ts}]</span> '
                        f'<span style="color:{name_clr};font-weight:bold;">{username}:</span>'
                    )
                    self.chat_box.moveCursor(QTextCursor.End)
                if self._vlc.connected:
                    self._vlc.show_osd(f"{username}: [GIF]", 8.0)
                Thread(
                    target=self._download_gif,
                    args=(gif_url, username),
                    daemon=True,
                ).start()
            else:
                self._chat_msg(username, message)
                if self._vlc.connected:
                    self._vlc.show_osd(f"{username}: {message}", 8.0)

    def _on_user_updated(self, data: dict):
        uname = data.get("username", "")
        old_user = self._users.get(uname, {})
        was_ready = bool(old_user.get("is_ready", False))
        was_host = bool(old_user.get("is_host", False))
        new_user = data.get("user", {})
        self._users[uname] = new_user

        # Feedback when a user becomes ready (the server pauses/unpauses and
        # broadcasts user_update for every ready state change).
        new_ready = bool(new_user.get("is_ready", False))
        if not was_ready and new_ready:
            self._sys_msg(f"{uname} is ready.", styles.GREEN)
            if uname != self._username:
                self._log_activity(f"{uname} is ready", "success")
        elif was_ready and not new_ready and uname != self._username:
            self._log_activity(f"{uname} is not ready", "warning")

        # Keep the host reference in sync for host transfers (the server
        # promotes the longest-connected user via user_update + room_token).
        if new_user.get("is_host"):
            self._host_username = uname
            if not was_host:
                for other, info in self._users.items():
                    if other != uname and info.get("is_host"):
                        info["is_host"] = False
                self._host_file_name = new_user.get("file_name", "")
                self._host_file_size = new_user.get("file_size", 0)
                if uname != self._username:
                    self._log_activity(f"{uname} is now the host", "warning")
            self._refresh_host_pill()

        # Sync local ready state if this update is about us
        if uname == self._username:
            server_ready = new_user.get("is_ready", False)
            if self._is_ready != server_ready:
                self._is_ready = server_ready
                self._refresh_ready_btn()

            # Check if we became the new host
            is_now_host = new_user.get("is_host", False)
            if is_now_host and not self._is_host:
                self._is_host = True
                self._host_username = self._username
                room_token = data.get("room_token", "")
                if room_token:
                    self._public_url = room_token
                    self._update_token_display(room_token)
                self._update_host_buttons_visibility()
                self._refresh_host_pill()
                self._sys_msg("You are now the host!", styles.GREEN)
                self._log_activity("You are now the host", "success", toast=True)
                if self._vlc.connected:
                    self._vlc.show_osd("You're now host!", 5.0)

        hfn = data.get("host_file_name", "")
        hfs = data.get("host_file_size", 0)
        if hfn:
            self._host_file_name = hfn
        if hfs:
            self._host_file_size = hfs

        # If any user is not ready, clear the all-ready flag and enforce pause
        if not all(u.get("is_ready") for u in self._users.values()):
            if self._is_v2_timeline():
                self._timeline_paused = True
            self._all_ready = False
            self._enforce_local_pause()

        self._refresh_osd_state()
        self._refresh_user_list()
        self._refresh_status()
        self._update_ready_all_btn()

    def _on_kicked(self, reason: str):
        self._sys_msg(f"You were kicked: {reason}", styles.RED)
        self._log_activity(f"You were kicked: {reason}", "error", toast=True)
        self._server_playing = False
        self._cancel_scheduled_play()
        self._reset_player_rate()
        if self._vlc.connected:
            self._vlc.set_paused(True)
            self._vlc.show_osd(f"Kicked: {reason}", 7.0)
        QMessageBox.warning(self, "Kicked", f"You were kicked from the room.\nReason: {reason}")
        self.close()

    def _on_permission_updated(self, data: dict):
        uname = data.get("username", "")
        perm = data.get("permission", "")
        val = data.get("value", True)
        if uname in self._users:
            self._users[uname]["permissions"] = data.get("permissions", {})
        perm_labels = {"chat": "Chat", "kick": "Kick", "make_ready": "Make Ready", "mute_user": "Mute User"}
        perm_label = perm_labels.get(perm, perm)
        state = "enabled" if val else "disabled"
        self._sys_msg(f'{uname}\'s "{perm_label}" permission {state}.')
        self._log_activity(f'{uname}: "{perm_label}" permission {state}', "info")
        self._refresh_user_list()

    def _on_all_ready(self):
        # Apply any deferred SYNC first so stale timeline state can't cause
        # an unpause after a newer paused/not-ready update.
        self._process_pending_sync()
        if self._users and not all(u.get("is_ready") for u in self._users.values()):
            # Stale ALL_READY arrived after someone became not ready.
            self._all_ready = False
            if self._is_v2_timeline():
                self._timeline_paused = True
            self._enforce_local_pause()
            self._refresh_osd_state()
            self._refresh_status()
            self._update_ready_all_btn()
            return
        self._all_ready = True
        self._vlc.osd_clear("not_ready")
        self._vlc.osd_clear("diff_file")
        self._sys_msg("All users ready \u2014 playing!", styles.GREEN)
        self._log_activity(
            "All users are ready \u2014 starting playback", "success",
            toast=True, duration=1800,
        )
        if self._vlc.connected and self._file_loaded:
            if self._is_v2_timeline():
                # v2 servers send a scheduled SYNC (with play_at) right before
                # ALL_READY.  Wait for that timer; only act if no schedule is
                # pending (late join / already-started timeline).
                if self._scheduled_play_active and self._play_timer.isActive():
                    pass
                elif (self._server_playing and not self._timeline_paused
                        and self._users_all_ready()):
                    now_ms = self._now_server_ms()
                    target = self._timeline_target_ms(now_ms)
                    if self._vlc.paused:
                        self._hold_syncing(800)
                        if abs(self._vlc.position - target) > 0.75:
                            self._vlc.seek_to(target, False)
                        else:
                            self._vlc.set_paused(False)
                    elif abs(self._vlc.position - target) > 1.5:
                        self._hold_syncing(1500)
                        self._vlc.seek_to(target, False)
                # Otherwise stay paused and wait for the authoritative SYNC.
                self._vlc.show_osd("All ready! Playing\u2026", 5.0)
            else:
                self._hold_syncing(500)
                self._vlc.set_paused(False)
                self._vlc.show_osd("All ready! Playing\u2026", 5.0)
        self._update_ready_all_btn()
        self._update_telemetry_tooltip()

    def _on_host_transferred(self, new_host: str):
        """Handle host transfer when the original host leaves."""
        if new_host:
            self._host_username = new_host
            self._refresh_user_list()
            if new_host != self._username:
                self._log_activity(f"{new_host} is now the host", "warning")
            self._refresh_host_pill()

        if new_host == self._username and not self._is_host:
            self._is_host = True
            self._host_username = self._username
            self._update_host_buttons_visibility()
            self._refresh_host_pill()
            self._sys_msg("You are now the host!", styles.GREEN)
            self._log_activity("You are now the host", "success", toast=True)
            if self._vlc.connected:
                self._vlc.show_osd("You're now host!", 5.0)
        elif new_host == self._username and self._is_host:
            # We already became host via user_updated, but ensure UI is up to date
            self._update_host_buttons_visibility()
            self._refresh_host_pill()

    # ══════════════════════════════════════════════════════
    #  USER ACTIONS
    # ══════════════════════════════════════════════════════

    def _load_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Media File", "",
            "Media Files (*.mp4 *.mkv *.avi *.mov *.wmv *.flv *.webm *.m4v "
            "*.mpg *.mpeg *.ts *.mp3 *.flac *.ogg *.wav);;All Files (*)",
        )
        if not path:
            return
        if not self._vlc.connected:
            ok = self._vlc.launch(file_path=path)
            if not ok:
                self._sys_msg(f"Failed to launch {self._player_name}. Check Settings.", styles.RED)
                return
            self._pending_file = path
            return
        self._do_load_file(path)

    def _do_load_file(self, path: str):
        ok = self._vlc.load_file(path)
        if ok:
            self._file_loaded = True
            self._is_ready = False
            self._all_ready = False
            self._server_playing = False
            self._cancel_scheduled_play()
            self._reset_player_rate()
            self._refresh_ready_btn()

            name = os.path.basename(path)
            size = os.path.getsize(path)
            self._client.send_file_info(name, size, 0.0)
            self._client.send_ready(False)
            self._refresh_file_label()
            self._sys_msg(f"Loaded: {name}")
            self._local_store.add_recent_file(path)
            self._log_activity(f"Loaded file: {name}", "file", toast=True, duration=2200)
            self._refresh_osd_state()
        else:
            self._sys_msg("Failed to load file.", styles.RED)
            self._log_activity("Failed to load file", "error", toast=True)

    def _toggle_ready(self):
        if not self._file_loaded:
            self._sys_msg("Load a file first before readying up.", styles.YELLOW)
            return
        self._is_ready = not self._is_ready
        self._session_ready_toggles += 1
        self._client.send_ready(self._is_ready)
        self._refresh_ready_btn()
        if self._is_ready:
            self._log_activity("You are ready", "success", toast=True, duration=1400)
        else:
            self._log_activity("You are no longer ready", "info", toast=True, duration=1400)

    def _toggle_ready_all(self):
        """Toggle between Ready All and Unready All based on current state."""
        if not self._is_host:
            return
        if self._all_ready:
            self._client.send_unready_all()
        else:
            self._client.send_ready_all()

    def _update_ready_all_btn(self):
        """Update the Ready All button text and style."""
        if self._is_host and hasattr(self, '_ready_all_btn'):
            if self._all_ready:
                self._ready_all_btn.setText("Unready All")
                self._ready_all_btn.setObjectName("dangerBtn")
            else:
                self._ready_all_btn.setText("Ready All")
                self._ready_all_btn.setObjectName("accentBtn")
            self._ready_all_btn.style().unpolish(self._ready_all_btn)
            self._ready_all_btn.style().polish(self._ready_all_btn)

    def _update_host_buttons_visibility(self):
        """Show/hide host-only buttons."""
        if hasattr(self, '_mute_btn'):
            self._mute_btn.setVisible(self._is_host)
        if hasattr(self, '_ready_all_btn'):
            self._ready_all_btn.setVisible(self._is_host)
        self._set_invite_visible(
            bool(self._public_url) and (self._is_host or self._share_info)
        )
        # Update mute UI only if host
        if self._is_host:
            self._update_chat_muted_ui()
        self._update_ready_all_btn()
        self._refresh_host_pill()

    def _send_chat(self):
        text = self.chat_input.text().strip()
        if text:
            self._client.send_chat(text)
            self.chat_input.clear()

    def _update_token_display(self, new_token: str):
        """Remember a new room token when a guest is promoted to host."""
        self._public_url = new_token
        self._set_invite_visible(
            bool(new_token) and (self._is_host or self._share_info)
        )
        self._refresh_host_pill()
        self._sys_msg("You are now the host! Token updated.", styles.GREEN)
        if self._vlc.connected:
            self._vlc.show_osd("You're now host!", 5.0)

    def _toggle_mute_chat(self):
        self._chat_muted = not self._chat_muted
        self._client.send_mute_chat(self._chat_muted)
        self._update_chat_muted_ui()
        if self._chat_muted:
            self._log_activity("Chat muted for everyone", "warning", toast=True)
        else:
            self._log_activity("Chat unmuted", "success", toast=True)

    def _on_chat_muted_changed(self, muted: bool):
        changed = (bool(muted) != self._chat_muted)
        self._chat_muted = muted
        self._update_chat_muted_ui()
        if changed:
            if muted:
                self._log_activity("Chat was muted by the host", "warning", toast=True)
            else:
                self._log_activity("Chat was unmuted", "success", toast=True)

    def _update_chat_muted_ui(self):
        if self._is_host and hasattr(self, '_mute_btn'):
            if self._chat_muted:
                self._mute_btn.setText("Unmute All")
                self._mute_btn.setObjectName("dangerBtn")
            else:
                self._mute_btn.setText("Mute All")
                self._mute_btn.setObjectName("accentBtn")
            self._mute_btn.style().unpolish(self._mute_btn)
            self._mute_btn.style().polish(self._mute_btn)

        # Disable chat input for non-host users when muted
        if not self._is_host:
            self.chat_input.setEnabled(not self._chat_muted)
            if self._chat_muted:
                self.chat_input.setPlaceholderText("Chat is muted by host")
            else:
                self.chat_input.setPlaceholderText("Type a message\u2026")

    # ══════════════════════════════════════════════════════
    #  USER LIST
    # ══════════════════════════════════════════════════════

    def _refresh_user_list(self):
        self.user_list.clear()
        # Host always first, then others in join order
        sorted_users = sorted(
            self._users.items(),
            key=lambda x: (0 if x[1].get("is_host") else 1),
        )
        for uname, uinfo in sorted_users:
            is_host = uinfo.get("is_host", False)
            is_ready = uinfo.get("is_ready", False)
            file_name = uinfo.get("file_name", "")
            file_size = uinfo.get("file_size", 0)

            if not file_name:
                colour, tag = styles.COLOR_NOT_READY, "No file"
            elif (
                self._host_file_name
                and (file_name != self._host_file_name or file_size != self._host_file_size)
            ):
                colour, tag = styles.COLOR_WRONG_FILE, "Different file"
            elif is_ready:
                colour, tag = styles.COLOR_READY, "Ready"
            else:
                colour, tag = styles.COLOR_NOT_READY, "Not ready"

            prefix = "\u2605" if is_host else "\u25CF"
            is_me = (uname == self._username)
            prefix_color = styles.ORANGE if is_me else styles.TEXT
            label = f"{uname}  [{tag}]"

            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, uname)
            item.setData(_ROLE_PREFIX, prefix)
            item.setData(_ROLE_PREFIX_COLOR, prefix_color)
            item.setData(_ROLE_NAME_COLOR, colour)
            item.setData(_ROLE_FILE_LINE, file_name if file_name else "")
            if is_host:
                item.setData(Qt.FontRole, True)
            self.user_list.addItem(item)

        self._refresh_status()

    def _user_context_menu(self, pos):
        item = self.user_list.itemAt(pos)
        if not item:
            return
        target = item.data(Qt.UserRole)
        if not target or target == self._username:
            return

        uinfo = self._users.get(target, {})
        target_is_host = uinfo.get("is_host", False)
        target_has_file = bool(uinfo.get("file_name", ""))
        target_is_ready = uinfo.get("is_ready", False)
        perms = uinfo.get("permissions", {"chat": True, "kick": False, "make_ready": False, "mute_user": False})

        menu = QMenu(self)
        menu.setStyleSheet("")  # Use global style

        if self._is_host:
            # -- Host context menu --
            if not target_is_host:
                # Actions
                kick_act = menu.addAction("\u2716  Kick User")
                kick_act.setData(("kick", target))

                if target_has_file:
                    if not target_is_ready:
                        ready_act = menu.addAction("\u25B6  Make Ready")
                        ready_act.setData(("make_ready", target))
                    else:
                        unready_act = menu.addAction("\u25A0  Make Not Ready")
                        unready_act.setData(("make_not_ready", target))

                target_chat = perms.get("chat", True)
                if target_chat:
                    mute_act = menu.addAction("\u2298  Mute User")
                    mute_act.setData(("mute_user", target, True))
                else:
                    unmute_act = menu.addAction("\u2299  Unmute User")
                    unmute_act.setData(("mute_user", target, False))

                menu.addSeparator()

                # Permissions header
                header = menu.addAction("\u2699  Permissions")
                header.setEnabled(False)

                kick_perm = perms.get("kick", False)
                kick_icon = "\u2713" if kick_perm else "\u2717"
                kick_perm_act = menu.addAction(f"    {kick_icon}  Allow Kick")
                kick_perm_act.setData(("perm", target, "kick", not kick_perm))

                mr_perm = perms.get("make_ready", False)
                mr_icon = "\u2713" if mr_perm else "\u2717"
                mr_perm_act = menu.addAction(f"    {mr_icon}  Allow Make Ready")
                mr_perm_act.setData(("perm", target, "make_ready", not mr_perm))

                mu_perm = perms.get("mute_user", False)
                mu_icon = "\u2713" if mu_perm else "\u2717"
                mu_perm_act = menu.addAction(f"    {mu_icon}  Allow Mute User")
                mu_perm_act.setData(("perm", target, "mute_user", not mu_perm))

                chat_perm = perms.get("chat", True)
                chat_icon = "\u2713" if chat_perm else "\u2717"
                chat_perm_act = menu.addAction(f"    {chat_icon}  Allow Chat")
                chat_perm_act.setData(("perm", target, "chat", not chat_perm))

        else:
            # -- Non-host context menu --
            if target_is_host:
                return

            has_actions = False

            my_perms = self._users.get(self._username, {}).get(
                "permissions", {"chat": True, "kick": False, "make_ready": False, "mute_user": False}
            )

            if my_perms.get("kick", False):
                kick_act = menu.addAction("\u2716  Kick User")
                kick_act.setData(("kick", target))
                has_actions = True

            if my_perms.get("make_ready", False) and target_has_file:
                if not target_is_ready:
                    ready_act = menu.addAction("\u25B6  Make Ready")
                    ready_act.setData(("make_ready", target))
                    has_actions = True
                else:
                    unready_act = menu.addAction("\u25A0  Make Not Ready")
                    unready_act.setData(("make_not_ready", target))
                    has_actions = True

            if my_perms.get("mute_user", False):
                target_chat = perms.get("chat", True)
                if target_chat:
                    mute_act = menu.addAction("\u2298  Mute User")
                    mute_act.setData(("mute_user", target, True))
                else:
                    unmute_act = menu.addAction("\u2299  Unmute User")
                    unmute_act.setData(("mute_user", target, False))
                has_actions = True

            if not has_actions:
                return

        chosen = menu.exec(self.user_list.mapToGlobal(pos))
        if not chosen or not chosen.data():
            return
        data = chosen.data()
        if data[0] == "kick":
            self._client.send_kick(data[1], f"Kicked by {self._username}")
        elif data[0] == "make_ready":
            self._client.send_make_ready(data[1])
        elif data[0] == "make_not_ready":
            self._client.send_make_not_ready(data[1])
        elif data[0] == "mute_user":
            self._client.send_mute_user(data[1], data[2])
        elif data[0] == "perm":
            self._client.send_set_permission(data[1], data[2], data[3])

    # ══════════════════════════════════════════════════════
    #  CHAT HELPERS
    # ══════════════════════════════════════════════════════

    def _chat_msg(self, username: str, message: str):
        """Append a user chat message (text or GIF caption) to the Chat tab."""
        ts = datetime.now().strftime("%H:%M")
        name_clr = styles.COLOR_HOST if username == self._host_username else styles.TEXT
        html_msg = html.escape(message)
        html_user = html.escape(username)
        row = (
            f'<span style="color:{styles.TEXT_DIM};">[{ts}]</span> '
            f'<span style="color:{name_clr};font-weight:bold;">{html_user}:</span> '
            f'<span style="color:{styles.TEXT};">{html_msg}</span>'
        )
        self.chat_box.append(row)
        self.chat_box.moveCursor(QTextCursor.End)

    def _sys_msg(self, message: str, colour: str = None):
        """Route a system message to the Activity tab (never to Chat)."""
        kind = "info"
        if colour == styles.GREEN:
            kind = "success"
        elif colour == styles.RED:
            kind = "error"
        elif colour == styles.YELLOW:
            kind = "warning"
        self._log_activity(message, kind, source="system")

    @staticmethod
    def _system_msg_kind(message: str) -> str:
        low = (message or "").lower()
        if any(k in low for k in (
            "no longer", "not ready", "paused", "left ", "closed",
            "disabled", "kicked", "stopped",
        )):
            return "warning"
        if any(k in low for k in (
            "resumed", "started", "unmuted", "joined", "loaded",
            "enabled", "new host", "changed their file",
        )):
            return "success"
        if re.search(r"\bmuted\b", low):
            return "warning"
        return "info"

    # ══════════════════════════════════════════════════════
    #  GIF SUPPORT
    # ══════════════════════════════════════════════════════

    def _download_gif(self, gif_url: str, username: str):
        """Download a GIF in a background thread with retries."""
        if not gif_url.startswith(("http://", "https://")):
            return
        resolved = _resolve_gif_url(gif_url)
        filename = md5(resolved.encode()).hexdigest()[:12] + ".gif"
        path = os.path.join(self._gif_dir, filename)

        if os.path.isfile(path):
            self._gif_ready.emit(path, username, gif_url)
            return

        _MAX_RETRIES = 3
        for attempt in range(1, _MAX_RETRIES + 1):
            try:
                req = Request(resolved, headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                })
                with urlopen(req, timeout=15) as resp:
                    data = resp.read(_MAX_GIF_SIZE + 1)
                if len(data) > _MAX_GIF_SIZE:
                    log.debug("GIF too large (%d bytes): %s", len(data), resolved)
                    return
                # Accept GIF, WebP (RIFF), PNG, JPEG
                if (data[:3] not in (b"GIF", b"RIF")
                        and data[:4] != b"\x89PNG"
                        and data[:2] != b"\xff\xd8"):
                    log.warning("Unexpected image format (header: %r): %s", data[:4], resolved)
                    return
                with open(path, "wb") as f:
                    f.write(data)
                self._gif_ready.emit(path, username, gif_url)
                return
            except (URLError, OSError) as e:
                if attempt < _MAX_RETRIES:
                    log.debug("GIF download attempt %d/%d failed (%s), retrying: %s",
                              attempt, _MAX_RETRIES, e, resolved)
                    time.sleep(1.5 * attempt)
                else:
                    log.warning("GIF download failed after %d attempts for %s: %s",
                                _MAX_RETRIES, gif_url, e)
            except Exception as e:
                log.warning("GIF download error for %s: %s", gif_url, e)
                return

    def _on_gif_downloaded(self, local_path: str, username: str, gif_url: str):
        """Display a downloaded GIF/image in the chat (animated if possible)."""
        movie = QMovie(local_path)
        animated = movie.isValid() and movie.frameCount() != 1

        if animated:
            movie.jumpToFrame(0)
            first_frame = movie.currentImage()
            if first_frame.isNull():
                animated = False

        # Fallback to static QImage for WebP/PNG or single-frame GIFs
        if not animated:
            first_frame = QImage(local_path)
            if first_frame.isNull():
                log.warning("Cannot display image: %s", local_path)
                return

        # Scale to fit chat area
        w, h = first_frame.width(), first_frame.height()
        max_w, max_h = 250, 200
        if w > max_w or h > max_h:
            scale = min(max_w / w, max_h / h)
            w, h = int(w * scale), int(h * scale)
            if animated:
                movie.setScaledSize(QSize(w, h))
                movie.jumpToFrame(0)
                first_frame = movie.currentImage()
            else:
                first_frame = first_frame.scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation)

        # Unique resource name
        self._gif_counter += 1
        res_name = f"sw_gif_{self._gif_counter}"
        url = QUrl(res_name)
        doc = self.chat_box.document()
        doc.addResource(QTextDocument.ImageResource, url, first_frame)

        self.chat_box.append(f'<img src="{res_name}" width="{w}" height="{h}">')
        self.chat_box.moveCursor(QTextCursor.End)

        if animated:
            # Animate: update the resource on each frame change
            def _update_frame(_frame_num):
                img = movie.currentImage()
                if not img.isNull():
                    doc.addResource(QTextDocument.ImageResource, url, img)
                    self.chat_box.viewport().update()

            movie.frameChanged.connect(_update_frame)
            movie.start()

            # Evict oldest animation if too many active
            if len(self._gif_movies) >= _MAX_ACTIVE_GIFS:
                oldest_key = next(iter(self._gif_movies))
                self._gif_movies[oldest_key].stop()
                del self._gif_movies[oldest_key]

        self._gif_movies[res_name] = movie

        # Show GIF in VLC video via logo sub-filter (native VLC rendering)
        if self._vlc.connected:
            self._vlc.show_gif_on_video(local_path, 10.0, username)

    # ══════════════════════════════════════════════════════
    #  HELPERS
    # ══════════════════════════════════════════════════════

    def _refresh_file_label(self):
        if self._vlc.file_name:
            mb = self._vlc.file_size / (1024 * 1024)
            pos_str = self._fmt_time(self._vlc.position)
            dur_str = self._fmt_time(self._vlc.duration) if self._vlc.duration > 0 else "--:--"
            self.file_label.setText(
                f"{self._vlc.file_name}  ({mb:.1f} MB)  \u2022  {pos_str} / {dur_str}"
            )
        else:
            self.file_label.setText("No file loaded")
        self._update_telemetry_tooltip()

    def _refresh_ready_btn(self):
        if not self._file_loaded:
            self.btn_ready.setEnabled(False)
            self.btn_ready.setText("Ready")
            self.btn_ready.setObjectName("readyBtn")
        else:
            self.btn_ready.setEnabled(True)
            name = "readyBtnActive" if self._is_ready else "readyBtn"
            self.btn_ready.setText("\u2713 Ready" if self._is_ready else "Ready")
            self.btn_ready.setObjectName(name)
        self.btn_ready.style().unpolish(self.btn_ready)
        self.btn_ready.style().polish(self.btn_ready)

    def _refresh_status(self):
        total = len(self._users)
        ready = sum(1 for u in self._users.values() if u.get("is_ready"))
        self.status_label.setText(f"{ready}/{total} ready" if total else "No users")

    def _clear_syncing(self):
        self._sync_gen = getattr(self, "_sync_gen", 0) + 1
        self._syncing = False

    def _sync_heartbeat(self):
        """Periodically send playback state to keep everyone in sync."""
        if not self._vlc.connected or not self._file_loaded:
            return
        if self._syncing:
            return
        self._client.send_state(self._vlc.position, self._vlc.paused, heartbeat=True)

    # ══════════════════════════════════════════════════════
    #  OSD STATE
    # ══════════════════════════════════════════════════════

    def _refresh_osd_state(self):
        if not self._vlc.connected:
            return

        if self._users and not all(u.get("is_ready") for u in self._users.values()):
            if self._all_ready:
                self._all_ready = False
                self._vlc.set_paused(True)

        if self._all_ready:
            self._vlc.osd_clear("not_ready")
            self._vlc.osd_clear("diff_file")
            return

        not_ready, wrong_file = [], []
        for uname, uinfo in self._users.items():
            fname = uinfo.get("file_name", "")
            fsize = uinfo.get("file_size", 0)
            if (
                fname and self._host_file_name
                and (fname != self._host_file_name or fsize != self._host_file_size)
            ):
                wrong_file.append(uname)
            if not uinfo.get("is_ready"):
                not_ready.append(uname)

        if wrong_file:
            self._vlc.osd_set("diff_file", "!! Different file: " + ", ".join(wrong_file))
        else:
            self._vlc.osd_clear("diff_file")

        if not_ready:
            self._vlc.osd_set("not_ready", "Not ready: " + ", ".join(not_ready))
        else:
            self._vlc.osd_clear("not_ready")

    @staticmethod
    def _fmt_time(seconds: float) -> str:
        s = int(seconds)
        h, r = divmod(s, 3600)
        m, sec = divmod(r, 60)
        return f"{h}:{m:02}:{sec:02}" if h else f"{m}:{sec:02}"

    def refresh_theme(self):
        """Re-apply inline-styled widgets after theme change."""
        self.setStyleSheet(styles.get_style())
        self._room_lbl.setStyleSheet(f"color: {styles.TEXT};")
        self.status_label.setStyleSheet(
            f"color: {styles.GREEN}; font-size: 12px; font-weight: 600;"
        )
        self._drop_icon.setStyleSheet(f"color: {styles.ACCENT};")
        self._drop_title.setStyleSheet(f"color: {styles.TEXT};")
        self._refresh_host_pill()
        self._set_connection_pill(self._client_connected())
        self._set_right_tab(getattr(self, "_right_tab", 0))
        if self._health_panel is not None:
            try:
                self._health_panel.refresh_theme()
            except RuntimeError:
                pass
        self._render_activity_feed()
        self._refresh_ready_btn()
        self._update_ready_all_btn()
        if self._is_host:
            self._update_chat_muted_ui()
        self._position_drop_overlay()
        self._update_telemetry_tooltip()
        self._refresh_icon()

    # ══════════════════════════════════════════════════════
    #  SESSION SUMMARY (local only)
    # ══════════════════════════════════════════════════════

    def build_session_summary(self) -> dict:
        """Build a local-only summary of this room session."""
        snap_fn = getattr(self._client, "telemetry_snapshot", None)
        try:
            snap = snap_fn() if callable(snap_fn) else {}
        except Exception:
            snap = {}
        if not isinstance(snap, dict):
            snap = {}
        samples = self._session_drift_samples
        avg = (sum(samples) / len(samples)) if samples else 0.0
        started = getattr(self, "_session_started_at", None)
        duration = max(0.0, time.monotonic() - float(started)) if started else 0.0
        summary = {
            "room": self._room_name,
            "duration_s": duration,
            "avg_drift_s": avg,
            "max_drift_s": float(self._session_max_drift),
            "drift_samples": len(samples),
            "disconnects": int(self._session_disconnects),
            "users": max(int(self._session_max_users), len(self._users)),
            "ready_toggles": int(self._session_ready_toggles),
            "proto": int(snap.get("proto", 2 if self._is_v2_timeline() else 1) or 1),
            "messages": {
                "messages_in": int(snap.get("messages_in", 0) or 0),
                "messages_out": int(snap.get("messages_out", 0) or 0),
            },
        }
        self._session_summary = summary
        return summary

    # ══════════════════════════════════════════════════════
    #  LIFECYCLE
    # ══════════════════════════════════════════════════════

    def _teardown(self):
        """Stop timers / players and release resources exactly once."""
        if getattr(self, "_torn_down", False):
            return
        self._torn_down = True
        self._sync_timer.stop()
        self._file_label_timer.stop()
        self._drift_timer.stop()
        self._cancel_scheduled_play()
        for movie in self._gif_movies.values():
            try:
                movie.stop()
            except Exception:
                pass
        self._gif_movies.clear()
        shutil.rmtree(self._gif_dir, ignore_errors=True)
        try:
            self._client.disconnect()
        except Exception:
            pass
        try:
            self._vlc.close()
        except Exception:
            pass
        self._fading_out = False

    def _finish_close(self, summary: dict):
        self.hide()
        self._teardown()
        if not getattr(self, "_session_ended_emitted", False):
            self._session_ended_emitted = True
            try:
                self.session_ended.emit(summary)
            except RuntimeError:
                pass
        if not getattr(self, "_closed_emitted", False):
            self._closed_emitted = True
            self.closed.emit()
        self.deleteLater()

    def closeEvent(self, event):
        """Fade out the whole window, then close."""
        # If already fading, this is the second call — close for real
        if getattr(self, '_fading_out', False):
            self._teardown()
            event.accept()
            return

        event.ignore()
        self._fading_out = True

        # Build summary before MainWindow disconnects the client on about_to_close
        summary = self._fading_summary = self.build_session_summary()

        # Tell MainWindow to start fading in NOW (cross-dissolve)
        self.about_to_close.emit()

        dur = styles.motion_duration(200)
        if dur <= 0:
            self.setWindowOpacity(1.0)
            self._finish_close(summary)
            return

        # Fade entire window (including title bar) using windowOpacity
        self._fade_anim = QPropertyAnimation(self, b"windowOpacity")
        self._fade_anim.setDuration(dur)
        self._fade_anim.setStartValue(1.0)
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.setEasingCurve(QEasingCurve.OutQuad)
        self._fade_anim.finished.connect(lambda: self._finish_close(summary))
        self._fade_anim.start()
