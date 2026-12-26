"""
Centralized logging for FRIDAY OS, built on loguru.

Every module should do:
    from app.utils.logger import get_logger
    log = get_logger(__name__)

instead of `print()` or the stdlib `logging` module directly.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from loguru import Logger

from loguru import logger

from app.core.config import get_settings

_CONFIGURED = False


def configure_logging() -> None:
    """Idempotent. Call once at app startup (main.py does this)."""
    global _CONFIGURED

    if _CONFIGURED:
        return

    settings = get_settings()

    log_level = settings.get("logging.level", settings.secrets.log_level)
    rotate_mb = settings.get("logging.rotate_mb", 10)
    retain_days = settings.get("logging.retain_days", 14)

    log_dir = settings.user_data_root / "logs"
    file_logging = settings.get("privacy.diagnostic_file_logging", False) is True

    # Remove Loguru's default handler.
    logger.remove()

    # In PyInstaller GUI builds (console=False), sys.stderr can be None.
    # Only add the console sink when stderr actually exists.
    if sys.stderr is not None:
        logger.add(
            sys.stderr,
            level="WARNING" if not file_logging else log_level,
            colorize=True,
            backtrace=False,
            diagnose=False,
            format=(
                "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
                "<level>{level: <8}</level> | "
                "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
                "<level>{message}</level>"
            ),
        )

    # Diagnostic files are opt-in. Previously written logs are not deleted.
    if file_logging:
        log_dir.mkdir(parents=True, exist_ok=True)
        logger.add(
            log_dir / "friday.log",
            level=log_level,
            rotation=f"{rotate_mb} MB",
            retention=f"{retain_days} days",
            compression="zip",
            encoding="utf-8",
            backtrace=False,
            diagnose=False,
        )

    _CONFIGURED = True


def get_logger(name: str) -> Logger:
    configure_logging()
    return logger.bind(module=name)
