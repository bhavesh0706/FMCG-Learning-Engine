"""
Talks to the iAppsControl backend (the central user / role / menu manager HRMS also uses).

Signs in as the service account (IAC_SERVICE_USER / IAC_SERVICE_PASSWORD, see config.py)
and keeps its token until iAppsControl refuses it, then signs in again once.

Only these iAppsControl APIs are used:
  POST   /api/auth/login                                    service account sign-in
  GET    /api/users                                         find an existing user
  GET    /api/users/{record_no}                             check a linked user still exists
  POST   /api/users                                         create a user (never updated or deleted:
                                                            the account is shared with HRMS)
  GET    /api/user-role-permissions/lov/applications        the FMCG application's record number
  GET    /api/user-role-permissions/lov/roles?applId=FMCG   the FMCG roles
  GET    /api/associations/user-app-permissions/{user}      a user's applications
  POST   /api/associations/user-app-permission              give a user the FMCG application
  DELETE /api/associations/detail/{id}                      remove it (only FMCG rows)
  GET    /api/user-role-permissions/{user}                  a user's roles
  POST   /api/user-role-permissions/bulk                    give a role
  PUT    /api/user-role-permissions/{id}                    make a role active / inactive
  DELETE /api/user-role-permissions/{id}                    remove a role (only FMCG roles)
"""

from __future__ import annotations

import threading
from typing import Any, Optional

import httpx

from app import config

TIMEOUT = httpx.Timeout(15.0, connect=5.0)
# Permission lookups happen while someone signs in or opens a page: they must never keep a person
# waiting, so they give up quickly (the last known answer is used instead).
FAST_TIMEOUT = httpx.Timeout(3.0, connect=1.0)


class IacError(RuntimeError):
    """iAppsControl could not be reached, or refused or failed a request."""

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


def _message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        body = None
    text = body.get("message") if isinstance(body, dict) else None
    return text or (response.text or "").strip()[:200] or response.reason_phrase


class IacClient:
    def __init__(self, base_url: str, user: str, password: str, app_id: str,
                 transport: Optional[httpx.BaseTransport] = None):
        self.base_url = base_url.rstrip("/")
        self.user = user
        self.password = password
        self.app_id = app_id
        self._transport = transport  # tests pass a fake iAppsControl
        self._token: Optional[str] = None
        self._lock = threading.Lock()

    # ---------------- plumbing ----------------

    def _http(self, timeout: Optional[httpx.Timeout] = None) -> httpx.Client:
        return httpx.Client(base_url=self.base_url, timeout=timeout or TIMEOUT, transport=self._transport)

    def _login(self, timeout: Optional[httpx.Timeout] = None) -> str:
        try:
            with self._http(timeout) as http:
                r = http.post("/api/auth/login", json={"USER_ID": self.user, "password": self.password})
        except httpx.HTTPError as e:
            raise IacError(f"iAppsControl can't be reached at {self.base_url} ({type(e).__name__}).") from None
        if r.status_code != 200:
            raise IacError(f"The service account {self.user} could not sign in to iAppsControl: {_message(r)}",
                           r.status_code)
        token = (r.json() or {}).get("token")
        if not token:
            raise IacError("iAppsControl signed the service account in but sent no token.")
        return token

    def _token_now(self, renew: bool = False, timeout: Optional[httpx.Timeout] = None) -> str:
        with self._lock:
            if renew or not self._token:
                self._token = self._login(timeout)
            return self._token

    def request(self, method: str, path: str, *, ok=(200, 201), timeout: Optional[httpx.Timeout] = None,
                **kwargs) -> Any:
        """One API call; signs in again once if the token was refused. Returns the JSON body.
        timeout: FAST_TIMEOUT for lookups someone is waiting on (default: TIMEOUT)."""
        for attempt in (0, 1):
            token = self._token_now(renew=attempt == 1, timeout=timeout)
            try:
                with self._http(timeout) as http:
                    r = http.request(method, path, headers={"Authorization": f"Bearer {token}"}, **kwargs)
            except httpx.HTTPError as e:
                raise IacError(f"iAppsControl can't be reached at {self.base_url} ({type(e).__name__}).") from None
            if r.status_code == 401 and attempt == 0:
                continue  # token expired: sign in again
            if r.status_code not in ok:
                raise IacError(f"iAppsControl {method} {path} answered {r.status_code}: {_message(r)}", r.status_code)
            if not r.content:
                return None
            try:
                return r.json()
            except ValueError:
                return None
        raise IacError("iAppsControl keeps refusing the service account's token.", 401)

    # ---------------- users ----------------

    def list_users(self) -> list[dict]:
        return self.request("GET", "/api/users") or []

    def get_user(self, record_no: int) -> Optional[dict]:
        try:
            return self.request("GET", f"/api/users/{int(record_no)}")
        except IacError as e:
            if e.status == 404:
                return None
            raise

    def create_user(self, *, user_id: str, name: str, password: str, email: Optional[str],
                    mobile: Optional[str]) -> Optional[int]:
        """Creates the user; returns its RECORD_NO when iAppsControl sends it (newer versions do)."""
        body = self.request("POST", "/api/users", json={
            "USER_ID": user_id, "USER_NAME": name, "PASSWORD": password,
            "EMAIL": email or None, "MOBILE_NO": mobile or None,
            "USER_STATUS": "ACTIVE", "role": "REQUESTER",  # iAppsControl's own default label for a user
        })
        record_no = (body or {}).get("RECORD_NO") if isinstance(body, dict) else None
        return int(record_no) if record_no else None

    # Every field iAppsControl's PUT /api/users/record/:id writes: a field left out is set to NULL.
    _USER_FIELDS = ("USER_NAME", "EMP_ID", "EMAIL", "PHONE", "MOBILE_NO", "ORG_ID", "ORG_NAME", "role",
                    "USER_VALID_FROM_DT", "USER_VALID_TO_DT")

    def set_user_status(self, account: dict, status: str) -> None:
        """Sets USER_STATUS, sending every other field back exactly as get_user() returned it.
        Callers only use this on accounts without validity dates (dates would come back in a
        different format and be shifted)."""
        body = {k: account.get(k) for k in self._USER_FIELDS}
        body["USER_STATUS"] = status
        self.request("PUT", f"/api/users/record/{int(account['RECORD_NO'])}", json=body)

    # ---------------- permissions (phase 2) ----------------

    def app_functions(self, timeout: Optional[httpx.Timeout] = None) -> list[dict]:
        """Every action defined for the FMCG application (API_ENDPOINT, HTTP_METHOD,
        PERMISSION_CODE, MENU_NAME): what iAppsControl controls."""
        return self.request("GET", "/api/menu-functions/by-appl", params={"applId": self.app_id},
                            timeout=timeout) or []

    def app_menus(self, timeout: Optional[httpx.Timeout] = None) -> list[dict]:
        """Every active FMCG menu (Menu Management): MENU_NAME, MENU_DISP_TEXT, MENU_ORDER_SEQ,
        MENU_UI_TYPE, MENU_UI_ICON, PARENT_MENU_ID (the parent's RECORD_NO), ROUTE_URI."""
        out = self.request("GET", "/api/menus", params={"applId": self.app_id, "status": "ACTIVE",
                                                       "page": 1, "limit": 1000}, timeout=timeout) or {}
        return out.get("data") or [] if isinstance(out, dict) else list(out)

    def user_access(self, record_no: int, timeout: Optional[httpx.Timeout] = None) -> dict:
        """One user's FMCG roles, menus and actions (services), from their roles and direct grants."""
        return self.request("GET", f"/api/user-access/{int(record_no)}/{self.app_id}", timeout=timeout) or {}

    # ---------------- the FMCG application ----------------

    def app_record_no(self) -> int:
        for row in self.request("GET", "/api/user-role-permissions/lov/applications") or []:
            if str(row.get("APPL_ID") or "").upper() == self.app_id.upper():
                return int(row["RECORD_NO"])
        raise IacError(f"iAppsControl has no application with the ID {self.app_id}.")

    def app_roles(self) -> dict[str, int]:
        """{role name: role RECORD_NO} for the FMCG application (active roles)."""
        rows = self.request("GET", "/api/user-role-permissions/lov/roles", params={"applId": self.app_id}) or []
        return {str(r["APPL_ROLE_NAME"]): int(r["RECORD_NO"]) for r in rows}

    def user_apps(self, user_record_no: int) -> list[dict]:
        return self.request("GET", f"/api/associations/user-app-permissions/{int(user_record_no)}") or []

    def add_user_app(self, user_record_no: int, app_record_no: int) -> None:
        # 409 = the user already has the application: fine.
        self.request("POST", "/api/associations/user-app-permission", ok=(200, 201, 409), json={
            "ASS_OBJ_RECORD_NO": int(user_record_no), "REF_OBJ_RECORD_NO": int(app_record_no), "STATUS": "ACTIVE",
        })

    def remove_association(self, detail_record_no: int) -> None:
        self.request("DELETE", f"/api/associations/detail/{int(detail_record_no)}", ok=(200, 404))

    # ---------------- roles ----------------

    def user_roles(self, user_record_no: int) -> list[dict]:
        return self.request("GET", f"/api/user-role-permissions/{int(user_record_no)}") or []

    def add_user_role(self, user_record_no: int, role_record_no: int, status: str) -> None:
        self.request("POST", "/api/user-role-permissions/bulk", json={
            "userRecordNo": int(user_record_no), "roleRecordNos": [int(role_record_no)], "status": status,
        })

    def set_user_role_status(self, detail_record_no: int, status: str) -> None:
        self.request("PUT", f"/api/user-role-permissions/{int(detail_record_no)}", json={"status": status})

    def remove_user_role(self, detail_record_no: int) -> None:
        self.request("DELETE", f"/api/user-role-permissions/{int(detail_record_no)}", ok=(200, 404))


_client: Optional[IacClient] = None
_client_lock = threading.Lock()


def client() -> IacClient:
    """The shared client, built from backend/.env (config.IAC_*)."""
    global _client
    with _client_lock:
        if _client is None:
            _client = IacClient(config.IAC_BASE_URL, config.IAC_SERVICE_USER, config.IAC_SERVICE_PASSWORD,
                                config.IAC_APP_ID)
        return _client


def set_client(value: Optional[IacClient]) -> None:
    """Tests: use a client that talks to a fake iAppsControl."""
    global _client
    with _client_lock:
        _client = value
