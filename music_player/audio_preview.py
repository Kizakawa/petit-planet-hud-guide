# PEP HUD — Copyright (c) 2026 Kizakawa (extension of LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Zero-dependency in-memory flute PCM WAV synthesis & async playback preview."""

from __future__ import annotations

import io
import math
import struct
import sys
import threading
from typing import Any, Sequence
import wave

from .models import KeyPreset, Song, degree_to_midi_pitch


_SAMPLE_RATE = 22050


def midi_to_freq(midi_pitch: int) -> float:
    return 440.0 * (2.0 ** ((int(midi_pitch) - 69) / 12.0))


def synthesize_flute_wav(midi_pitch: int, duration_s: float = 0.28, volume: float = 0.36) -> bytes:
    """Generate a warm, breathy flute-like 16-bit mono PCM WAV in memory."""
    dur = max(0.08, min(1.5, float(duration_s)))
    n_samples = int(_SAMPLE_RATE * dur)
    freq = midi_to_freq(midi_pitch)
    two_pi = 2.0 * math.pi

    attack_n = max(1, int(_SAMPLE_RATE * min(0.018, dur * 0.2)))
    release_n = max(1, int(_SAMPLE_RATE * min(0.09, dur * 0.35)))
    frames = bytearray(n_samples * 2)

    for i in range(n_samples):
        t = i / _SAMPLE_RATE
        # Soft attack / smooth exponential release envelope
        if i < attack_n:
            env = i / attack_n
        elif i >= n_samples - release_n:
            env = max(0.0, (n_samples - i) / release_n)
        else:
            env = 1.0 - 0.18 * ((i - attack_n) / max(1, n_samples - attack_n - release_n))

        # Subtle flute vibrato after initial attack
        vib = 1.0 + 0.003 * math.sin(two_pi * 5.2 * t) * min(1.0, t / 0.12)
        phase = two_pi * freq * vib * t
        sample = (
            0.78 * math.sin(phase)
            + 0.16 * math.sin(2.0 * phase)
            + 0.06 * math.sin(3.0 * phase)
        )
        val = int(max(-32767, min(32767, round(sample * env * volume * 32767))))
        struct.pack_into("<h", frames, i * 2, val)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(_SAMPLE_RATE)
        wf.writeframes(frames)
    return buf.getvalue()


class FluteAudioPreview:
    """Thread-safe cached local flute preview using ``winsound.SND_MEMORY``."""

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = bool(enabled)
        self._lock = threading.Lock()
        self._cache: dict[tuple[int, int], bytes] = {}
        self._winsound = None
        if sys.platform == "win32":
            try:
                import winsound

                self._winsound = winsound
            except Exception:
                self._winsound = None

    def get_wav(self, midi_pitch: int, duration_s: float = 0.28) -> bytes:
        # Bucket duration to 50ms steps (up to 1500ms for sustained notes)
        dur_bucket_ms = max(100, min(1500, int(round(duration_s * 20.0) * 50)))
        key = (int(midi_pitch), dur_bucket_ms)
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                return cached
        wav_bytes = synthesize_flute_wav(int(midi_pitch), duration_s=dur_bucket_ms / 1000.0)
        with self._lock:
            if len(self._cache) >= 256:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = wav_bytes
        return wav_bytes

    def warm_cache(self, notes: Sequence[tuple[int, float]]) -> None:
        """Pre-synthesize unique ``(midi_pitch, duration_s)`` buffers before playback starts."""
        seen: set[tuple[int, int]] = set()
        for midi_pitch, duration_s in notes:
            dur_bucket_ms = max(100, min(1500, int(round(float(duration_s) * 20.0) * 50)))
            key = (int(midi_pitch), dur_bucket_ms)
            if key in seen:
                continue
            seen.add(key)
            self.get_wav(key[0], duration_s=dur_bucket_ms / 1000.0)

    def play_pitch(self, midi_pitch: int, duration_s: float = 0.28) -> None:
        if not self.enabled or self._winsound is None:
            return
        try:
            wav_bytes = self.get_wav(midi_pitch, duration_s=duration_s)
            flags = self._winsound.SND_MEMORY | self._winsound.SND_ASYNC | self._winsound.SND_NODEFAULT
            self._winsound.PlaySound(wav_bytes, flags)
        except Exception:
            pass

    def stop(self) -> None:
        if self._winsound is None:
            return
        try:
            self._winsound.PlaySound(None, self._winsound.SND_PURGE)
        except Exception:
            pass


def render_song_wav(song: Song, preset: KeyPreset, *, speed: float = 1.0, volume: float = 0.42) -> bytes:
    """Render a full ``Song`` into a 22050 Hz 16-bit mono WAV at exact event timings."""
    eff_speed = max(0.25, min(4.0, float(speed or 1.0)))
    if not song.events:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(_SAMPLE_RATE)
            wf.writeframes(b"\x00\x00" * 256)
        return buf.getvalue()

    tail_s = 0.22
    total_s = max(ev.start_s + max(0.05, ev.duration_s) for ev in song.events) / eff_speed + tail_s + 0.05
    total_n = max(_SAMPLE_RATE // 4, int(math.ceil(total_s * _SAMPLE_RATE)))
    mix = [0.0] * total_n
    two_pi = 2.0 * math.pi
    inv_sr = 1.0 / _SAMPLE_RATE

    for ev in song.events:
        if not ev.degrees:
            continue
        start_i = max(0, int(round((ev.start_s / eff_speed) * _SAMPLE_RATE)))
        dur = max(0.05, ev.duration_s / eff_speed)
        n_samp = min(total_n - start_i, int(round(dur * _SAMPLE_RATE)))
        if n_samp <= 8:
            continue
        attack_n = max(1, int(_SAMPLE_RATE * min(0.015, dur * 0.16)))
        release_n = max(1, int(_SAMPLE_RATE * min(0.055, dur * 0.28)))
        chord_gain = volume / math.sqrt(len(ev.degrees))
        for deg in ev.degrees:
            clamped = max(1, min(len(preset.keys), int(deg)))
            midi_pitch = degree_to_midi_pitch(preset, clamped)
            freq = midi_to_freq(midi_pitch)
            for i in range(n_samp):
                t = i * inv_sr
                if i < attack_n:
                    env = i / attack_n
                elif i >= n_samp - release_n:
                    env = max(0.0, (n_samp - i) / release_n)
                else:
                    env = 1.0 - 0.18 * ((i - attack_n) / max(1, n_samp - attack_n - release_n))
                vib = 1.0 + 0.0025 * math.sin(two_pi * 5.2 * t) * min(1.0, t / 0.12)
                phase = two_pi * freq * vib * t
                sample = (
                    0.78 * math.sin(phase)
                    + 0.16 * math.sin(2.0 * phase)
                    + 0.06 * math.sin(3.0 * phase)
                )
                mix[start_i + i] += sample * env * chord_gain

    frames = bytearray(total_n * 2)
    for i, x in enumerate(mix):
        clamped = math.tanh(x * 1.1)
        val = int(max(-32767, min(32767, round(clamped * 30000.0))))
        struct.pack_into("<h", frames, i * 2, val)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(_SAMPLE_RATE)
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def render_schedule_wav(
    actions: Sequence[Any],
    *,
    transpose_semitones: int = 0,
    volume: float = 0.42,
    tail_s: float = 0.22,
) -> bytes:
    """Self-record compiled ``ScheduledKeyAction`` events at exact down/up timings."""
    paired: list[tuple[float, float, int]] = []
    open_downs: dict[tuple[str, int], float] = {}
    for act in sorted(actions, key=lambda a: (float(a.time_s), 0 if a.kind == "up" else 1)):
        key = (str(getattr(act, "key_name", "")), int(getattr(act, "midi_pitch", 72)))
        t_s = max(0.0, float(act.time_s))
        if act.kind == "down":
            open_downs[key] = t_s
        elif act.kind == "up":
            st = open_downs.pop(key, None)
            if st is not None:
                en = max(st + 0.018, t_s)
                paired.append((st, en, key[1]))
            else:
                dur = max(0.018, float(getattr(act, "duration_s", 0.25)))
                paired.append((max(0.0, t_s - dur), t_s, key[1]))
    for (_kn, pitch), st in open_downs.items():
        paired.append((st, st + 0.12, pitch))

    if not paired:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(_SAMPLE_RATE)
            wf.writeframes(b"\x00\x00" * 256)
        return buf.getvalue()

    total_s = max(en for _st, en, _p in paired) + max(0.05, float(tail_s))
    total_n = max(_SAMPLE_RATE // 4, int(math.ceil(total_s * _SAMPLE_RATE)))
    mix = [0.0] * total_n
    two_pi = 2.0 * math.pi
    inv_sr = 1.0 / _SAMPLE_RATE
    shift = int(transpose_semitones)

    for st, en, pitch in paired:
        start_i = max(0, int(round(st * _SAMPLE_RATE)))
        dur = max(0.018, en - st)
        n_samp = min(total_n - start_i, int(round(dur * _SAMPLE_RATE)))
        if n_samp <= 8:
            continue
        attack_n = max(1, int(_SAMPLE_RATE * min(0.012, dur * 0.18)))
        release_n = max(1, int(_SAMPLE_RATE * min(0.022, dur * 0.28)))
        freq = midi_to_freq(pitch + shift)
        for i in range(n_samp):
            t = i * inv_sr
            if i < attack_n:
                env = i / attack_n
            elif i >= n_samp - release_n:
                env = max(0.0, (n_samp - i) / release_n)
            else:
                env = 1.0 - 0.16 * ((i - attack_n) / max(1, n_samp - attack_n - release_n))
            phase = two_pi * freq * t
            sample = (
                0.78 * math.sin(phase)
                + 0.16 * math.sin(2.0 * phase)
                + 0.06 * math.sin(3.0 * phase)
            )
            mix[start_i + i] += sample * env * volume

    frames = bytearray(total_n * 2)
    for i, x in enumerate(mix):
        clamped = math.tanh(x * 1.1)
        val = int(max(-32767, min(32767, round(clamped * 30000.0))))
        struct.pack_into("<h", frames, i * 2, val)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(_SAMPLE_RATE)
        wf.writeframes(bytes(frames))
    return buf.getvalue()
