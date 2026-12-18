# SyncWatch Core

from .lazy_compat import install as _install_lazy_compat

_install_lazy_compat()

from .servers_manager import ServersManager
