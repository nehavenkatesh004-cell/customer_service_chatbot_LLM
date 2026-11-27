"""Central settings loader with runtime overrides.

Every module reads its thresholds through a Settings object, so changing a value
at runtime (for example an SLA holiday or a maintenance window) takes effect on
the next evaluation without restarting anything.
"""
from __future__ import annotations

import copy
import threading
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "settings.yaml"


class Settings:
    def __init__(self, data: dict | None = None, path: Path | str | None = None):
        if data is None:
            with open(path or DEFAULT_CONFIG, encoding="utf-8") as fh:
                data = yaml.safe_load(fh)
        self._data = copy.deepcopy(data)
        self._lock = threading.RLock()
        self._listeners: list = []

    # ------------------------------------------------------------------ access
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self._data
        for part in dotted.split("."):
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                return default
        return node

    def set(self, dotted: str, value: Any) -> None:
        """Runtime change. Listeners are told so caches can be refreshed."""
        with self._lock:
            parts = dotted.split(".")
            node = self._data
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = value
        for listener in list(self._listeners):
            listener(dotted, value)

    def on_change(self, callback) -> None:
        self._listeners.append(callback)

    def path(self, dotted: str) -> Path:
        """Resolve a configured path relative to the project root."""
        p = Path(self.get(dotted))
        return p if p.is_absolute() else PROJECT_ROOT / p

    def copy(self) -> "Settings":
        return Settings(copy.deepcopy(self._data))

    def as_dict(self) -> dict:
        return copy.deepcopy(self._data)


_default: Settings | None = None


def get_settings() -> Settings:
    global _default
    if _default is None:
        _default = Settings()
    return _default
