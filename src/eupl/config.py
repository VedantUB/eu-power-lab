"""Load project settings from configs/*.yaml and secrets from .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

# The repo root is three levels up from src/eupl/config.py; every relative path in the
# YAML is resolved against it, so scripts behave the same whatever folder they run from.
ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)  # frozen: settings cannot be changed by accident mid-run
class Config:
    """Project settings.

    Attributes
    ----------
    raw : dict
        The parsed YAML, kept whole so new keys need no code change.
    root : Path
        Repository root; all paths in the YAML are relative to it.
    """

    raw: dict[str, Any]
    root: Path

    def path(self, key: str) -> Path:
        """Return an absolute path for a key under ``paths`` in the YAML."""
        return self.root / self.raw["paths"][key]

    def __getitem__(self, key: str) -> Any:
        """Allow ``cfg["market"]["zone"]`` style access to the YAML."""
        return self.raw[key]


def load_config(name: str = "default", root: Path = ROOT) -> Config:
    """Read ``configs/<name>.yaml`` and load ``.env`` into the environment.

    Parameters
    ----------
    name : str
        Config file name without extension.
    root : Path
        Repository root (overridden in tests).

    Returns
    -------
    Config
        Parsed settings.
    """
    # override=False: a variable already set in the shell wins over .env (useful in CI).
    load_dotenv(root / ".env", override=False)
    with open(root / "configs" / f"{name}.yaml", encoding="utf-8") as f:
        raw = yaml.safe_load(f)  # safe_load: never executes code embedded in YAML
    return Config(raw=raw, root=root)


def get_secret(name: str) -> str:
    """Return a secret from the environment, or fail with a clear message.

    Parameters
    ----------
    name : str
        Variable name, e.g. ``ENTSOE_TOKEN``.

    Raises
    ------
    RuntimeError
        If the variable is missing, empty or still the .env.example placeholder.
    """
    value = os.environ.get(name, "").strip()
    if not value or value.startswith("your-"):
        # Name the variable but never print its value.
        raise RuntimeError(f"{name} is not set. Copy .env.example to .env and fill it in.")
    return value
