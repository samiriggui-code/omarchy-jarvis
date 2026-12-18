"""jarvis_core.auth — User Manager + SQLAlchemy (§10.1)."""

from typing import TYPE_CHECKING, Any

from .models import AuthSession, Role, User, ROLE_PERMISSIONS
from .db import default_db_path, default_data_dir

if TYPE_CHECKING:
    from .service import AuthService
    from .user_manager import UserManager

# UserManager et AuthService chargent SQLAlchemy (~0,25 s) : importés au premier usage (cahier des charges §5.6,
# étage 4). Le DesktopCore n'en a pas besoin au démarrage ; la voix ne lit que les dossiers de profils (.db).
_DIFFERES = {"UserManager": ".user_manager", "AuthService": ".service"}


def __getattr__(name: str) -> Any:
    if name in _DIFFERES:
        import importlib

        value = getattr(importlib.import_module(_DIFFERES[name], __name__), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "AuthService",
    "AuthSession",
    "Role",
    "User",
    "UserManager",
    "ROLE_PERMISSIONS",
    "default_db_path",
    "default_data_dir",
]
