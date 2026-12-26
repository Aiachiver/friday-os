"""Explicit, task-local permission for data-bearing network requests."""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from enum import StrEnum
from ipaddress import ip_address
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit


class CloudScope(StrEnum):
    NONE = "none"
    TEXT = "text"
    PHOTO = "photo"


_scope: ContextVar[CloudScope] = ContextVar("friday_cloud_scope", default=CloudScope.NONE)
_voice_allowed: ContextVar[bool] = ContextVar("friday_online_voice", default=False)


@contextmanager
def cloud_permission(scope: CloudScope) -> Iterator[None]:
    token = _scope.set(scope)
    try:
        yield
    finally:
        _scope.reset(token)


def cloud_scope() -> CloudScope:
    return _scope.get()


def allows_cloud(*, has_images: bool) -> bool:
    return _scope.get() == (CloudScope.PHOTO if has_images else CloudScope.TEXT)


@contextmanager
def online_voice_permission(enabled: bool) -> Iterator[None]:
    token = _voice_allowed.set(enabled)
    try:
        yield
    finally:
        _voice_allowed.reset(token)


def allows_online_voice() -> bool:
    return _voice_allowed.get()


def is_loopback_url(url: str | None) -> bool:
    if not url:
        return False
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password or not host:
            return False
        if host == "localhost":
            return True
        return ip_address(host).is_loopback
    except ValueError:
        return False


_SECRET_PATTERNS = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\b(?:sk-(?:proj-)?|gsk_|gh[pousr]_|AIza)[A-Za-z0-9_-]{16,}"
    r'|\b(?:[A-Z0-9_]*(?:API_KEY|ACCESS_KEY|SECRET_KEY|CLIENT_SECRET|TOKEN|PASSWORD))["\x27]?\s*[:=]\s*\S+',
    re.IGNORECASE,
)


def contains_likely_secret(text: str) -> bool:
    """Best-effort credential check; cannot identify every personal secret."""
    return bool(_SECRET_PATTERNS.search(text))


def is_sensitive_path(value: str) -> bool:
    # Block UNC/network paths and common credential/data locations, including
    # existing symlink aliases resolved on the user's machine.
    if value.startswith(("\\", "//")):
        return True
    candidates = [value]
    try:
        candidates.append(str(Path(value).expanduser().resolve(strict=False)))
    except (OSError, RuntimeError, ValueError):
        return True
    for candidate in candidates:
        parts = PureWindowsPath(candidate).parts
        for part in parts:
            name = part.casefold().rstrip(" .")
            if name in {".git", ".ssh", ".aws", ".gnupg", "credentials", "secrets", "cookies", "login data"}:
                return True
            if name.startswith(".env") or name.endswith((".pem", ".key", ".pfx", ".p12")):
                return True
            if name in {"friday.db", "spotify_token_cache.json", "user_settings.yaml", "friday.log"}:
                return True
    return False
