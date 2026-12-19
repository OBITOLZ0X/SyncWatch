"""Windows-only native title-bar helpers."""
import ctypes
import sys
from ctypes import wintypes

_WM_SETICON = 0x0080
_ICON_SMALL = 0
_blank_icon = None


def _get_blank_icon():
    """Lazily build a fully transparent monochrome HICON (kept alive)."""
    global _blank_icon
    if _blank_icon is not None:
        return _blank_icon
    user32 = ctypes.windll.user32
    size = 16
    stride = (((size + 7) // 8) + 1) & ~1  # WORD-aligned monochrome row
    nbytes = stride * size
    and_mask = ctypes.create_string_buffer(b"\xff" * nbytes, nbytes)
    xor_mask = ctypes.create_string_buffer(b"\x00" * nbytes, nbytes)
    user32.CreateIcon.restype = wintypes.HICON
    user32.CreateIcon.argtypes = [
        wintypes.HINSTANCE, ctypes.c_int, ctypes.c_int,
        wintypes.BYTE, wintypes.BYTE, ctypes.c_char_p, ctypes.c_char_p,
    ]
    _blank_icon = user32.CreateIcon(None, size, size, 1, 1, and_mask, xor_mask)
    return _blank_icon


def clear_title_bar_icon(widget) -> None:
    """Hide the native title-bar icon, keeping minimize/maximize/close."""
    if sys.platform != "win32":
        return
    try:
        hicon = _get_blank_icon()
        if not hicon:
            return
        user32 = ctypes.windll.user32
        user32.SendMessageW.restype = ctypes.c_ssize_t
        user32.SendMessageW.argtypes = [
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
        ]
        user32.SendMessageW(
            wintypes.HWND(int(widget.winId())), _WM_SETICON, _ICON_SMALL, hicon
        )
    except Exception:
        pass
