"""Centralized diagnostic logging configuration and sanitization utilities."""

import logging
import os
import re
import sys
from collections.abc import Sequence
from logging.handlers import RotatingFileHandler
from pathlib import Path

DEFAULT_LOG_FORMAT = "%(asctime)s.%(msecs)03d %(levelname)-8s [%(name)s] %(message)s"
DEFAULT_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
DEFAULT_MAX_BYTES = 5 * 1024 * 1024  # 5 MB per file
DEFAULT_BACKUP_COUNT = 5  # Retain a11yadbui.log, a11yadbui.log.1 ... a11yadbui.log.5

_INITIALIZED = False


def get_default_log_dir() -> Path:
    """Resolve cross-platform default diagnostic log directory."""
    if sys.platform == "win32":
        app_data = os.environ.get("APPDATA")
        if app_data:
            return Path(app_data) / "tecwindow" / "a11yAdbUI" / "logs"
        return Path.home() / ".a11yadbui" / "logs"
    return Path.home() / ".config" / "a11yadbui" / "logs"


def get_default_log_file() -> Path:
    """Resolve default diagnostic log file path."""
    return get_default_log_dir() / "a11yadbui.log"


def sanitize_adb_args(args: Sequence[str]) -> list[str]:
    """Sanitize command-line arguments to prevent logging secrets like pairing codes."""
    sanitized = list(args)
    for i, arg in enumerate(sanitized):
        arg_clean = str(arg).strip()
        # Pattern 1: adb pair <host:port> <code>
        if i >= 2 and sanitized[i - 2] == "pair":
            sanitized[i] = "[REDACTED_PAIRING_CODE]"
        elif i >= 1 and sanitized[i - 1] == "pair":
            # If the current arg is not host:port (e.g. someone passed code directly)
            if ":" not in arg_clean and arg_clean.isdigit() and len(arg_clean) == 6:
                sanitized[i] = "[REDACTED_PAIRING_CODE]"
        elif arg_clean.isdigit() and len(arg_clean) == 6:
            # Check if any prior argument is 'pair'
            if any(prev == "pair" for prev in sanitized[:i]):
                sanitized[i] = "[REDACTED_PAIRING_CODE]"
    return sanitized


_PAIR_COMMAND_PATTERN = re.compile(
    r"(\bpair\b['\"]?[\s,]+['\"]?[^\s'\",]+['\"]?[\s,]+['\"]?)([A-Za-z0-9]+)\b",
    flags=re.IGNORECASE,
)
_QR_PAYLOAD_PASSWORD_PATTERN = re.compile(
    r"(WIFI:T:ADB;S:[^;]*;P:)([^;]*)(;;)",
    flags=re.IGNORECASE,
)


def sanitize_log_message(message: str) -> str:
    """Sanitize sensitive substrings from log messages."""
    # Redact pairing codes/passwords following 'pair <host:port>', both in plain
    # command lines ("pair 10.0.0.2:37000 123456") and in list representations
    # ("'pair', '10.0.0.2:37000', '123456'").
    sanitized = _PAIR_COMMAND_PATTERN.sub(r"\1[REDACTED_PAIRING_CODE]", message)
    sanitized = re.sub(
        r"(pairing[_ ]code[:=]\s*)([A-Za-z0-9]+)",
        r"\1[REDACTED_PAIRING_CODE]",
        sanitized,
        flags=re.IGNORECASE,
    )
    sanitized = _QR_PAYLOAD_PASSWORD_PATTERN.sub(r"\1[REDACTED_PAIRING_CODE]\3", sanitized)
    return sanitized


class SensitiveDataFilter(logging.Filter):
    """Logging filter that redacts secrets (e.g. pairing codes) from every record.

    Applied at handler level so that secrets are removed regardless of which
    module produced the record or how the message was formatted.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        sanitized = sanitize_log_message(message)
        if sanitized != message:
            record.msg = sanitized
            record.args = None
        return True


def truncate_for_log(text: str | None, max_length: int = 500) -> str:
    """Truncate long text for concise diagnostic logging."""
    if not text:
        return ""
    cleaned = text.strip()
    if len(cleaned) <= max_length:
        return cleaned
    return f"{cleaned[:max_length]}... [truncated {len(cleaned) - max_length} chars]"


def _resolve_log_level(level: int | str | object) -> int:
    """Resolve Python logging integer level from enum, string, or int."""
    env_level = os.environ.get("A11YADBUI_LOG_LEVEL")
    if env_level:
        return int(getattr(logging, env_level.strip().upper(), logging.INFO))

    if hasattr(level, "python_level"):
        return int(getattr(level, "python_level"))

    if isinstance(level, str):
        cleaned = level.strip().upper()
        if hasattr(logging, cleaned):
            return int(getattr(logging, cleaned))
        return logging.INFO

    if isinstance(level, int):
        return level

    return logging.INFO


def set_logging_level(level: int | str | object) -> None:
    """Dynamically update logging level for all A11yAdbUI loggers and handlers."""
    effective_level = _resolve_log_level(level)
    root_logger = logging.getLogger("a11yadbui")
    old_level = root_logger.level

    if old_level != effective_level:
        old_name = logging.getLevelName(old_level)
        new_name = logging.getLevelName(effective_level)
        # Temporarily allow INFO so the configuration change audit record is guaranteed to be logged
        root_logger.setLevel(logging.INFO)
        for h in root_logger.handlers:
            if getattr(h, "_is_a11yadbui_handler", False):
                h.setLevel(logging.INFO)

        root_logger.info("Logging level changed from %s to %s", old_name, new_name)

        # Apply final effective level
        root_logger.setLevel(effective_level)
        for h in root_logger.handlers:
            if getattr(h, "_is_a11yadbui_handler", False):
                h.setLevel(effective_level)


def setup_logging(
    log_dir: Path | str | None = None,
    log_file: Path | str | None = None,
    level: int | str | object = logging.INFO,
    max_bytes: int = DEFAULT_MAX_BYTES,
    backup_count: int = DEFAULT_BACKUP_COUNT,
    console: bool = False,
) -> logging.Logger:
    """Configure centralized diagnostic logging with rotating file handler."""
    global _INITIALIZED

    target_dir = Path(log_dir) if log_dir is not None else get_default_log_dir()
    target_file = Path(log_file) if log_file is not None else (target_dir / "a11yadbui.log")

    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

    effective_level = _resolve_log_level(level)

    root_logger = logging.getLogger("a11yadbui")
    root_logger.setLevel(effective_level)

    # Remove existing A11yAdbUI handlers to avoid duplicates on re-configuration
    for h in list(root_logger.handlers):
        if getattr(h, "_is_a11yadbui_handler", False):
            root_logger.removeHandler(h)
            try:
                h.close()
            except Exception:
                pass

    formatter = logging.Formatter(DEFAULT_LOG_FORMAT, datefmt=DEFAULT_DATE_FORMAT)

    # 1. Rotating File Handler
    try:
        file_handler = RotatingFileHandler(
            target_file,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        file_handler.setLevel(effective_level)
        file_handler.setFormatter(formatter)
        file_handler.addFilter(SensitiveDataFilter())
        file_handler._is_a11yadbui_handler = True  # type: ignore[attr-defined]
        root_logger.addHandler(file_handler)
    except OSError as e:
        sys.stderr.write(f"Warning: Failed to initialize file logger at {target_file}: {e}\n")

    # 2. Console Handler (optional)
    if console:
        stream_handler = logging.StreamHandler(sys.stdout)
        stream_handler.setLevel(effective_level)
        stream_handler.setFormatter(formatter)
        stream_handler.addFilter(SensitiveDataFilter())
        stream_handler._is_a11yadbui_handler = True  # type: ignore[attr-defined]
        root_logger.addHandler(stream_handler)

    _INITIALIZED = True
    return root_logger


def shutdown_logging() -> None:
    """Flush and close all application logging handlers."""
    root_logger = logging.getLogger("a11yadbui")
    for h in list(root_logger.handlers):
        if getattr(h, "_is_a11yadbui_handler", False):
            root_logger.removeHandler(h)
            try:
                h.flush()
                h.close()
            except Exception:
                pass
