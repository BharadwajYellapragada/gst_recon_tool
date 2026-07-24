"""
Entry point for the new pywebview-based UI (in development, alongside the
existing Tkinter app at ../main.py -> app/gui.py, which this does not touch).

Run during development with:  python webapp/main.py   (from the project root)
"""
import ctypes
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import webview  # noqa: E402

from webapp.api import Api, set_main_window  # noqa: E402

APP_TITLE = "GST Reconciliation Tool"
APP_USER_MODEL_ID = "GSTReconciliationTool.WebApp.1"


def _set_app_user_model_id():
    """Without this, Windows falls back to grouping this window's taskbar
    button under python.exe's own identity when run unfrozen (`python
    webapp/main.py`) -- which also makes the taskbar (not the title bar,
    that one already respects webview.start(icon=...)) show python.exe's
    generic icon instead of ours, even though window.Icon is set correctly.
    Giving the process its own explicit AppUserModelID fixes the taskbar
    icon/grouping; harmless once packaged as its own .exe (PyInstaller sets
    this implicitly then), so it's safe to always call."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def _web_dir():
    """Location of the web/ frontend assets, whether running from source or a
    future frozen build (bundled data lands in sys._MEIPASS)."""
    if getattr(sys, "frozen", False):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(__file__)
    return os.path.join(base, "web")


def _icon_path():
    base = sys._MEIPASS if getattr(sys, "frozen", False) else os.path.join(os.path.dirname(__file__), "..")
    path = os.path.join(base, "assets", "icon.ico")
    return path if os.path.exists(path) else None


def _open_window(api, title):
    """Shared window-construction step for both the first window and every
    later "open in new window" window -- same size/chrome for all of them."""
    index_path = os.path.join(_web_dir(), "index.html")
    window = webview.create_window(
        title,
        index_path,
        js_api=api,
        width=1360,
        height=860,
        min_size=(1080, 660),
        maximized=True,
        background_color="#f7f8fa",
    )
    api.set_window(window)
    return window


def _open_client_window(client_id, client_name):
    """Api.open_client_window()'s callback: opens an additional OS window
    landed directly on one client's workspace (see Api._initial_client_id),
    so multiple clients can be worked on side by side. pywebview supports
    calling create_window() from any thread once webview.start() is already
    running, which is the case here (this always fires from a running
    window's js_api call)."""
    api = Api(initial_client_id=client_id)
    api.set_window_opener(_open_client_window)
    title = f"{APP_TITLE} — {client_name}" if client_name else APP_TITLE
    _open_window(api, title)


def main():
    _set_app_user_model_id()
    api = Api()
    api.set_window_opener(_open_client_window)
    window = _open_window(api, APP_TITLE)
    set_main_window(window)
    # private_mode=False: pywebview defaults to an incognito-style profile
    # that wipes localStorage on every restart, which would silently reset
    # the saved theme preference (and anything else stored there) each time
    # the app is reopened. Off by default in most pywebview example code
    # precisely because most demos don't need persistence -- this app does.
    webview.start(icon=_icon_path(), private_mode=False)


if __name__ == "__main__":
    main()
