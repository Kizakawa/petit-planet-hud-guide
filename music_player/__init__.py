# PEP HUD — Copyright (c) 2026 Kizakawa (extension of LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Standalone Win32-native Music Auto-Player for Petit Planet instruments."""

from .audio_preview import FluteAudioPreview
from .hotkeys import GlobalMusicHotkeyManager, HOTKEY_PLAY_PAUSE, HOTKEY_STOP, HOTKEY_TOGGLE_WINDOW
from .key_sender import (
    MockKeySender,
    Win32KeySender,
    focus_window,
    get_foreground_window_info,
    is_process_elevated,
    list_visible_windows,
)
from .library import SongLibrary
from .midi_parser import (
    MidiFitReport,
    MidiInspectInfo,
    RawMidiNote,
    fit_midi_to_preset,
    inspect_midi_bytes,
    inspect_midi_file,
    parse_midi_file,
)
from .models import KeyPreset, NoteEvent, PRESETS, Song, degree_to_midi_pitch, get_preset
from .notation import parse_notation
from .playback import PlaybackConfig, PlaybackEngine, ScheduledKeyAction, compile_key_schedule

__all__ = [
    "FluteAudioPreview",
    "GlobalMusicHotkeyManager",
    "HOTKEY_PLAY_PAUSE",
    "HOTKEY_STOP",
    "HOTKEY_TOGGLE_WINDOW",
    "KeyPreset",
    "MidiFitReport",
    "MidiInspectInfo",
    "MockKeySender",
    "NoteEvent",
    "PRESETS",
    "PlaybackConfig",
    "PlaybackEngine",
    "RawMidiNote",
    "ScheduledKeyAction",
    "Song",
    "SongLibrary",
    "Win32KeySender",
    "compile_key_schedule",
    "degree_to_midi_pitch",
    "fit_midi_to_preset",
    "focus_window",
    "get_foreground_window_info",
    "get_preset",
    "inspect_midi_bytes",
    "inspect_midi_file",
    "is_process_elevated",
    "list_visible_windows",
    "parse_midi_file",
    "parse_notation",
]
