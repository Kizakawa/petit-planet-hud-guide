# PEP HUD — Copyright (c) 2026 Kizakawa (extension of LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""High-precision background playback engine with stuck-key protection."""

from __future__ import annotations

from dataclasses import dataclass
import random
import threading
import time
from typing import Callable

from .audio_preview import FluteAudioPreview
from .key_sender import (
    HighResTimerGuard,
    KeySenderProtocol,
    focus_window,
    get_foreground_window_info,
)
from .models import KeyPreset, Song, degree_to_midi_pitch


@dataclass(slots=True)
class PlaybackConfig:
    speed: float = 1.0
    countdown_s: float = 3.0
    hold_ratio: float = 0.80
    min_hold_ms: int = 55
    retrigger_gap_ms: int = 42
    humanize_ms: int = 0
    loop: bool = False
    monophonic: bool = True
    preview_only: bool = False
    target_hwnd: int = 0
    require_target_focus: bool = False


@dataclass(frozen=True, slots=True)
class ScheduledKeyAction:
    time_s: float
    kind: str  # "down" | "up"
    degree: int
    key_name: str
    midi_pitch: int
    duration_s: float = 0.30


def compile_key_schedule(
    song: Song,
    preset: KeyPreset,
    config: PlaybackConfig,
    *,
    rng: random.Random | None = None,
) -> tuple[list[ScheduledKeyAction], float]:
    """Compile a ``Song`` into strictly paired key-down / key-up actions.

    Guarantees:
    - Every ``down`` has a matching ``up`` with ``end_s > start_s``.
    - Same-key retriggers are separated by at least ``retrigger_gap_ms``.
    - In ``monophonic`` mode, only one note holds at a time (truncated before next note).
    """
    if not song.events or not preset.keys:
        return [], 0.0

    speed = max(0.25, min(4.0, float(config.speed or 1.0)))
    hold_ratio = max(0.25, min(0.98, float(config.hold_ratio or 0.80)))
    min_hold_s = max(0.02, float(config.min_hold_ms) / 1000.0)
    gap_s = max(0.012, float(config.retrigger_gap_ms) / 1000.0)
    humanize_s = max(0.0, float(config.humanize_ms) / 1000.0)
    rand = rng or random.Random(0)

    # First build (start_s, end_s, degree, key_name, midi_pitch) spans
    sorted_events = sorted(song.events, key=lambda e: e.start_s)
    spans: list[tuple[float, float, int, str, int]] = []

    for idx, ev in enumerate(sorted_events):
        if not ev.degrees:
            continue
        base_start = max(0.0, ev.start_s / speed)
        jitter = rand.uniform(-humanize_s, humanize_s) if humanize_s > 0 else 0.0
        start_s = max(0.0, base_start + jitter)
        raw_dur = max(0.04, ev.duration_s / speed)
        hold_s = max(min_hold_s, raw_dur * hold_ratio)

        # In monophonic flute mode, keep highest note and truncate before next event
        if config.monophonic:
            chosen_deg = max(ev.degrees)
            deg_list = [chosen_deg]
            if idx + 1 < len(sorted_events):
                next_start = max(0.0, sorted_events[idx + 1].start_s / speed)
                max_end = next_start - gap_s
                if max_end > start_s + 0.018:
                    hold_s = min(hold_s, max_end - start_s)
                else:
                    hold_s = max(0.018, min(hold_s, max(0.018, next_start - start_s - 0.004)))
        else:
            deg_list = list(sorted(set(ev.degrees)))

        end_s = start_s + max(0.018, hold_s)
        for deg in deg_list:
            clamped_deg = max(1, min(len(preset.keys), int(deg)))
            key_name = preset.keys[clamped_deg - 1].upper()
            pitch = degree_to_midi_pitch(preset, clamped_deg)
            spans.append((start_s, end_s, clamped_deg, key_name, pitch))

    # Enforce same-key retrigger gap by trimming any earlier overlapping span for the same key
    spans.sort(key=lambda s: (s[0], s[2]))
    last_idx_for_key: dict[str, int] = {}
    adjusted: list[tuple[float, float, int, str, int]] = []
    for sp in spans:
        st, en, deg, key_name, pitch = sp
        prev_i = last_idx_for_key.get(key_name)
        if prev_i is not None:
            p_st, p_en, p_deg, p_key, p_pitch = adjusted[prev_i]
            if p_en > st - gap_s:
                trimmed_en = max(p_st + 0.015, st - gap_s)
                adjusted[prev_i] = (p_st, trimmed_en, p_deg, p_key, p_pitch)
                if st < trimmed_en + 0.005:
                    st = trimmed_en + 0.005
                    en = max(en, st + 0.018)
        last_idx_for_key[key_name] = len(adjusted)
        adjusted.append((st, en, deg, key_name, pitch))

    actions: list[ScheduledKeyAction] = []
    total_s = 0.0
    for st, en, deg, key_name, pitch in adjusted:
        span_dur = max(0.018, en - st)
        actions.append(ScheduledKeyAction(st, "down", deg, key_name, pitch, duration_s=span_dur))
        actions.append(ScheduledKeyAction(en, "up", deg, key_name, pitch, duration_s=span_dur))
        if en > total_s:
            total_s = en

    # Release ("up") before press ("down") when timestamps match
    actions.sort(key=lambda a: (a.time_s, 0 if a.kind == "up" else 1, a.degree))
    return actions, total_s


class PlaybackEngine:
    """Thread-safe playback controller driving keyboard input and/or audio preview."""

    def __init__(
        self,
        sender: KeySenderProtocol,
        preview: FluteAudioPreview | None = None,
        on_event: Callable[[str, dict], None] | None = None,
    ) -> None:
        self._sender = sender
        self._preview = preview
        self._on_event = on_event
        self._lock = threading.Lock()
        self._state = "idle"  # "idle" | "countdown" | "playing" | "paused"
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()  # set = running, clear = paused
        self._pause_event.set()
        self._thread: threading.Thread | None = None
        self._own_hwnds: set[int] = set()

    def set_own_hwnds(self, hwnds: set[int]) -> None:
        with self._lock:
            self._own_hwnds = set(hwnds)

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    @property
    def is_active(self) -> bool:
        return self.state in ("countdown", "playing", "paused")

    def _emit(self, kind: str, **payload) -> None:
        if self._on_event is not None:
            try:
                self._on_event(kind, payload)
            except Exception:
                pass

    def _set_state(self, new_state: str, reason: str = "") -> None:
        with self._lock:
            self._state = new_state
        self._emit("state", state=new_state, reason=reason)

    def start(self, song: Song, preset: KeyPreset, config: PlaybackConfig) -> bool:
        """Start playing ``song`` on a background worker thread."""
        if not song.events:
            self._emit("error", message="Bài nhạc không có nốt nào để phát.")
            return False
        self.stop()
        self._stop_event.clear()
        self._pause_event.set()
        self._thread = threading.Thread(
            target=self._run,
            args=(song, preset, config),
            name="petit-music-playback",
            daemon=True,
        )
        self._thread.start()
        return True

    def toggle_pause(self) -> str:
        cur = self.state
        if cur == "playing":
            self._pause_event.clear()
            self._sender.release_all()
            self._set_state("paused", reason="user")
            return "paused"
        if cur == "paused":
            self._pause_event.set()
            self._set_state("playing", reason="user")
            return "playing"
        return cur

    def stop(self) -> None:
        self._stop_event.set()
        self._pause_event.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._thread = None
        self._sender.release_all()
        if self._preview is not None:
            self._preview.stop()
        if self.state != "idle":
            self._set_state("idle", reason="stopped")

    def _wait_until(self, target_t: float) -> bool:
        """Wait until ``time.perf_counter() >= target_t``. Return False if stopped."""
        while not self._stop_event.is_set():
            rem = target_t - time.perf_counter()
            if rem <= 0.0:
                return True
            if rem > 0.004:
                self._stop_event.wait(min(rem - 0.002, 0.05))
            elif rem > 0.0012:
                time.sleep(0.001)
            else:
                # Tight spin for final ~1.2ms for crisp musical rhythm
                pass
        return False

    def _run(self, song: Song, preset: KeyPreset, config: PlaybackConfig) -> None:
        try:
            actions, total_s = compile_key_schedule(song, preset, config)
            if not actions:
                self._emit("error", message="Không tạo được chuỗi phím hợp lệ.")
                return

            # Pre-warm preview WAV cache before playback starts to eliminate synthesis jitter
            if config.preview_only and self._preview is not None:
                self._preview.warm_cache(
                    [(a.midi_pitch, max(0.12, min(1.45, a.duration_s * 1.15))) for a in actions if a.kind == "down"]
                )

            # Countdown (skipped in preview-only mode if user wants instant sound, else honor config)
            countdown_s = 0.0 if config.preview_only else max(0.0, float(config.countdown_s))
            if countdown_s > 0.0:
                self._set_state("countdown")
                end_cd = time.perf_counter() + countdown_s
                last_shown = -1
                while not self._stop_event.is_set():
                    rem = end_cd - time.perf_counter()
                    if rem <= 0.0:
                        break
                    shown = max(1, int(rem + 0.99))
                    if shown != last_shown:
                        last_shown = shown
                        self._emit("countdown", remaining=rem, seconds=shown)
                    self._stop_event.wait(0.05)
                if self._stop_event.is_set():
                    return

            # Optional target window focus right before sending first keypress
            if not config.preview_only and config.target_hwnd:
                focus_window(config.target_hwnd)
                self._stop_event.wait(0.06)

            self._set_state("playing")

            with HighResTimerGuard(1):
                loop_pass = 0
                while not self._stop_event.is_set():
                    loop_pass += 1
                    start_t = time.perf_counter()
                    paused_accum = 0.0
                    last_progress_emit = 0.0
                    active_notes: dict[int, float] = {}

                    for action in actions:
                        if self._stop_event.is_set():
                            break

                        # Handle pause cleanly without losing position
                        if not self._pause_event.is_set():
                            p_start = time.perf_counter()
                            self._sender.release_all()
                            for deg in list(active_notes.keys()):
                                self._emit("note_off", degree=deg)
                            active_notes.clear()
                            while not self._pause_event.is_set() and not self._stop_event.is_set():
                                self._stop_event.wait(0.04)
                            paused_accum += time.perf_counter() - p_start
                            if self._stop_event.is_set():
                                break

                        # Optional auto-pause if user switches away from the target game window
                        if (
                            not config.preview_only
                            and config.require_target_focus
                            and config.target_hwnd
                            and action.kind == "down"
                        ):
                            fg_hwnd, _fg_title = get_foreground_window_info()
                            with self._lock:
                                own = set(self._own_hwnds)
                            if fg_hwnd and fg_hwnd != config.target_hwnd and fg_hwnd not in own:
                                self._pause_event.clear()
                                self._sender.release_all()
                                self._set_state("paused", reason="focus_lost")
                                p_start = time.perf_counter()
                                while not self._pause_event.is_set() and not self._stop_event.is_set():
                                    self._stop_event.wait(0.05)
                                paused_accum += time.perf_counter() - p_start
                                if self._stop_event.is_set():
                                    break

                        target_t = start_t + paused_accum + action.time_s
                        if not self._wait_until(target_t):
                            break

                        # Emit progress at ~20 Hz max so UI stays buttery smooth
                        elapsed = action.time_s
                        if elapsed - last_progress_emit >= 0.05 or action == actions[-1]:
                            last_progress_emit = elapsed
                            self._emit("progress", elapsed_s=elapsed, total_s=total_s, loop=loop_pass)

                        if action.kind == "down":
                            if not config.preview_only:
                                self._sender.key_down(action.key_name)
                            if config.preview_only and self._preview is not None:
                                self._preview.play_pitch(
                                    action.midi_pitch,
                                    duration_s=max(0.12, min(1.45, action.duration_s * 1.15)),
                                )
                            active_notes[action.degree] = action.time_s
                            self._emit("note_on", degree=action.degree, key_name=action.key_name)
                        else:
                            if not config.preview_only:
                                self._sender.key_up(action.key_name)
                            active_notes.pop(action.degree, None)
                            self._emit("note_off", degree=action.degree, key_name=action.key_name)

                    # End of pass cleanup
                    self._sender.release_all()
                    for deg in list(active_notes.keys()):
                        self._emit("note_off", degree=deg)

                    if not config.loop or self._stop_event.is_set():
                        break
                    # Small breathing gap before looping
                    self._stop_event.wait(0.35)

            if not self._stop_event.is_set():
                self._emit("finished", total_s=total_s)
        except Exception as exc:
            self._emit("error", message=str(exc))
        finally:
            self._sender.release_all()
            with self._lock:
                self._state = "idle"
            self._emit("state", state="idle", reason="done")
