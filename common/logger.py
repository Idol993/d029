import logging
import logging.handlers
from pathlib import Path
from typing import Optional
from colorlog import ColoredFormatter
from config.settings import settings


class LoggerManager:
    _loggers: dict = {}
    _initialized = False

    @classmethod
    def _setup_handlers(cls, log_dir: Path, level: str, max_bytes: int, backup_count: int):
        log_dir.mkdir(parents=True, exist_ok=True)

        log_format = (
            "%(asctime)s | %(levelname)-8s | %(name)s | "
            "%(filename)s:%(lineno)d | %(message)s"
        )
        color_format = (
            "%(log_color)s%(asctime)s | %(levelname)-8s | %(name)s | "
            "%(filename)s:%(lineno)d | %(message)s%(reset)s"
        )
        date_format = "%Y-%m-%d %H:%M:%S"

        handlers = []

        console_handler = logging.StreamHandler()
        console_handler.setFormatter(
            ColoredFormatter(color_format, datefmt=date_format)
        )
        handlers.append(console_handler)

        all_log_path = log_dir / "app.log"
        all_handler = logging.handlers.RotatingFileHandler(
            all_log_path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
        )
        all_handler.setFormatter(logging.Formatter(log_format, datefmt=date_format))
        handlers.append(all_handler)

        error_log_path = log_dir / "error.log"
        error_handler = logging.handlers.RotatingFileHandler(
            error_log_path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
        )
        error_handler.setFormatter(logging.Formatter(log_format, datefmt=date_format))
        error_handler.setLevel(logging.WARNING)
        handlers.append(error_handler)

        release_log_path = log_dir / "release.log"
        release_handler = logging.handlers.RotatingFileHandler(
            release_log_path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
        )
        release_handler.setFormatter(logging.Formatter(log_format, datefmt=date_format))
        release_handler.addFilter(lambda r: r.name.startswith("release"))
        handlers.append(release_handler)

        audit_log_path = log_dir / "audit.log"
        audit_handler = logging.handlers.RotatingFileHandler(
            audit_log_path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
        )
        audit_handler.setFormatter(logging.Formatter(log_format, datefmt=date_format))
        audit_handler.addFilter(lambda r: r.name.startswith("audit"))
        handlers.append(audit_handler)

        return handlers

    @classmethod
    def init(cls):
        if cls._initialized:
            return
        handlers = cls._setup_handlers(
            settings.log.dir, settings.log.level,
            settings.log.max_bytes, settings.log.backup_count
        )
        root = logging.getLogger()
        root.setLevel(getattr(logging, settings.log.level.upper(), logging.INFO))
        for h in handlers:
            root.addHandler(h)
        cls._initialized = True

    @classmethod
    def get(cls, name: str) -> logging.Logger:
        cls.init()
        if name not in cls._loggers:
            logger = logging.getLogger(name)
            cls._loggers[name] = logger
        return cls._loggers[name]


def get_logger(name: Optional[str] = None) -> logging.Logger:
    return LoggerManager.get(name or "app")
