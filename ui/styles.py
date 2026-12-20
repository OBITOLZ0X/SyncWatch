"""
SyncWatch - Obsidian Emerald theme system.

Dark (default) is a near-black neutral palette with six accent variants
(blue / emerald / copper / mono / rose / red); blue is the default accent.  A
light theme is kept for backward compatibility.  All legacy palette constants
remain importable so existing widgets and tests continue to work unchanged.
"""

# ── Dark Theme Palette (Obsidian Emerald) ───────────────
_DARK = {
    'BG_DARK': '#050608', 'BG_BASE': '#08090B', 'BG_SURFACE': '#0E1013',
    'BG_OVERLAY': '#111418', 'BG_ELEVATED': '#15181D', 'BG_HOVER': '#1B2027',
    'BG_SELECTED': '#10201A',
    'BORDER': '#23272F', 'BORDER_FOCUS': '#34D399',
    'TEXT': '#E6E8EC', 'TEXT_DIM': '#8A919E', 'TEXT_MUTED': '#5B616D',
    'ACCENT': '#34D399', 'GREEN': '#22C55E', 'RED': '#FB7185',
    'YELLOW': '#F59E0B', 'PURPLE': '#C084FC', 'CYAN': '#5EEAD4',
    'ORANGE': '#FB923C',
    'BTN_TEXT': '#04120C',
    'ACCENT_HOVER': '#5EEAD4', 'GREEN_HOVER': '#4ADE80', 'RED_HOVER': '#FDA4AF',
}

# ── Light Theme Palette ─────────────────────────────────
_LIGHT = {
    'BG_DARK': '#D9DDE3', 'BG_BASE': '#F1F3F5', 'BG_SURFACE': '#FAFBFC',
    'BG_OVERLAY': '#FFFFFF', 'BG_ELEVATED': '#F4F6F8', 'BG_HOVER': '#E8ECEF',
    'BG_SELECTED': '#DCFCE7',
    'BORDER': '#D3D8E0', 'BORDER_FOCUS': '#059669',
    'TEXT': '#11161D', 'TEXT_DIM': '#5C6672', 'TEXT_MUTED': '#8C95A1',
    'ACCENT': '#059669', 'GREEN': '#16A34A', 'RED': '#DC2626',
    'YELLOW': '#B45309', 'PURPLE': '#7E22CE', 'CYAN': '#0E7490',
    'ORANGE': '#C2410C',
    'BTN_TEXT': '#FFFFFF',
    'ACCENT_HOVER': '#10B981', 'GREEN_HOVER': '#22C55E', 'RED_HOVER': '#EF4444',
}

# ── Accent variants (applied on top of the base palette) ─
ACCENT_THEMES = {
    'blue': {
        'label': 'Blue',
        'dark': {
            'ACCENT': '#3B82F6', 'ACCENT_HOVER': '#60A5FA',
            'BORDER_FOCUS': '#3B82F6', 'BG_SELECTED': '#0F1B33',
            'BTN_TEXT': '#FFFFFF',
        },
        'light': {
            'ACCENT': '#2563EB', 'ACCENT_HOVER': '#3B82F6',
            'BORDER_FOCUS': '#2563EB', 'BG_SELECTED': '#DBEAFE',
            'BTN_TEXT': '#FFFFFF',
        },
    },
    'emerald': {
        'label': 'Emerald',
        'dark': {
            'ACCENT': '#34D399', 'ACCENT_HOVER': '#5EEAD4',
            'BORDER_FOCUS': '#34D399', 'BG_SELECTED': '#10201A',
            'BTN_TEXT': '#04120C',
        },
        'light': {
            'ACCENT': '#059669', 'ACCENT_HOVER': '#10B981',
            'BORDER_FOCUS': '#059669', 'BG_SELECTED': '#DCFCE7',
            'BTN_TEXT': '#FFFFFF',
        },
    },
    'copper': {
        'label': 'Copper',
        'dark': {
            'ACCENT': '#E8A87C', 'ACCENT_HOVER': '#F4C2A0',
            'BORDER_FOCUS': '#E8A87C', 'BG_SELECTED': '#261B12',
            'BTN_TEXT': '#1A0E05',
        },
        'light': {
            'ACCENT': '#B45309', 'ACCENT_HOVER': '#D97706',
            'BORDER_FOCUS': '#B45309', 'BG_SELECTED': '#FEF3C7',
            'BTN_TEXT': '#FFFFFF',
        },
    },
    'mono': {
        'label': 'Mono',
        'dark': {
            'ACCENT': '#E6E8EC', 'ACCENT_HOVER': '#FFFFFF',
            'BORDER_FOCUS': '#E6E8EC', 'BG_SELECTED': '#1C2026',
            'BTN_TEXT': '#08090B',
        },
        'light': {
            'ACCENT': '#1F2937', 'ACCENT_HOVER': '#374151',
            'BORDER_FOCUS': '#1F2937', 'BG_SELECTED': '#E5E7EB',
            'BTN_TEXT': '#FFFFFF',
        },
    },
    'rose': {
        'label': 'Rose',
        'dark': {
            'ACCENT': '#FB7185', 'ACCENT_HOVER': '#FDA4AF',
            'BORDER_FOCUS': '#FB7185', 'BG_SELECTED': '#251318',
            'BTN_TEXT': '#1A0509',
        },
        'light': {
            'ACCENT': '#E11D48', 'ACCENT_HOVER': '#F43F5E',
            'BORDER_FOCUS': '#E11D48', 'BG_SELECTED': '#FFE4E6',
            'BTN_TEXT': '#FFFFFF',
        },
    },
    'red': {
        'label': 'Red',
        'dark': {
            'ACCENT': '#F87171', 'ACCENT_HOVER': '#FCA5A5',
            'BORDER_FOCUS': '#F87171', 'BG_SELECTED': '#2A1416',
            'BTN_TEXT': '#1B0606',
        },
        'light': {
            'ACCENT': '#DC2626', 'ACCENT_HOVER': '#EF4444',
            'BORDER_FOCUS': '#DC2626', 'BG_SELECTED': '#FEE2E2',
            'BTN_TEXT': '#FFFFFF',
        },
    },
}

# ── Active colors (updated by set_theme / set_accent) ────
_current_theme = 'dark'
_current_accent = 'blue'

BG_DARK      = _DARK['BG_DARK']
BG_BASE      = _DARK['BG_BASE']
BG_SURFACE   = _DARK['BG_SURFACE']
BG_OVERLAY   = _DARK['BG_OVERLAY']
BG_ELEVATED  = _DARK['BG_ELEVATED']
BG_HOVER     = _DARK['BG_HOVER']
BG_SELECTED  = _DARK['BG_SELECTED']
BORDER       = _DARK['BORDER']
BORDER_FOCUS = _DARK['BORDER_FOCUS']
TEXT         = _DARK['TEXT']
TEXT_DIM     = _DARK['TEXT_DIM']
TEXT_MUTED   = _DARK['TEXT_MUTED']
ACCENT       = _DARK['ACCENT']
GREEN        = _DARK['GREEN']
RED          = _DARK['RED']
YELLOW       = _DARK['YELLOW']
PURPLE       = _DARK['PURPLE']
CYAN         = _DARK['CYAN']
ORANGE       = _DARK['ORANGE']
BTN_TEXT     = _DARK['BTN_TEXT']
ACCENT_HOVER = _DARK['ACCENT_HOVER']
GREEN_HOVER  = _DARK['GREEN_HOVER']
RED_HOVER    = _DARK['RED_HOVER']

COLOR_READY      = GREEN
COLOR_WRONG_FILE = RED
COLOR_NOT_READY  = ACCENT
COLOR_HOST       = YELLOW

# ── Motion configuration ────────────────────────────────
MOTION_FAST = 140
MOTION_NORMAL = 200
MOTION_SLOW = 280
REDUCED_MOTION = False


def current_theme() -> str:
    return _current_theme


def current_accent() -> str:
    return _current_accent


def set_reduced_motion(enabled: bool):
    global REDUCED_MOTION
    REDUCED_MOTION = bool(enabled)


def motion_duration(ms: int) -> int:
    """Return an animation duration respecting the reduced-motion setting."""
    return 0 if REDUCED_MOTION else int(ms)


def _apply_palette():
    global BG_DARK, BG_BASE, BG_SURFACE, BG_OVERLAY, BG_ELEVATED, BG_HOVER, BG_SELECTED
    global BORDER, BORDER_FOCUS
    global TEXT, TEXT_DIM, TEXT_MUTED
    global ACCENT, GREEN, RED, YELLOW, PURPLE, CYAN, ORANGE
    global BTN_TEXT, ACCENT_HOVER, GREEN_HOVER, RED_HOVER
    global COLOR_READY, COLOR_WRONG_FILE, COLOR_NOT_READY, COLOR_HOST

    base = _DARK if _current_theme == 'dark' else _LIGHT
    variant = ACCENT_THEMES.get(_current_accent, ACCENT_THEMES['blue'])
    src = dict(base)
    src.update(variant.get(_current_theme, {}))

    BG_DARK      = src['BG_DARK']
    BG_BASE      = src['BG_BASE']
    BG_SURFACE   = src['BG_SURFACE']
    BG_OVERLAY   = src['BG_OVERLAY']
    BG_ELEVATED  = src['BG_ELEVATED']
    BG_HOVER     = src['BG_HOVER']
    BG_SELECTED  = src['BG_SELECTED']
    BORDER       = src['BORDER']
    BORDER_FOCUS = src['BORDER_FOCUS']
    TEXT         = src['TEXT']
    TEXT_DIM     = src['TEXT_DIM']
    TEXT_MUTED   = src['TEXT_MUTED']
    ACCENT       = src['ACCENT']
    GREEN        = src['GREEN']
    RED          = src['RED']
    YELLOW       = src['YELLOW']
    PURPLE       = src['PURPLE']
    CYAN         = src['CYAN']
    ORANGE       = src['ORANGE']
    BTN_TEXT     = src['BTN_TEXT']
    ACCENT_HOVER = src['ACCENT_HOVER']
    GREEN_HOVER  = src['GREEN_HOVER']
    RED_HOVER    = src['RED_HOVER']

    COLOR_READY      = GREEN
    COLOR_WRONG_FILE = RED
    COLOR_NOT_READY  = ACCENT
    COLOR_HOST       = YELLOW


def set_theme(name: str):
    global _current_theme
    _current_theme = 'light' if name == 'light' else 'dark'
    _apply_palette()


def set_accent(name: str):
    """Select an accent variant: blue | emerald | copper | mono | rose | red."""
    global _current_accent
    key = (name or 'blue').strip().lower()
    if key not in ACCENT_THEMES:
        key = 'blue'
    _current_accent = key
    _apply_palette()


def _rgba(hex_color: str, alpha: float) -> str:
    """Return an rgba() string from a #rrggbb color."""
    h = hex_color.lstrip('#')
    if len(h) == 3:
        h = ''.join(ch * 2 for ch in h)
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except (ValueError, IndexError):
        return f'rgba(52, 211, 153, {alpha})'
    return f'rgba({r}, {g}, {b}, {alpha})'


# ── Stylesheet Generator ───────────────────────────────
def get_style() -> str:
    accent_soft = _rgba(ACCENT, 0.14)
    accent_soft2 = _rgba(ACCENT, 0.24)
    shadow = _rgba('#000000', 0.45)
    return f"""
/* ── Base ── */
QWidget {{
    background-color: {BG_BASE};
    color: {TEXT};
    font-family: 'Segoe UI', 'Inter', 'Noto Sans Arabic', sans-serif;
    font-size: 13px;
}}
QDialog {{ background-color: transparent; }}
QToolTip {{
    background-color: {BG_ELEVATED};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 6px 8px;
}}

/* ── Buttons ── */
QPushButton {{
    background-color: {BG_ELEVATED};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 8px 16px;
    color: {TEXT};
    font-weight: 600;
}}
QPushButton:hover {{
    background-color: {BG_HOVER};
    border-color: {_rgba(ACCENT, 0.65)};
}}
QPushButton:pressed {{
    background-color: {BG_SURFACE};
}}
QPushButton:disabled {{
    background-color: {BG_SURFACE};
    color: {TEXT_MUTED};
    border-color: {BORDER};
}}
QPushButton:focus {{
    outline: none;
    border-color: {ACCENT};
}}

QPushButton#accentBtn {{
    background-color: {ACCENT};
    color: {BTN_TEXT};
    border: 1px solid {ACCENT};
    font-weight: 700;
}}
QPushButton#accentBtn:hover {{
    background-color: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QPushButton#accentBtn:pressed {{
    background-color: {ACCENT};
}}
QPushButton#accentBtn:disabled {{
    background-color: {BG_ELEVATED};
    color: {TEXT_MUTED};
    border-color: {BORDER};
}}
/* Compact fixed-height action buttons (e.g. Ready All / Mute All) keep the
   default 8px vertical padding from clipping descenders at 28-30px height. */
QPushButton#accentBtn[compactAction="true"],
QPushButton#dangerBtn[compactAction="true"] {{
    padding: 0px 10px;
}}
/* Compact accent chips (Room Settings accent row) so all labels fit. */
QPushButton#accentBtn[compactChip="true"],
QPushButton#plainBtn[compactChip="true"] {{
    padding: 6px 8px;
}}

QPushButton#plainBtn {{
    background-color: {BG_OVERLAY};
    color: {TEXT_DIM};
    border: 1px solid {BORDER};
}}
QPushButton#plainBtn:hover {{
    background-color: {BG_HOVER};
    color: {TEXT};
    border-color: {BORDER_FOCUS};
}}

QPushButton#ghostBtn {{
    background-color: transparent;
    color: {TEXT_DIM};
    border: 1px solid transparent;
    padding: 6px 10px;
}}
QPushButton#ghostBtn:hover {{
    background-color: {BG_OVERLAY};
    color: {TEXT};
    border-color: {BORDER};
}}
QPushButton#linkBtn {{
    background-color: transparent;
    color: {TEXT_DIM};
    border: none;
    padding: 0px 6px;
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#linkBtn:hover {{
    color: {ACCENT};
}}

QPushButton#greenBtn {{
    background-color: {GREEN};
    color: {BTN_TEXT};
    border: 1px solid {GREEN};
    font-weight: 700;
}}
QPushButton#greenBtn:hover {{
    background-color: {GREEN_HOVER};
    border-color: {GREEN_HOVER};
}}

QPushButton#dangerBtn {{
    background-color: {RED};
    color: {BTN_TEXT};
    border: 1px solid {RED};
    font-weight: 700;
}}
QPushButton#dangerBtn:hover {{
    background-color: {RED_HOVER};
    border-color: {RED_HOVER};
}}

QPushButton#readyBtn {{
    background-color: {BG_OVERLAY};
    color: {ACCENT};
    border: 2px solid {ACCENT};
    border-radius: 10px;
    font-size: 14px;
    font-weight: 700;
    padding: 9px 26px;
}}
QPushButton#readyBtn:hover {{
    background-color: {accent_soft};
}}
QPushButton#readyBtn:disabled {{
    color: {TEXT_MUTED};
    border-color: {BORDER};
    background-color: {BG_SURFACE};
}}

QPushButton#readyBtnActive {{
    background-color: {GREEN};
    color: {BTN_TEXT};
    border: 2px solid {GREEN};
    border-radius: 10px;
    font-size: 14px;
    font-weight: 700;
    padding: 9px 26px;
}}
QPushButton#readyBtnActive:hover {{
    background-color: {GREEN_HOVER};
    border-color: {GREEN_HOVER};
}}

/* ── Legacy top nav buttons (kept for compatibility) ── */
QPushButton#navBtn {{
    background-color: transparent;
    border: none;
    border-bottom: 3px solid transparent;
    border-radius: 0;
    padding: 10px 20px;
    color: {TEXT_DIM};
    font-size: 13px;
    font-weight: 600;
}}
QPushButton#navBtn:hover {{
    color: {TEXT};
    background-color: {BG_OVERLAY};
}}
QPushButton#navBtnActive {{
    background-color: transparent;
    border: none;
    border-bottom: 3px solid {ACCENT};
    border-radius: 0;
    padding: 10px 20px;
    color: {ACCENT};
    font-size: 13px;
    font-weight: 700;
}}

/* ── Sidebar navigation ── */
QPushButton#sideNavBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 9px 12px;
    color: {TEXT_DIM};
    text-align: left;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton#sideNavBtn:hover {{
    background-color: {BG_OVERLAY};
    color: {TEXT};
    border-color: {BORDER};
}}
QPushButton#sideNavBtnActive {{
    background-color: {accent_soft};
    border: 1px solid {_rgba(ACCENT, 0.35)};
    border-radius: 9px;
    padding: 9px 12px;
    color: {ACCENT};
    text-align: left;
    font-size: 13px;
    font-weight: 700;
}}
QPushButton#sideNavBtnActive:hover {{
    background-color: {accent_soft2};
}}

/* ── Small tab buttons (Chat / Activity, etc.) ── */
QPushButton#tabBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 5px 12px;
    color: {TEXT_DIM};
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#tabBtn:hover {{
    color: {TEXT};
    background-color: {BG_OVERLAY};
}}
QPushButton#tabBtnActive {{
    background-color: {accent_soft};
    border: 1px solid {_rgba(ACCENT, 0.3)};
    border-radius: 7px;
    padding: 5px 12px;
    color: {ACCENT};
    font-size: 12px;
    font-weight: 700;
}}

QPushButton#chipBtn {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 14px;
    padding: 5px 12px;
    color: {TEXT_DIM};
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#chipBtn:hover {{
    border-color: {ACCENT};
    color: {TEXT};
}}
QPushButton#chipBtnActive {{
    background-color: {accent_soft};
    border: 1px solid {_rgba(ACCENT, 0.45)};
    border-radius: 14px;
    padding: 5px 12px;
    color: {ACCENT};
    font-size: 11px;
    font-weight: 700;
}}

QPushButton#iconBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 4px;
}}
QPushButton#iconBtn:hover {{
    background-color: {BG_HOVER};
    border-color: {BORDER};
}}

/* ── Inputs ── */
QLineEdit, QSpinBox {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 9px 12px;
    color: {TEXT};
    selection-background-color: {ACCENT};
    selection-color: {BTN_TEXT};
}}
QLineEdit:hover, QSpinBox:hover {{
    border-color: {_rgba(ACCENT, 0.45)};
}}
QLineEdit:focus, QSpinBox:focus {{
    border-color: {ACCENT};
    background-color: {BG_SURFACE};
}}
QLineEdit:disabled {{
    background-color: {BG_DARK};
    color: {TEXT_MUTED};
}}
QSpinBox::up-button, QSpinBox::down-button {{
    background-color: {BG_ELEVATED};
    border: none;
    width: 16px;
}}

/* ── Text Edit ── */
QTextEdit {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 8px;
    color: {TEXT};
    selection-background-color: {ACCENT};
    selection-color: {BTN_TEXT};
}}
QTextEdit:focus {{
    border-color: {ACCENT};
}}

/* ── List Widget ── */
QListWidget {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 4px;
    outline: none;
}}
QListWidget::item {{
    padding: 6px 8px;
    border-radius: 7px;
    margin: 2px 2px;
}}
QListWidget::item:selected {{
    background-color: {BG_ELEVATED};
}}
QListWidget::item:hover {{
    background-color: {BG_HOVER};
}}

/* ── Labels ── */
QLabel {{
    color: {TEXT};
    background: transparent;
}}
QLabel#titleLabel {{
    font-size: 30px;
    font-weight: 800;
    color: {TEXT};
    letter-spacing: 0.5px;
}}
QLabel#subtitleLabel {{
    font-size: 12px;
    color: {TEXT_DIM};
}}
QLabel#sectionLabel {{
    font-size: 15px;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#infoLabel {{
    font-size: 12px;
    color: {TEXT_DIM};
}}
QLabel#fieldLabel {{
    font-size: 10px;
    font-weight: 700;
    color: {TEXT_MUTED};
    letter-spacing: 1px;
}}
QLabel#pageTitle {{
    font-size: 23px;
    font-weight: 800;
    color: {TEXT};
}}
QLabel#pageSubtitle {{
    font-size: 12px;
    color: {TEXT_DIM};
}}
QLabel#brandTitle {{
    font-size: 16px;
    font-weight: 800;
    color: {TEXT};
    letter-spacing: 0.4px;
}}
QLabel#brandSub {{
    font-size: 9px;
    font-weight: 700;
    color: {ACCENT};
    letter-spacing: 2px;
}}
QLabel#brandMark {{
    background: transparent;
    border: none;
    padding: 0;
}}
QLabel#mutedLabel {{
    color: {TEXT_DIM};
    font-size: 12px;
}}
QLabel#tinyLabel {{
    color: {TEXT_MUTED};
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
}}
QLabel#accentLabel {{
    color: {ACCENT};
    font-weight: 700;
}}
QLabel#hostPill {{
    color: {YELLOW};
    background-color: {_rgba(YELLOW, 0.13)};
    border: 1px solid {_rgba(YELLOW, 0.32)};
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.8px;
}}
QLabel#guestPill {{
    color: {TEXT_DIM};
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.8px;
}}
QLabel#onlinePill {{
    color: {GREEN};
    background-color: {_rgba(GREEN, 0.12)};
    border: 1px solid {_rgba(GREEN, 0.3)};
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 10px;
    font-weight: 700;
}}
QLabel#offlinePill {{
    color: {RED};
    background-color: {_rgba(RED, 0.12)};
    border: 1px solid {_rgba(RED, 0.3)};
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 10px;
    font-weight: 700;
}}
QLabel#bestPill {{
    color: {BTN_TEXT};
    background-color: {ACCENT};
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 9px;
    font-weight: 800;
    letter-spacing: 0.7px;
}}

/* ── Scroll Bars ── */
QScrollBar:vertical {{
    background: transparent;
    width: 7px;
    border-radius: 3px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {BG_ELEVATED};
    border-radius: 3px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: {BORDER_FOCUS};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 7px;
    border-radius: 3px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {BG_ELEVATED};
    border-radius: 3px;
    min-width: 24px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {BORDER_FOCUS};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

/* ── Context Menu ── */
QMenu {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER};
    border-radius: 9px;
    padding: 5px;
}}
QMenu::item {{
    padding: 8px 22px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background-color: {BG_ELEVATED};
    color: {TEXT};
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER};
    margin: 4px 8px;
}}

/* ── Frames / Cards ── */
QFrame#separator {{
    background-color: {BORDER};
    max-height: 1px;
}}
QFrame#card {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER};
    border-radius: 16px;
    padding: 14px;
}}
QFrame#miniCard {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 4px;
}}
QFrame#topBar {{
    background-color: {BG_SURFACE};
    border-bottom: 1px solid {BORDER};
}}
QPushButton#topIconBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 0px;
}}
QPushButton#topIconBtn:hover {{
    background-color: {BG_HOVER};
    border-color: {BORDER};
}}
QPushButton#topIconBtn:pressed {{
    background-color: {BG_OVERLAY};
}}
QPushButton#topSettingsBtn {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 0px 14px;
    color: {TEXT_DIM};
    font-size: 12px;
    font-weight: 700;
}}
QPushButton#topSettingsBtn:hover {{
    background-color: {BG_HOVER};
    border-color: {_rgba(ACCENT, 0.55)};
    color: {TEXT};
}}
QPushButton#topSettingsBtnActive {{
    background-color: {accent_soft};
    border: 1px solid {_rgba(ACCENT, 0.42)};
    border-radius: 10px;
    padding: 0px 14px;
    color: {ACCENT};
    font-size: 12px;
    font-weight: 800;
}}
QPushButton#topSettingsBtnActive:hover {{
    background-color: {accent_soft2};
    border-color: {ACCENT};
}}
QFrame#bottomBar {{
    background-color: {BG_SURFACE};
    border-top: 1px solid {BORDER};
}}
QFrame#sidebar {{
    background-color: {BG_SURFACE};
    border-right: 1px solid {BORDER};
}}
QFrame#serverListPage {{
    background: transparent;
    border: none;
}}
QFrame#serverListContainer {{
    background-color: {BG_BASE};
    border: 1px solid {BORDER};
    border-radius: 14px;
}}
QFrame#serverCard {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}
QFrame#serverCard:hover {{
    background-color: {BG_HOVER};
    border-color: {_rgba(ACCENT, 0.55)};
}}
QFrame#bestBanner {{
    background-color: {accent_soft};
    border: 1px solid {_rgba(ACCENT, 0.32)};
    border-radius: 12px;
}}
QFrame#bestBanner:hover {{
    background-color: {accent_soft2};
    border-color: {ACCENT};
}}
QFrame#sideBest {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 11px;
}}
QFrame#healthCard {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}
QFrame#metricCard {{
    background-color: {BG_BASE};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QFrame#dropOverlay {{
    background-color: {_rgba(BG_DARK, 0.86)};
    border: 2px dashed {ACCENT};
    border-radius: 16px;
}}
QFrame#toast {{
    background-color: {BG_ELEVATED};
    border: 1px solid {BORDER};
    border-radius: 11px;
}}
QFrame#dialogCard {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER};
    border-radius: 16px;
}}
QFrame#paletteFrame {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER};
    border-radius: 14px;
}}
QFrame#paletteItem {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
}}
QFrame#paletteItem:hover, QFrame#paletteItem[active="true"] {{
    background-color: {BG_ELEVATED};
    border-color: {_rgba(ACCENT, 0.4)};
}}
QFrame#scanProgressWidget {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}
QFrame#loadingFrame {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER};
    border-radius: 16px;
}}
QFrame#inviteQrBox {{
    background-color: #FFFFFF;
    border-radius: 14px;
    border: 1px solid {BORDER};
}}
QFrame#card QFrame#card, QFrame#card QFrame#miniCard {{
    background-color: {BG_OVERLAY};
}}
QFrame#roomCard {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER};
    border-radius: 16px;
    padding: 0px;
}}
QFrame#roomCard QFrame#miniCard {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 0px;
}}
QFrame#settingsCard {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER};
    border-radius: 16px;
    padding: 0px;
}}
QFrame#settingsCard QFrame#miniCard {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 0px;
}}
QFrame#settingsNav {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER};
    border-radius: 16px;
    padding: 0px;
}}
QPushButton#settingsNavBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 0px 12px;
    color: {TEXT_DIM};
    text-align: left;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton#settingsNavBtn:hover {{
    background-color: {BG_OVERLAY};
    color: {TEXT};
    border-color: {BORDER};
}}
QPushButton#settingsNavBtnActive {{
    background-color: {accent_soft};
    border: 1px solid {_rgba(ACCENT, 0.35)};
    border-radius: 10px;
    padding: 0px 12px;
    color: {ACCENT};
    text-align: left;
    font-size: 13px;
    font-weight: 800;
}}
QPushButton#settingsNavBtnActive:hover {{
    background-color: {accent_soft2};
}}
QPushButton#tokenChipBtn {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 2px 10px;
    color: {TEXT_DIM};
    text-align: left;
    font-size: 11px;
    font-weight: 600;
    font-family: 'Cascadia Mono', 'Consolas', monospace;
}}
QPushButton#tokenChipBtn:hover {{
    background-color: {BG_HOVER};
    border-color: {ACCENT};
    color: {TEXT};
}}
QWidget#hostForm QLineEdit, QWidget#hostForm QSpinBox {{
    padding: 6px 10px;
}}
QWidget#pagePane, QWidget#recentTokensBox {{
    background: transparent;
}}
QLabel#inviteTip {{
    font-size: 11px;
    color: {TEXT_DIM};
}}

/* ── Splitter ── */
QSplitter::handle {{
    background: {BORDER};
}}
QSplitter::handle:hover {{
    background: {ACCENT};
}}

/* ── Table Widget (legacy support) ── */
QTableWidget {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 10px;
    gridline-color: transparent;
    selection-background-color: {BG_ELEVATED};
    outline: none;
    font-size: 12px;
    alternate-background-color: {BG_HOVER};
}}
QTableWidget::item {{
    padding: 4px 8px;
    border: none;
}}
QTableWidget::item:selected {{
    background-color: {BG_ELEVATED};
    color: {TEXT};
}}
QHeaderView::section {{
    background-color: {BG_SURFACE};
    color: {TEXT_DIM};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 6px 8px;
    font-weight: 700;
    font-size: 11px;
}}

/* ── CheckBox ── */
QCheckBox {{
    spacing: 8px;
}}
QCheckBox::indicator {{
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 2px solid {BORDER};
    background: {BG_OVERLAY};
}}
QCheckBox::indicator:checked {{
    background: {ACCENT};
    border-color: {ACCENT};
}}
QCheckBox::indicator:hover {{
    border-color: {ACCENT};
}}

/* ── Toggle Buttons ── */
QPushButton#toggleOff {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 7px 14px;
    color: {TEXT_DIM};
    font-weight: 600;
    font-size: 12px;
}}
QPushButton#toggleOff:hover {{
    border-color: {ACCENT};
    color: {TEXT};
}}
QPushButton#toggleOn {{
    background-color: {accent_soft};
    border: 1px solid {ACCENT};
    border-radius: 8px;
    padding: 7px 14px;
    color: {ACCENT};
    font-weight: 700;
    font-size: 12px;
}}
QPushButton#toggleOn:hover {{
    background-color: {accent_soft2};
}}

/* ── Mode Selector Buttons ── */
QPushButton#modeBtn {{
    background-color: transparent;
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 7px 18px;
    color: {TEXT_DIM};
    font-weight: 600;
    font-size: 12px;
}}
QPushButton#modeBtn:hover {{
    background-color: {BG_HOVER};
    color: {TEXT};
    border-color: {ACCENT};
}}
QPushButton#modeBtnActive {{
    background-color: {ACCENT};
    border: 1px solid {ACCENT};
    border-radius: 6px;
    padding: 7px 18px;
    color: {BTN_TEXT};
    font-weight: 700;
    font-size: 12px;
}}
QPushButton#modeBtnActive:hover {{
    background-color: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}

/* ── Command Palette ── */
QLineEdit#paletteSearch {{
    background-color: transparent;
    border: none;
    border-bottom: 1px solid {BORDER};
    border-radius: 0;
    padding: 12px 14px;
    font-size: 15px;
    color: {TEXT};
}}
QLineEdit#paletteSearch:focus {{
    border-bottom: 1px solid {ACCENT};
}}
QListWidget#paletteList {{
    background-color: transparent;
    border: none;
    padding: 6px;
}}

/* ── Progress / Slider (future-proofing) ── */
QProgressBar {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 6px;
    text-align: center;
    color: {TEXT_DIM};
}}
QProgressBar::chunk {{
    background-color: {ACCENT};
    border-radius: 5px;
}}

/* ── Refresh / star / invite icon buttons ── */
QPushButton#refreshBtn {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 0px;
}}
QPushButton#refreshBtn:hover {{
    background-color: {BG_HOVER};
    border-color: {_rgba(ACCENT, 0.55)};
}}
QPushButton#refreshBtn:pressed {{
    background-color: {accent_soft};
    border-color: {ACCENT};
}}
QPushButton#starBtn, QPushButton#starBtnActive {{
    background-color: transparent;
    border: none;
    padding: 2px;
    font-size: 17px;
    font-weight: 700;
}}
QPushButton#starBtn {{
    color: {TEXT_MUTED};
}}
QPushButton#starBtn:hover {{
    color: {YELLOW};
}}
QPushButton#starBtnActive {{
    color: {YELLOW};
}}
QPushButton#inviteBtn {{
    background-color: {accent_soft};
    color: {ACCENT};
    border: 1px solid {_rgba(ACCENT, 0.38)};
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 700;
}}
QPushButton#inviteBtn:hover {{
    background-color: {accent_soft2};
    border-color: {ACCENT};
}}

/* ── Room panels / tabs / chat ── */
QFrame#chatPanel, QFrame#usersPanel, QFrame#sidePanel {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER};
    border-radius: 14px;
}}
QFrame#chatPanel QTextEdit, QFrame#usersPanel QListWidget {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QTextEdit#chatBox, QTextEdit#activityBox {{
    background-color: {BG_OVERLAY};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 8px;
}}
QLabel#roomTitle {{
    font-size: 16px;
    font-weight: 800;
    color: {TEXT};
}}
QLabel#roomStatusPill {{
    color: {GREEN};
    background-color: {_rgba(GREEN, 0.12)};
    border: 1px solid {_rgba(GREEN, 0.3)};
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 10px;
    font-weight: 700;
}}
QFrame#dropOverlay {{
    background-color: {_rgba(BG_DARK, 0.9)};
    border: 2px dashed {ACCENT};
    border-radius: 16px;
}}
QFrame#dropOverlay QLabel {{
    background: transparent;
}}

/* ── Compact mode (descendants of a widget with compact=true) ── */
QWidget[compact="true"] QPushButton {{
    padding: 5px 12px;
}}
QWidget[compact="true"] QLineEdit, QWidget[compact="true"] QSpinBox {{
    padding: 6px 10px;
}}
QWidget[compact="true"] QLabel#pageTitle {{
    font-size: 19px;
}}
QWidget[compact="true"] QLabel#sectionLabel {{
    font-size: 13px;
}}
QWidget[compact="true"] QFrame#card {{
    padding: 10px;
}}
QWidget[compact="true"] QFrame#serverCard {{
    border-radius: 10px;
}}
QWidget[compact="true"] QListWidget::item {{
    padding: 3px 6px;
}}
QWidget[compact="true"] QPushButton#topIconBtn {{
    padding: 0px;
}}
QWidget[compact="true"] QPushButton#topSettingsBtn,
QWidget[compact="true"] QPushButton#topSettingsBtnActive {{
    padding: 0px 12px;
}}
QWidget[compact="true"] QPushButton#settingsNavBtn,
QWidget[compact="true"] QPushButton#settingsNavBtnActive {{
    padding: 0px 10px;
}}
QWidget[compact="true"] QPushButton#tokenChipBtn {{
    padding: 2px 8px;
    font-size: 10px;
}}
QWidget[compact="true"] QPushButton#refreshBtn {{
    padding: 0px;
}}
QWidget[compact="true"] QPushButton#starBtn,
QWidget[compact="true"] QPushButton#starBtnActive {{
    padding: 2px;
}}
"""


_apply_palette()
DARK_STYLE = get_style()
LIGHT_STYLE = DARK_STYLE
