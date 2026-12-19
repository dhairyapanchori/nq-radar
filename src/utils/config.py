"""Configuration, environment, and UTF-8 logging utilities."""

from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv


def get_project_root() -> Path:
    """Return the root directory of NQ-Radar dynamically."""
    return Path(__file__).resolve().parents[2]


def load_env(project_root: Path | None = None) -> None:
    """Load environment variables from .env if present."""
    root = project_root or get_project_root()
    env_path = root / ".env"
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=False)


def load_yaml(path: Path) -> dict[str, Any]:
    """Load a YAML file with UTF-8 encoding."""
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data or {}


def load_settings(project_root: Path | None = None) -> dict[str, Any]:
    """Load config/settings.yaml and apply safe environment overrides."""
    root = project_root or get_project_root()
    load_env(root)
    settings = load_yaml(root / "config" / "settings.yaml")

    ollama_host = os.getenv("OLLAMA_HOST")
    if ollama_host:
        settings.setdefault("ollama", {})["host"] = ollama_host.rstrip("/")

    ollama_model = os.getenv("OLLAMA_MODEL")
    if ollama_model:
        settings.setdefault("ollama", {})["model"] = ollama_model

    return settings


def load_sources(project_root: Path | None = None) -> dict[str, Any]:
    """Load config/sources.yaml."""
    root = project_root or get_project_root()
    return load_yaml(root / "config" / "sources.yaml")


def setup_logging(name: str, log_filename: str = "nq_radar.log", level: str = "INFO") -> logging.Logger:
    """Configure a UTF-8 rotating logger for console and file output."""
    root = get_project_root()
    logs_dir = root / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(numeric_level)
    logger.propagate = False

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        logs_dir / log_filename,
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    # Only attach stream handler if stdout is available (pythonw.exe has None stdout)
    if sys.stdout is not None:
        try:
            if hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            stream_handler = logging.StreamHandler(sys.stdout)
            stream_handler.setFormatter(formatter)
            logger.addHandler(stream_handler)
        except Exception:
            pass

    return logger
