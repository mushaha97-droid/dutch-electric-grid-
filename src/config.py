"""Load the central project configuration (config/config.yaml).

Keeping a single loader means every module reads the same tariffs, system
specs, and curtailment/bridge assumptions — nothing is hard-coded.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "config.yaml"


def load_config(path: str | Path = CONFIG_PATH) -> dict[str, Any]:
    """Read the YAML config and return it as a nested dict."""
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)
