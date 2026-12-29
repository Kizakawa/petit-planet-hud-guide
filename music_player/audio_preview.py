# PEP HUD — Copyright (c) 2026 Kizakawa (extension of LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Zero-dependency in-memory flute PCM WAV synthesis & async playback preview."""

from __future__ import annotations

import io
import math
import struct
import sys
import threading
import wave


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
        # Bucket duration to 50ms steps to keep cache tiny and fast
        dur_bucket_ms = max(100, min(900, int(round(duration_s * 20.0) * 50)))
        key = (int(midi_pitch), dur_bucket_ms)
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                return cached
        wav_bytes = synthesize_flute_wav(int(midi_pitch), duration_s=dur_bucket_ms / 1000.0)
        with self._lock:
            if len(self._cache) >= 96:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = wav_bytes
        return wav_bytes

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
