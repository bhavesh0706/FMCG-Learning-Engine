"""
The role one request runs with.

Normally that is the account's own role. When iAppsControl gives a survey person an admin page
(services/iappscontrol_permissions.py, IAC_PERMISSIONS=enforce), the requests of that page run as
"admin", so the page shows them what it shows an admin. The access middleware (api/access.py) sets
this for the one request; it never changes the account itself.

Checks that read a role from a User object use role_of(user) instead of user.role. Checks that read
the per-request account (api/ownership.py, services/recording_access.py) see role "admin" already.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Optional

# The ShelfVoice user id acting as admin during this request, or None.
acting_admin: ContextVar[Optional[int]] = ContextVar("acting_admin", default=None)


def role_of(user) -> Optional[str]:
    """The role this user has in the current request."""
    if user is None:
        return None
    role = getattr(user, "role", None)
    if role != "client" and acting_admin.get() is not None and acting_admin.get() == getattr(user, "id", None):
        return "admin"
    return role
