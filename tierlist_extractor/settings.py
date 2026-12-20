"""Application settings management with JSON persistence and environment variable overrides."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict

DEFAULT_SETTINGS: Dict[str, Any] = {
    "gemini_api_key": "",
    "gemini_model": "gemini-3.8-flash",
    "strip_height": 900,
    "overlap_pct": 15,
    "export_dir": "exports",
}


def redact_api_key(key: str) -> str:
    """Mask an API key for safe display/logging."""
    if not key:
        return ""
    if len(key) <= 8:
        return "***"
    return f"{key[:4]}...{key[-4:]}"


class Settings:
    """Thread-safe settings store backed by settings.json."""

    def __init__(self, settings_path: str | Path | None = None):
        if settings_path is None:
            self.settings_path = Path("settings.json")
        else:
            self.settings_path = Path(settings_path)
        self._data: Dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> None:
        """Load settings from JSON file if present."""
        if self.settings_path.exists():
            try:
                with open(self.settings_path, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                    if isinstance(saved, dict):
                        self._data.update(saved)
            except Exception:
                # Corrupted or unreadable, fall back to defaults
                pass

    def save(self) -> None:
        """Persist settings to JSON file."""
        try:
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.settings_path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2)
        except Exception:
            pass

    @property
    def gemini_api_key(self) -> str:
        """Get Gemini API key (env var GEMINI_API_KEY takes precedence if non-empty)."""
        env_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if env_key:
            return env_key
        return str(self._data.get("gemini_api_key", "")).strip()

    @gemini_api_key.setter
    def gemini_api_key(self, value: str) -> None:
        self._data["gemini_api_key"] = value.strip()

    @property
    def masked_gemini_api_key(self) -> str:
        return redact_api_key(self.gemini_api_key)

    @property
    def gemini_model(self) -> str:
        return str(self._data.get("gemini_model", "gemini-3.8-flash")).strip()

    @gemini_model.setter
    def gemini_model(self, value: str) -> None:
        self._data["gemini_model"] = value.strip()

    @property
    def strip_height(self) -> int:
        return int(self._data.get("strip_height", 900))

    @strip_height.setter
    def strip_height(self, value: int) -> None:
        self._data["strip_height"] = max(200, int(value))

    @property
    def overlap_pct(self) -> int:
        return int(self._data.get("overlap_pct", 15))

    @overlap_pct.setter
    def overlap_pct(self, value: int) -> None:
        self._data["overlap_pct"] = max(0, min(50, int(value)))

    @property
    def export_dir(self) -> str:
        return str(self._data.get("export_dir", "exports")).strip()

    @export_dir.setter
    def export_dir(self, value: str) -> None:
        self._data["export_dir"] = value.strip()

    def to_dict(self) -> Dict[str, Any]:
        return dict(self._data)


# Global singleton instance
_app_settings: Settings | None = None


def get_settings(settings_path: str | Path | None = None) -> Settings:
    global _app_settings
    if _app_settings is None or settings_path is not None:
        _app_settings = Settings(settings_path)
    return _app_settings
