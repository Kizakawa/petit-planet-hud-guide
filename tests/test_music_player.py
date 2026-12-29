# PEP HUD — Copyright (c) 2026 Kizakawa (extension of LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unit tests for the standalone Petit Planet Music Auto-Player."""

from __future__ import annotations

import ctypes
import io
import math
import struct
import sys
import tempfile
import time
import tkinter as tk
import unittest
import wave
from pathlib import Path

from music_player.app import MusicPlayerApp
from music_player.audio_preview import (
    FluteAudioPreview,
    midi_to_freq,
    render_schedule_wav,
    render_song_wav,
    synthesize_flute_wav,
)
from music_player.key_sender import INPUT, MockKeySender, get_scan_code
from music_player.library import SongLibrary
from music_player.midi_parser import (
    build_simple_midi_bytes,
    fit_midi_to_preset,
    inspect_midi_bytes,
)
from music_player.models import PRESETS, degree_to_midi_pitch
from music_player.notation import parse_notation
from music_player.playback import PlaybackConfig, PlaybackEngine, compile_key_schedule


class MusicPlayerTests(unittest.TestCase):
    def test_win32_input_struct_size_and_scancodes(self) -> None:
        if sys.platform != "win32":
            self.skipTest("Win32-only check")
        expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        self.assertEqual(ctypes.sizeof(INPUT), expected)
        for key in ("A", "S", "D", "F", "J", "K", "L"):
            scan = get_scan_code(key)
            self.assertGreater(scan, 0, f"Expected non-zero scan code for key {key}")

    def test_mock_key_sender_release_all(self) -> None:
        sender = MockKeySender()
        self.assertTrue(sender.key_down("a"))
        self.assertTrue(sender.key_down("j"))
        self.assertEqual(sender.pressed, {"A", "J"})
        sender.release_all()
        self.assertEqual(sender.pressed, set())
        ups = [k for _t, kind, k in sender.events if kind == "up"]
        self.assertEqual(sorted(ups), ["A", "J"])

    def test_notation_parser_features(self) -> None:
        preset = PRESETS["petit_7key"]
        sheet = """
        # title: Test Sheet
        # bpm: 120
        1 2 3 - | 0 (135) [1 2] | do re mi | A S D | 3. 2/2
        """
        song, warnings = parse_notation(sheet, preset=preset)
        self.assertEqual(song.title, "Test Sheet")
        self.assertAlmostEqual(song.bpm, 120.0)
        self.assertEqual(warnings, [])
        # Events: 1, 2, 3 (extended by -), (135), 1, 2, do, re, mi, A, S, D, 3., 2/2 => 14
        self.assertEqual(len(song.events), 14)
        # Note 3 extended by '-' at 120 BPM (0.5s/beat) => 1.0s
        self.assertAlmostEqual(song.events[2].duration_s, 1.0, places=3)
        # Chord (135)
        self.assertEqual(song.events[3].degrees, (1, 3, 5))
        # Fast subdivision [1 2] => each 0.5 beat = 0.25s
        self.assertAlmostEqual(song.events[4].duration_s, 0.25, places=3)
        self.assertAlmostEqual(song.events[5].duration_s, 0.25, places=3)
        # Solfège and key letters match degrees 1, 2, 3
        self.assertEqual(song.events[6].degrees, (1,))
        self.assertEqual(song.events[7].degrees, (2,))
        self.assertEqual(song.events[8].degrees, (3,))
        self.assertEqual(song.events[9].degrees, (1,))
        self.assertEqual(song.events[10].degrees, (2,))
        self.assertEqual(song.events[11].degrees, (3,))
        # Dotted note 3. => 1.5 beats = 0.75s, half beat 2/2 => 0.25s
        self.assertAlmostEqual(song.events[12].duration_s, 0.75, places=3)
        self.assertAlmostEqual(song.events[13].duration_s, 0.25, places=3)

        # Invalid token produces warning instead of crashing
        _, bad_warn = parse_notation("1 ??? 2", preset=preset)
        self.assertEqual(len(bad_warn), 1)

    def test_midi_parser_format0_format1_tempo_percussion_and_transpose(self) -> None:
        # Format 0: D major melody (D4, E4, F#4, G4, A4) -> optimal transpose should be -2 (to C major)
        d_major = [
            (0, 480, 62, 100),
            (480, 480, 64, 100),
            (960, 480, 66, 100),
            (1440, 480, 67, 100),
            (1920, 480, 69, 100),
        ]
        # Percussion on ch 10 must be filtered out
        raw_bytes = build_simple_midi_bytes(
            d_major,
            ticks_per_beat=480,
            tempo_bpm=120.0,
            fmt=0,
            extra_percussion=[(0, 240, 36), (480, 240, 38)],
            tempo_changes=[(960, 60.0)],
        )
        info, notes = inspect_midi_bytes(raw_bytes, filename="dmaj.mid")
        self.assertEqual(info.fmt, 0)
        self.assertEqual(len(notes), 5)
        # First 2 beats at 120 BPM = 1.0s; beat 3 at 60 BPM starts at 1.0s and lasts 1.0s
        self.assertAlmostEqual(notes[2].start_s, 1.0, places=3)
        self.assertAlmostEqual(notes[2].duration_s, 1.0, places=3)

        song, report = fit_midi_to_preset(notes, PRESETS["petit_7key"], title="D Major", bpm=120.0)
        self.assertEqual(report.transpose, -2)
        self.assertAlmostEqual(report.in_scale_ratio, 1.0, places=3)
        self.assertEqual([e.degrees[0] for e in song.events], [1, 2, 3, 4, 5])

        # Format 1 with simultaneous chord + accidental policy check (snap vs skip)
        chord_notes = [
            (0, 480, 60, 90),  # C4
            (0, 480, 64, 90),  # E4
            (480, 480, 61, 90),  # C#4 (accidental)
        ]
        raw_f1 = build_simple_midi_bytes(chord_notes, fmt=1, extra_percussion=[(0, 240, 42)])
        info1, notes1 = inspect_midi_bytes(raw_f1, filename="chord.mid")
        self.assertEqual(info1.fmt, 1)
        self.assertEqual(len(notes1), 3)

        mono_song, _ = fit_midi_to_preset(
            notes1, PRESETS["petit_7key"], transpose=0, monophonic=True, accidental_policy="snap"
        )
        self.assertEqual(mono_song.events[0].degrees, (3,))  # E4 kept over C4
        self.assertEqual(len(mono_song.events), 2)

        poly_song, r_skip = fit_midi_to_preset(
            notes1, PRESETS["petit_7key"], transpose=0, monophonic=False, accidental_policy="skip"
        )
        self.assertEqual(poly_song.events[0].degrees, (1, 3))
        self.assertEqual(r_skip.skipped_accidentals, 1)
        self.assertEqual(len(poly_song.events), 1)

    def test_compile_key_schedule_pairs_and_retrigger_gap(self) -> None:
        preset = PRESETS["petit_7key"]
        song, _ = parse_notation("1 1 1 2", default_bpm=240.0, preset=preset)
        cfg = PlaybackConfig(speed=1.0, hold_ratio=0.95, min_hold_ms=40, retrigger_gap_ms=30, monophonic=True)
        actions, total_s = compile_key_schedule(song, preset, cfg)
        self.assertGreater(total_s, 0.0)
        downs = [a for a in actions if a.kind == "down"]
        ups = [a for a in actions if a.kind == "up"]
        self.assertEqual(len(downs), len(ups))
        self.assertEqual(len(downs), 4)

        # Verify every retrigger of key 'A' has at least ~25ms gap after previous 'up'
        prev_up: dict[str, float] = {}
        for act in actions:
            if act.kind == "up":
                prev_up[act.key_name] = act.time_s
            elif act.key_name in prev_up:
                self.assertGreaterEqual(act.time_s - prev_up[act.key_name], 0.028)

        # Speed 2.0x halves total duration approximately
        fast_actions, fast_total = compile_key_schedule(song, preset, PlaybackConfig(speed=2.0, retrigger_gap_ms=15))
        self.assertLess(fast_total, total_s)
        self.assertEqual(len(fast_actions), len(actions))

    def test_playback_engine_play_pause_stop_and_preview_only(self) -> None:
        preset = PRESETS["petit_7key"]
        song, _ = parse_notation("1 2 3 4", default_bpm=360.0, preset=preset)
        sender = MockKeySender()
        events: list[str] = []
        engine = PlaybackEngine(sender, preview=None, on_event=lambda k, _d: events.append(k))

        # 1. Preview-only must emit ZERO keypresses
        engine.start(song, preset, PlaybackConfig(countdown_s=0.0, preview_only=True))
        deadline = time.perf_counter() + 3.0
        while engine.is_active and time.perf_counter() < deadline:
            time.sleep(0.02)
        self.assertEqual(sender.events, [])
        self.assertIn("finished", events)

        # 2. Normal playback emits paired down/up events
        sender.clear()
        events.clear()
        engine.start(song, preset, PlaybackConfig(countdown_s=0.0, preview_only=False))
        deadline = time.perf_counter() + 3.0
        while engine.is_active and time.perf_counter() < deadline:
            time.sleep(0.02)
        self.assertEqual(sender.pressed, set())
        down_keys = [k for _t, kind, k in sender.events if kind == "down"]
        self.assertEqual(down_keys, ["A", "S", "D", "F"])

        # 3. Pause and Stop cleanly release all keys
        sender.clear()
        slow_song, _ = parse_notation("1 - - - 2 - - -", default_bpm=60.0, preset=preset)
        engine.start(slow_song, preset, PlaybackConfig(countdown_s=0.0, preview_only=False))
        time.sleep(0.12)
        self.assertEqual(engine.toggle_pause(), "paused")
        self.assertEqual(sender.pressed, set())
        engine.stop()
        self.assertEqual(engine.state, "idle")
        self.assertEqual(sender.pressed, set())

    def test_library_builtin_and_custom_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lib = SongLibrary(data_dir=Path(td))
            builtins = lib.list_songs()
            self.assertEqual(len(builtins), 19)
            for s in builtins:
                self.assertGreater(len(s.events), 4, f"Built-in song empty: {s.title}")

            saved = lib.save_custom_song(title="Bài Test", notation="1 2 3 5", bpm=120.0)
            self.assertTrue(saved.song_id.startswith("custom_"))
            # Reload from disk
            lib2 = SongLibrary(data_dir=Path(td))
            titles = [s.title for s in lib2.list_songs()]
            self.assertIn("Bài Test", titles)
            self.assertTrue(lib2.delete_custom_song(saved.song_id))
            lib3 = SongLibrary(data_dir=Path(td))
            self.assertNotIn("Bài Test", [s.title for s in lib3.list_songs()])

    def test_flute_wav_synthesis(self) -> None:
        preset = PRESETS["petit_7key"]
        for deg in range(1, 8):
            wav = synthesize_flute_wav(degree_to_midi_pitch(preset, deg), duration_s=0.15)
            self.assertEqual(wav[:4], b"RIFF")
            self.assertEqual(wav[8:12], b"WAVE")
            self.assertGreater(len(wav), 2000)

    def test_vietnamese_songs_notation_rhythm_and_pitch_integrity(self) -> None:
        preset = PRESETS["petit_7key"]
        expected = {
            "builtin_bac_kim_thang": (130.0, 49, 24.0, (6, 5, 4, 2)),
            "builtin_trong_com": (93.0, 57, 23.226, (5, 5, 5, 6)),
            "builtin_kia_con_buom_vang": (132.0, 32, 14.545, (1, 2, 3, 1)),
            "builtin_noi_nay_co_anh": (92.0, 54, 20.870, (3, 4, 5, 3)),
        }
        with tempfile.TemporaryDirectory() as td:
            lib = SongLibrary(data_dir=Path(td))
            by_id = {s.song_id: s for s in lib.list_songs()}
            for sid, (exp_bpm, exp_notes, exp_dur, exp_head) in expected.items():
                self.assertIn(sid, by_id)
                song = by_id[sid]
                reparsed, warnings = parse_notation(song.notation, default_bpm=song.bpm, preset=preset)
                self.assertEqual(warnings, [], f"Unexpected parse warnings for {sid}: {warnings}")
                self.assertAlmostEqual(song.bpm, exp_bpm, places=1)
                self.assertEqual(len(reparsed.events), exp_notes, f"Note count mismatch for {sid}")
                self.assertAlmostEqual(reparsed.duration_s, exp_dur, delta=0.08, msg=f"Duration mismatch for {sid}")
                self.assertEqual(tuple(e.degrees[0] for e in reparsed.events[:4]), exp_head)
                # Strictly monotonic start times (zero overlapping/drift corruption)
                for a, b in zip(reparsed.events, reparsed.events[1:]):
                    self.assertGreater(b.start_s, a.start_s)
                # Clean WAV rendering output
                wav = render_song_wav(reparsed, preset)
                self.assertEqual(wav[:4], b"RIFF")
                self.assertEqual(wav[8:12], b"WAVE")
                self.assertGreater(len(wav), 500_000)

    def test_preview_warm_cache_and_action_durations(self) -> None:
        preset = PRESETS["petit_7key"]
        song, warnings = parse_notation("1/2 2 3 - | 4.", default_bpm=120.0, preset=preset)
        self.assertEqual(warnings, [])
        actions, _total = compile_key_schedule(song, preset, PlaybackConfig(speed=1.0, hold_ratio=0.80))
        downs = [a for a in actions if a.kind == "down"]
        self.assertEqual(len(downs), 4)
        # Durations must reflect true eighth/quarter/half/dotted note lengths (not hardcoded 0.30)
        self.assertLess(downs[0].duration_s, downs[1].duration_s)
        self.assertLess(downs[1].duration_s, downs[2].duration_s)
        self.assertGreater(downs[2].duration_s, 0.70)

        preview = FluteAudioPreview(enabled=False)
        pairs = [(a.midi_pitch, max(0.12, min(1.45, a.duration_s * 1.15))) for a in downs]
        preview.warm_cache(pairs)
        t0 = time.perf_counter()
        for pitch, dur in pairs:
            wav = preview.get_wav(pitch, duration_s=dur)
            self.assertEqual(wav[:4], b"RIFF")
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(elapsed_ms, 5.0, f"Cache hits should be near-instant, got {elapsed_ms:.2f}ms")

    def test_vpop_songs_schedule_holds_rests_and_goertzel_pitch(self) -> None:
        preset = PRESETS["petit_7key"]
        expected = {
            "builtin_cat_doi_noi_sau": (121.5, 50, 15.80),
            "builtin_see_tinh": (98.0, 53, 19.59),
            "builtin_nhat_ky_cua_me": (139.5, 33, 13.76),
            "builtin_bui_phan": (125.0, 48, 17.28),
            "builtin_thang_tu_la_loi_noi_doi": (134.0, 39, 14.33),
            "builtin_song_gio": (120.0, 52, 16.00),
        }

        def _goertzel(samples: list[float], target_hz: float, sr: int = 22050) -> float:
            n = len(samples)
            if n == 0:
                return 0.0
            k = round(n * target_hz / sr)
            coeff = 2.0 * math.cos((2.0 * math.pi * k) / n)
            sp = sp2 = 0.0
            for x in samples:
                s = x + coeff * sp - sp2
                sp2 = sp
                sp = s
            return sp2 * sp2 + sp * sp - coeff * sp * sp2

        with tempfile.TemporaryDirectory() as td:
            lib = SongLibrary(data_dir=Path(td))
            by_id = {s.song_id: s for s in lib.list_songs()}
            cfg = PlaybackConfig(speed=1.0, hold_ratio=0.82, min_hold_ms=48, retrigger_gap_ms=35, monophonic=True)
            for sid, (exp_bpm, exp_notes, exp_dur) in expected.items():
                self.assertIn(sid, by_id)
                song = by_id[sid]
                reparsed, warnings = parse_notation(song.notation, default_bpm=song.bpm, preset=preset)
                self.assertEqual(warnings, [], f"{sid} warnings: {warnings}")
                self.assertAlmostEqual(song.bpm, exp_bpm, places=1)
                self.assertEqual(len(reparsed.events), exp_notes, f"{sid} note count mismatch")
                self.assertAlmostEqual(reparsed.duration_s, exp_dur, delta=0.10, msg=f"{sid} duration mismatch")
                for ev in reparsed.events:
                    self.assertTrue(all(1 <= d <= 7 for d in ev.degrees))
                for a, b in zip(reparsed.events, reparsed.events[1:]):
                    self.assertGreater(b.start_s, a.start_s)

                actions, _total_s = compile_key_schedule(reparsed, preset, cfg)
                downs = [a for a in actions if a.kind == "down"]
                ups = [a for a in actions if a.kind == "up"]
                self.assertEqual(len(downs), exp_notes)
                self.assertEqual(len(ups), exp_notes)
                prev_up: dict[str, float] = {}
                for act in actions:
                    if act.kind == "down":
                        self.assertGreaterEqual(act.duration_s, 0.045, f"{sid} short hold on {act.key_name}")
                        if act.key_name in prev_up:
                            self.assertGreaterEqual(act.time_s - prev_up[act.key_name], 0.032)
                    else:
                        prev_up[act.key_name] = act.time_s

                # Self-record WAV via render_schedule_wav and verify Goertzel dominant pitch on sampled notes
                wav_bytes = render_schedule_wav(actions)
                with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                    sr = wf.getframerate()
                    raw = wf.readframes(wf.getnframes())
                samples = [s / 32768.0 for (s,) in struct.iter_unpack("<h", raw)]
                self.assertGreater(max(abs(x) for x in samples), 0.15)
                step_pick = max(1, len(downs) // 8)
                for ev in downs[::step_pick]:
                    i0 = int((ev.time_s + 0.015) * sr)
                    wlen = min(int(0.14 * sr), int(ev.duration_s * 0.72 * sr))
                    win = samples[i0 : i0 + wlen]
                    best_deg = max(
                        range(1, 8),
                        key=lambda d: _goertzel(win, midi_to_freq(degree_to_midi_pitch(preset, d)), sr),
                    )
                    self.assertEqual(best_deg, ev.degrees[0] if hasattr(ev, "degrees") else ev.degree)

    def test_tkinter_app_lifecycle_smoke(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = tk.Tk()
            root.withdraw()
            app = MusicPlayerApp(
                root,
                sender=MockKeySender(),
                library=SongLibrary(data_dir=Path(td)),
                enable_hotkeys=False,
                dry_run=True,
            )
            try:
                app.switch_tab("library")
                app.switch_tab("editor")
                app.switch_tab("settings")
                app.toggle_theme()
                self.assertEqual(app._theme, "light")
                app.toggle_theme()
                self.assertEqual(app._theme, "dark")
                app.toggle_mini_mode()
                self.assertTrue(app._mini_mode)
                app.toggle_mini_mode()
                self.assertFalse(app._mini_mode)
            finally:
                app.destroy()


if __name__ == "__main__":
    unittest.main()
