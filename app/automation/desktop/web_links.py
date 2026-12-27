"""Open user-requested links in the normal browser without reading its session."""

from __future__ import annotations

import os
import sys
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import unquote_plus, urlsplit

from app.core.privacy import contains_likely_secret, is_sensitive_path


def open_web_page(url: str) -> dict[str, Any]:
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            return {"success": False, "error": "Only ordinary HTTP/HTTPS links are supported."}
        if contains_likely_secret(unquote_plus(url)):
            return {"success": False, "error": "This link may contain a credential."}
        if not webbrowser.open(url, new=2):
            return {"success": False, "error": "The default browser could not be opened."}
        return {"success": True}
    except (OSError, ValueError, webbrowser.Error):
        return {"success": False, "error": "The browser could not open this link."}


def open_folder(path: str) -> dict[str, Any]:
    try:
        folder = Path(path).expanduser()
        if is_sensitive_path(str(folder)) or not folder.is_dir():
            return {"success": False, "error": "That folder is unavailable or protected."}
        if sys.platform != "win32":
            return {"success": False, "error": "Folder opening is supported on Windows."}
        os.startfile(str(folder.resolve()))  # type: ignore[attr-defined]
        return {"success": True}
    except OSError:
        return {"success": False, "error": "Could not open that folder."}
