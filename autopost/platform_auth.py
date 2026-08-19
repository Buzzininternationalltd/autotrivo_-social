"""AutoTrivo platform login + per-tool license gating.

AutoTrivo Social is Tool #2 on the AutoTrivo platform. Before the dashboard opens
the operator signs in with their AutoTrivo account, and we verify they hold an
ACTIVE subscription for this tool via the per-tool license API:

    POST /api/auth/login              -> { token, user }
    GET  /api/tools                   -> resolve this tool's id by name
    GET  /api/tools/:toolId/license   -> { active, expiry_date, plan_name, limits, ... }

Only an active license lets the app run. The session token is cached locally and
re-verified online on each launch.
"""

import json
import os

import requests

API_URL = "https://backend.autotrivo.com/api"
TOOL_NAME = "AutoTrivo Social"
REQUEST_TIMEOUT = 20


def _session_path(root_dir):
    return os.path.join(root_dir, "data", "session.json")


def load_session(root_dir):
    try:
        with open(_session_path(root_dir), "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def save_session(root_dir, session):
    os.makedirs(os.path.join(root_dir, "data"), exist_ok=True)
    with open(_session_path(root_dir), "w", encoding="utf-8") as fh:
        json.dump(session, fh)


def clear_session(root_dir):
    try:
        os.remove(_session_path(root_dir))
    except OSError:
        pass


def resolve_tool_id(token=None):
    """Find this tool's id by name from the public tools list."""
    headers = {"Authorization": "Bearer " + token} if token else {}
    resp = requests.get(API_URL + "/tools", headers=headers, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    for tool in resp.json().get("data", []):
        if str(tool.get("name", "")).strip().lower() == TOOL_NAME.lower():
            return tool.get("id")
    return None


def check_license(token, tool_id):
    """Return the license dict for this tool, or None if the request failed."""
    try:
        resp = requests.get(
            "{0}/tools/{1}/license".format(API_URL, tool_id),
            headers={"Authorization": "Bearer " + token},
            timeout=REQUEST_TIMEOUT,
        )
    except requests.RequestException:
        return None
    if resp.status_code != 200:
        return None
    try:
        return resp.json().get("data")
    except ValueError:
        return None


def login(email, password):
    """Sign in and verify the AutoTrivo Social license.

    Returns (session, license) on success. Raises ValueError with a user-facing
    message on any failure (bad credentials, no plan, server unreachable...).
    """
    try:
        resp = requests.post(
            API_URL + "/auth/login",
            json={"email": email, "password": password},
            timeout=REQUEST_TIMEOUT,
        )
    except requests.RequestException:
        raise ValueError("Cannot reach the AutoTrivo server. Check your internet connection.")

    data = {}
    try:
        data = resp.json()
    except ValueError:
        pass

    if resp.status_code != 200:
        raise ValueError(data.get("message") or "Login failed. Check your email and password.")

    token = data.get("token")
    user = data.get("user", {}) or {}
    if not token:
        raise ValueError("Login failed (no token returned).")

    try:
        tool_id = resolve_tool_id(token)
    except requests.RequestException:
        raise ValueError("Cannot reach the AutoTrivo server. Check your internet connection.")
    if not tool_id:
        raise ValueError("The '%s' tool is not available on this account." % TOOL_NAME)

    lic = check_license(token, tool_id)
    if lic is None:
        raise ValueError("Could not verify your license. Please try again.")
    if not lic.get("active"):
        raise ValueError(
            "You don't have an active %s plan.\nBuy or renew it in your AutoTrivo dashboard, then sign in again."
            % TOOL_NAME
        )

    session = {"token": token, "user": user, "tool_id": tool_id, "email": email}
    return session, lic


def verify(session):
    """Re-check a saved session's license online. Returns the license dict if the
    subscription is still active, otherwise None (expired / revoked / offline)."""
    if not session or not session.get("token") or not session.get("tool_id"):
        return None
    lic = check_license(session["token"], session["tool_id"])
    if lic and lic.get("active"):
        return lic
    return None
