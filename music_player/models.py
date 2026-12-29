# PEP HUD — Copyright (c) 2026 Kizakawa (extension of LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Core data models and key presets for the Petit Planet Music Auto-Player."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True, slots=True)
class NoteEvent:
    """A single musical event (single note or simultaneous chord)."""

    start_s: float
    duration_s: float
    degrees: tuple[int, ...]
    label: str = ""
    midi_notes: tuple[int, ...] = ()


@dataclass(slots=True)
class Song:
    """A playable song derived from easy notation or an imported MIDI file."""

    song_id: str
    title: str
    artist: str = ""
    bpm: float = 110.0
    preset_id: str = "petit_7key"
    source_kind: str = "notation"  # "builtin" | "custom" | "notation" | "midi"
    notation: str = ""
    events: tuple[NoteEvent, ...] = ()
    notes_info: str = ""

    @property
    def duration_s(self) -> float:
        if not self.events:
            return 0.0
        return max(ev.start_s + max(0.05, ev.duration_s) for ev in self.events)


@dataclass(frozen=True, slots=True)
class KeyPreset:
    """Keyboard layout mapping 1-based scale degrees to physical keys."""

    preset_id: str
    name: str
    description: str
    keys: tuple[str, ...]
    labels: tuple[str, ...]
    semitones: tuple[int, ...]

    def with_custom_keys(self, keys: Sequence[str]) -> "KeyPreset":
        """Return a copy of this preset with user-rebound key names."""
        normalized = [str(k or "").strip().upper() for k in keys]
        if len(normalized) != len(self.keys):
            raise ValueError(
                f"Preset '{self.preset_id}' requires {len(self.keys)} keys, got {len(normalized)}"
            )
        final_keys = tuple(
            new_k if new_k else old_k for new_k, old_k in zip(normalized, self.keys)
        )
        return KeyPreset(
            preset_id=self.preset_id,
            name=self.name,
            description=self.description,
            keys=final_keys,
            labels=self.labels,
            semitones=self.semitones,
        )


PRESETS: dict[str, KeyPreset] = {
    "petit_7key": KeyPreset(
        preset_id="petit_7key",
        name="Petit Planet — 7 phím (Sáo / Cơ bản)",
        description="Khớp mặc định nhạc cụ 7 nốt trong Petit Planet: 1 do (A) → 7 ti (L).",
        keys=("A", "S", "D", "F", "J", "K", "L"),
        labels=("1 do", "2 re", "3 mi", "4 fa", "5 so", "6 la", "7 ti"),
        semitones=(0, 2, 4, 5, 7, 9, 11),
    ),
    "petit_15key": KeyPreset(
        preset_id="petit_15key",
        name="2 Quãng tám — 15 phím",
        description="Mở rộng 2 quãng tám + đố cao (hàng A–L và Q–P).",
        keys=("A", "S", "D", "F", "J", "K", "L", "Q", "W", "E", "R", "U", "I", "O", "P"),
        labels=(
            "1 do", "2 re", "3 mi", "4 fa", "5 so", "6 la", "7 ti",
            "1' do", "2' re", "3' mi", "4' fa", "5' so", "6' la", "7' ti",
            "1'' do",
        ),
        semitones=(0, 2, 4, 5, 7, 9, 11, 12, 14, 16, 17, 19, 21, 23, 24),
    ),
    "standard_21key": KeyPreset(
        preset_id="standard_21key",
        name="3 Quãng tám — 21 phím",
        description="Bố cục 3 hàng phổ biến (Z–M, A–J, Q–U).",
        keys=(
            "Z", "X", "C", "V", "B", "N", "M",
            "A", "S", "D", "F", "G", "H", "J",
            "Q", "W", "E", "R", "T", "Y", "U",
        ),
        labels=(
            "1, do", "2, re", "3, mi", "4, fa", "5, so", "6, la", "7, ti",
            "1 do", "2 re", "3 mi", "4 fa", "5 so", "6 la", "7 ti",
            "1' do", "2' re", "3' mi", "4' fa", "5' so", "6' la", "7' ti",
        ),
        semitones=(
            -12, -10, -8, -7, -5, -3, -1,
            0, 2, 4, 5, 7, 9, 11,
            12, 14, 16, 17, 19, 21, 23,
        ),
    ),
}


def degree_to_midi_pitch(preset: KeyPreset, degree: int, base_midi: int = 72) -> int:
    """Convert a 1-based preset degree to a MIDI pitch (default base C5 = 72 for flute)."""
    if not preset.semitones:
        return int(base_midi)
    clamped = max(1, min(len(preset.semitones), int(degree)))
    return int(base_midi + preset.semitones[clamped - 1])


def get_preset(preset_id: str) -> KeyPreset:
    """Return a preset by ID, falling back to ``petit_7key``."""
    return PRESETS.get(str(preset_id or "").strip(), PRESETS["petit_7key"])
