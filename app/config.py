"""Loads config.yaml. Rates, thresholds, items and locations live there."""
import os
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


class Config:
    def __init__(self, data: dict):
        self.settings: dict = data["settings"]
        self.locations: dict = data["locations"]
        self.items: dict = data["items"]
        self.other_names: list = data.get("other_names", [])
        self.network_labels: list = data.get("network_labels", [])
        self.gateways: dict = data.get("gateways", {})
        self.report_within_seconds: int = data.get("report_within_seconds", 60)
        self._walk = {}
        for a, b, minutes in data["walk_minutes"]:
            self._walk[a, b] = self._walk[b, a] = minutes

    def walk_minutes(self, a: str, b: str) -> int:
        return 0 if a == b else self._walk[a, b]

    @property
    def demo_speed(self) -> float:
        return self.settings["demo_speed"]


def load_config(path: Path | str | None = None) -> Config:
    path = path or os.environ.get("TROLI_CONFIG") or ROOT / "config.yaml"
    with open(path, encoding="utf-8") as f:
        return Config(yaml.safe_load(f))


@lru_cache
def get_config() -> Config:
    return load_config()
