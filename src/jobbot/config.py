"""Loads config.toml and .env from the project folder."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path


def _default_home() -> Path:
    if os.environ.get("JOBBOT_HOME"):
        return Path(os.environ["JOBBOT_HOME"])
    if (Path.cwd() / "config.toml").exists():
        return Path.cwd()
    return Path(__file__).resolve().parents[2]  # the project folder for an editable install


HOME = _default_home()


def load_dotenv(path: Path) -> None:
    """KEY=VALUE lines into the environment; never overrides values already set."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        if value:
            os.environ.setdefault(key.strip(), value)


@dataclass
class Settings:
    raw: dict
    home: Path

    @property
    def search(self) -> dict:
        return self.raw["search"]

    @property
    def profile(self) -> dict:
        return self.raw["profile"]

    @property
    def sources(self) -> dict:
        return self.raw.get("sources", {})

    @property
    def adzuna(self) -> dict:
        return self.raw.get("adzuna", {})

    @property
    def db_path(self) -> Path:
        return self.home / "jobs.db"

    @property
    def applications_dir(self) -> Path:
        return self.home / "applications"


def load(home: Path = HOME) -> Settings:
    load_dotenv(home / ".env")
    with open(home / "config.toml", "rb") as f:
        return Settings(tomllib.load(f), home)
