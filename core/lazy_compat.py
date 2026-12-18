"""
Python 3.15 / PySide6 lazy-import compatibility.

Python 3.15 implements PEP 810 lazy imports. A few standard-library modules
(most notably ``concurrent.futures``) bind names such as ``ThreadPoolExecutor``
with ``lazy from ... import ...``. After PySide6/shiboken6 is loaded, normal
module attribute lookup can stop reifying those bindings, leaving
``asyncio`` with an unresolved ``lazy_import`` placeholder and raising
``TypeError: 'lazy_import' object is not callable`` when a connection is made.

This helper resolves any placeholders that already exist through the base
``types.ModuleType.__getattribute__`` slot, then disables lazy imports for
modules imported later in this process. It is a no-op on Python versions
without PEP 810 lazy imports.
"""
from __future__ import annotations

import sys
import types

_installed = False


def _disable_lazy_imports(*_args) -> bool:
    return False


def _resolve_existing_lazy_imports() -> None:
    lazy_type = getattr(types, "LazyImportType", None)
    if lazy_type is None:
        return

    module_getattribute = types.ModuleType.__getattribute__
    for module in list(sys.modules.values()):
        try:
            module_dict = module.__dict__
        except Exception:
            continue
        if not isinstance(module_dict, dict):
            continue
        for name, value in list(module_dict.items()):
            if not isinstance(value, lazy_type):
                continue
            try:
                # Normal module attribute access no longer reifies placeholders
                # after shiboken6 is loaded, but the base C slot still does.
                resolved = module_getattribute(module, name)
            except Exception:
                # Fall back to the placeholder's own resolver if needed.
                try:
                    resolved = value.resolve()
                except Exception:
                    continue
            if module_dict.get(name) is value:
                module_dict[name] = resolved


def install() -> None:
    """Repair and prevent Python 3.15 lazy-import breakage (idempotent)."""
    global _installed
    if _installed:
        return
    _installed = True

    if not hasattr(types, "LazyImportType"):
        return

    # Prevent lazy imports declared by modules loaded from now on before we
    # start resolving existing placeholders (resolution may import modules).
    if sys.get_lazy_imports_filter() is not _disable_lazy_imports:
        sys.set_lazy_imports_filter(_disable_lazy_imports)

    _resolve_existing_lazy_imports()
