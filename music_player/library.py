# PEP HUD — Copyright (c) 2026 Kizakawa (extension of LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Song library (built-in curated melodies + persistent user custom songs & settings)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
import uuid

from .models import KeyPreset, Song, get_preset
from .notation import parse_notation


_PKG_DIR = Path(__file__).resolve().parent
_DEFAULT_DATA_DIR = _PKG_DIR.parent / "data" / "music_player"
_BUILTIN_JSON = _PKG_DIR / "songs_builtin.json"


DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "dark",
    "always_on_top": True,
    "preset_id": "petit_7key",
    "custom_keys": {},  # preset_id -> list[str]
    "input_mode": "scancode",  # "scancode" | "vk"
    "speed": 1.0,
    "countdown_s": 3.0,
    "hold_ratio": 0.80,
    "humanize_ms": 0,
    "loop": False,
    "monophonic": True,
    "require_target_focus": False,
}


class SongLibrary:
    """Manages built-in melodies, user-saved sheets, and player preferences."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else _DEFAULT_DATA_DIR
        self._custom_path = self.data_dir / "custom_songs.json"
        self._settings_path = self.data_dir / "settings.json"
        self._builtin_raw: list[dict[str, Any]] = []
        self._custom_raw: list[dict[str, Any]] = []
        self._custom_mtime_ns: int = 0
        self.settings: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self._load()

    def _load(self) -> None:
        if _BUILTIN_JSON.is_file():
            try:
                loaded = json.loads(_BUILTIN_JSON.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    self._builtin_raw = [x for x in loaded if isinstance(x, dict)]
            except Exception:
                self._builtin_raw = []

        if self._custom_path.is_file():
            try:
                self._custom_mtime_ns = self._custom_path.stat().st_mtime_ns
                loaded = json.loads(self._custom_path.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    self._custom_raw = [x for x in loaded if isinstance(x, dict)]
            except Exception:
                self._custom_raw = []
        else:
            self._custom_mtime_ns = 0

        if self._settings_path.is_file():
            try:
                loaded = json.loads(self._settings_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    merged = dict(DEFAULT_SETTINGS)
                    merged.update(loaded)
                    if not isinstance(merged.get("custom_keys"), dict):
                        merged["custom_keys"] = {}
                    self.settings = merged
            except Exception:
                self.settings = dict(DEFAULT_SETTINGS)

    def _ensure_dir(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)

    def save_settings(self) -> None:
        try:
            self._ensure_dir()
            self._settings_path.write_text(
                json.dumps(self.settings, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    def _save_custom(self) -> None:
        self._ensure_dir()
        self._custom_path.write_text(
            json.dumps(self._custom_raw, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        try:
            self._custom_mtime_ns = self._custom_path.stat().st_mtime_ns
        except OSError:
            pass

    def reload_if_changed(self) -> bool:
        """Reload ``custom_songs.json`` when modified on disk. Return True if reloaded."""
        try:
            if not self._custom_path.is_file():
                if self._custom_mtime_ns != 0:
                    self._custom_raw = []
                    self._custom_mtime_ns = 0
                    return True
                return False
            cur_mtime = self._custom_path.stat().st_mtime_ns
            if cur_mtime == self._custom_mtime_ns:
                return False
            loaded = json.loads(self._custom_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                self._custom_raw = [x for x in loaded if isinstance(x, dict)]
                self._custom_mtime_ns = cur_mtime
                return True
        except Exception:
            return False
        return False

    def resolve_preset(self, preset_id: str | None = None) -> KeyPreset:
        pid = preset_id or str(self.settings.get("preset_id") or "petit_7key")
        base = get_preset(pid)
        overrides = (self.settings.get("custom_keys") or {}).get(base.preset_id)
        if isinstance(overrides, list) and len(overrides) == len(base.keys):
            try:
                return base.with_custom_keys(overrides)
            except ValueError:
                return base
        return base

    def set_custom_keys(self, preset_id: str, keys: list[str] | None) -> None:
        ck = self.settings.setdefault("custom_keys", {})
        if not keys:
            ck.pop(preset_id, None)
        else:
            ck[preset_id] = [str(k or "").strip().upper() for k in keys]
        self.save_settings()

    def _compile_entry(self, entry: dict[str, Any], *, is_custom: bool, preset: KeyPreset | None = None) -> Song:
        sid = str(entry.get("song_id") or ("custom_" + uuid.uuid4().hex[:8]))
        title = str(entry.get("title") or "Không tên")
        artist = str(entry.get("artist") or "")
        bpm = float(entry.get("bpm") or 110.0)
        pid = str(entry.get("preset_id") or "petit_7key")
        notation = str(entry.get("notation") or "")
        notes_info = str(entry.get("notes_info") or "")
        active_preset = preset or self.resolve_preset(pid)
        song, _warnings = parse_notation(
            notation,
            default_bpm=bpm,
            preset=active_preset,
            title=title,
            song_id=sid,
            artist=artist,
        )
        song.source_kind = "custom" if is_custom else "builtin"
        if notes_info:
            song.notes_info = notes_info
        return song

    def list_songs(self, query: str = "", preset: KeyPreset | None = None) -> list[Song]:
        """Return built-in + custom songs optionally filtered by title/artist."""
        q = str(query or "").strip().casefold()
        all_songs: list[Song] = []
        for entry in self._custom_raw:
            all_songs.append(self._compile_entry(entry, is_custom=True, preset=preset))
        for entry in self._builtin_raw:
            all_songs.append(self._compile_entry(entry, is_custom=False, preset=preset))
        if not q:
            return all_songs
        return [
            s for s in all_songs
            if q in s.title.casefold() or q in s.artist.casefold() or q in s.notes_info.casefold()
        ]

    def save_custom_song(
        self,
        *,
        title: str,
        notation: str,
        bpm: float = 110.0,
        artist: str = "Tự soạn",
        preset_id: str = "petit_7key",
        song_id: str | None = None,
    ) -> Song:
        sid = song_id if (song_id and song_id.startswith("custom_")) else f"custom_{uuid.uuid4().hex[:8]}"
        entry = {
            "song_id": sid,
            "title": str(title or "Bài mới").strip(),
            "artist": str(artist or "Tự soạn").strip(),
            "bpm": max(30.0, min(360.0, float(bpm or 110.0))),
            "preset_id": str(preset_id or "petit_7key"),
            "notation": str(notation or ""),
            "notes_info": "Bài nhạc tự lưu trong thư viện.",
        }
        updated = False
        for i, existing in enumerate(self._custom_raw):
            if existing.get("song_id") == sid:
                self._custom_raw[i] = entry
                updated = True
                break
        if not updated:
            self._custom_raw.insert(0, entry)
        self._save_custom()
        return self._compile_entry(entry, is_custom=True)

    def delete_custom_song(self, song_id: str) -> bool:
        before = len(self._custom_raw)
        self._custom_raw = [x for x in self._custom_raw if x.get("song_id") != song_id]
        if len(self._custom_raw) != before:
            self._save_custom()
            return True
        return False
