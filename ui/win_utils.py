"""Small Windows-only window helpers."""
import ctypes
import sys
from ctypes import POINTER, WINFUNCTYPE, byref, c_ubyte, c_ulong, c_ushort, c_void_p
from ctypes import wintypes


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", c_ushort),
        ("Data3", c_ushort),
        ("Data4", c_ubyte * 8),
    ]


# CLSID_TaskbarList / IID_ITaskbarList
_CLSID_TASKBAR_LIST = _GUID(
    0x56FDF344, 0xFD6D, 0x11D0,
    (c_ubyte * 8)(0x95, 0x8A, 0x00, 0x60, 0x97, 0xC9, 0xA0, 0x90),
)
_IID_TASKBAR_LIST = _GUID(
    0x56FDF342, 0xFD6D, 0x11D0,
    (c_ubyte * 8)(0x95, 0x8A, 0x00, 0x60, 0x97, 0xC9, 0xA0, 0x90),
)


def hide_from_taskbar(widget) -> None:
    """Remove a top-level window's button from the Windows taskbar.

    DirectShow-style ITaskbarList::DeleteTab is used because Qt's ``Tool``
    flag alone still leaves a button on Windows 11.  No-op elsewhere/failures.
    """
    if sys.platform != "win32":
        return
    try:
        ole32 = ctypes.windll.ole32
        ole32.CoInitialize(None)
        obj = c_void_p()
        hr = ole32.CoCreateInstance(
            byref(_CLSID_TASKBAR_LIST), None, 1,
            byref(_IID_TASKBAR_LIST), byref(obj),
        )
        if hr != 0 or not obj.value:
            return
        vtable = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
        _hr_init = WINFUNCTYPE(ctypes.c_long, c_void_p)(vtable[3])(obj)
        WINFUNCTYPE(ctypes.c_long, c_void_p, wintypes.HWND)(vtable[5])(
            obj, wintypes.HWND(int(widget.winId()))
        )
        WINFUNCTYPE(c_ulong, c_void_p)(vtable[2])(obj)
    except Exception:
        pass
