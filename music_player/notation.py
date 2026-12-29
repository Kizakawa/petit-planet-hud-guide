# PEP HUD — Copyright (c) 2026 Kizakawa (extension of LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Easy text / numbered / solfège / key-letter notation parser for Petit Planet."""

from __future__ import annotations

import re

from .models import KeyPreset, NoteEvent, PRESETS, Song, degree_to_midi_pitch


_DIRECTIVE_RE = re.compile(r"^\s*#\s*(title|artist|bpm|preset)\s*:\s*(.+?)\s*$", re.IGNORECASE)
_DURATION_SUFFIX_RE = re.compile(r"^(.*?)(?:(:|\*|/)(\d+(?:\.\d+)?))?(\.{1,2})?$")
_SOLFEGE_MAP: dict[str, int] = {
    "do": 1,
    "re": 2,
    "mi": 3,
    "fa": 4,
    "so": 5,
    "sol": 5,
    "la": 6,
    "ti": 7,
    "si": 7,
}
_REST_TOKENS: frozenset[str] = frozenset({"0", ".", "_", "r", "R", "~"})


def _parse_duration_suffix(raw: str) -> tuple[str, float]:
    """Split a token into ``(core, beat_multiplier)`` supporting ``:2``, ``/2``, ``*2``, ``.``."""
    m = _DURATION_SUFFIX_RE.match(raw)
    if not m:
        return raw, 1.0
    core, op, num_str, dots = m.group(1), m.group(2), m.group(3), m.group(4)
    if not core:
        return raw, 1.0
    mult = 1.0
    if op and num_str:
        val = float(num_str)
        if val > 0:
            if op == "/":
                mult = 1.0 / val
            else:
                mult = val
    if dots:
        mult *= 1.5 if len(dots) == 1 else 1.75
    return core, max(0.0625, min(16.0, mult))


def _fold_degree(raw_deg: int, octave_shift: int, max_degree: int) -> int:
    """Fold a 1-based diatonic degree + octave shift into ``1..max_degree``."""
    if max_degree <= 0:
        return 1
    zero_based = (raw_deg - 1) + (octave_shift * 7)
    if 0 <= zero_based < max_degree:
        return zero_based + 1
    if max_degree <= 7:
        return (zero_based % max_degree) + 1
    # For 15/21-key presets, clamp by folding octaves into valid range
    while zero_based < 0:
        zero_based += 7
    while zero_based >= max_degree:
        zero_based -= 7
    return max(1, min(max_degree, zero_based + 1))


def _parse_single_note_atom(atom: str, preset: KeyPreset, key_to_deg: dict[str, int]) -> int | None:
    """Parse one atomic pitch token (number, solfège, or preset key letter)."""
    tok = atom.strip()
    if not tok:
        return None

    # Count leading/trailing octave markers
    octave = 0
    while tok.startswith(("+", "^")):
        octave += 1
        tok = tok[1:]
    while tok.startswith(","):
        octave -= 1
        tok = tok[1:]
    if tok.startswith("-") and len(tok) > 1 and tok[1].isdigit():
        octave -= 1
        tok = tok[1:]
    while tok.endswith(("'", "’", "°")):
        octave += 1
        tok = tok[:-1]
    while tok.endswith(","):
        octave -= 1
        tok = tok[:-1]

    if not tok:
        return None

    max_deg = len(preset.keys)

    # 1. Scale digit 1..7 (or multi-digit for wider presets)
    if tok.isdigit():
        deg = int(tok)
        if 1 <= deg <= 7:
            return _fold_degree(deg, octave, max_deg)
        if 1 <= deg <= max_deg:
            return _fold_degree(deg, octave, max_deg)
        return None

    # 2. Active preset key letter (case-insensitive)
    upper = tok.upper()
    if upper in key_to_deg and octave == 0:
        return key_to_deg[upper]
    if upper in key_to_deg:
        return _fold_degree(key_to_deg[upper], octave, max_deg)

    # 3. Solfège names (do re mi fa so/sol la ti/si)
    low = tok.casefold()
    if low in _SOLFEGE_MAP:
        return _fold_degree(_SOLFEGE_MAP[low], octave, max_deg)

    return None


def _tokenize_line(line: str) -> list[str]:
    """Tokenize a notation line preserving ``(...)`` chords and ``[...]`` subdivisions."""
    tokens: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch.isspace() or ch in ("|", "‖", "¦"):
            i += 1
            continue
        if ch in ("(", "["):
            close_ch = ")" if ch == "(" else "]"
            depth = 1
            j = i + 1
            while j < n and depth > 0:
                if line[j] == ch:
                    depth += 1
                elif line[j] == close_ch:
                    depth -= 1
                j += 1
            # Attach optional duration suffix right after closing bracket
            while j < n and not line[j].isspace() and line[j] not in ("|", "(", "[", ")", "]"):
                j += 1
            tokens.append(line[i:j])
            i = j
            continue
        # Handle inline comments //
        if ch == "/" and i + 1 < n and line[i + 1] == "/":
            break
        if ch == "#":
            break
        j = i
        while j < n and not line[j].isspace() and line[j] not in ("|", "(", "[", "#"):
            if line[j] == "/" and j + 1 < n and line[j + 1] == "/":
                break
            j += 1
        tokens.append(line[i:j])
        i = j
    return tokens


def parse_notation(
    text: str,
    *,
    default_bpm: float = 110.0,
    preset: KeyPreset | None = None,
    title: str = "Bài nhạc tùy chỉnh",
    song_id: str = "custom",
    artist: str = "",
) -> tuple[Song, list[str]]:
    """Parse flexible sheet notation into a ``Song`` plus any non-fatal warnings."""
    active_preset = preset or PRESETS["petit_7key"]
    cur_title = str(title or "Bài nhạc tùy chỉnh")
    cur_artist = str(artist or "")
    cur_bpm = max(30.0, min(360.0, float(default_bpm or 110.0)))
    warnings: list[str] = []

    raw_lines = str(text or "").splitlines()
    body_lines: list[str] = []
    for raw in raw_lines:
        m = _DIRECTIVE_RE.match(raw)
        if m:
            key = m.group(1).casefold()
            val = m.group(2).strip()
            if key == "title" and val:
                cur_title = val
            elif key == "artist":
                cur_artist = val
            elif key == "bpm":
                try:
                    cur_bpm = max(30.0, min(360.0, float(val)))
                except ValueError:
                    warnings.append(f"BPM không hợp lệ: '{val}' (dùng {cur_bpm:g})")
            elif key == "preset" and val in PRESETS and preset is None:
                active_preset = PRESETS[val]
            continue
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("//"):
            continue
        body_lines.append(stripped)

    beat_s = 60.0 / cur_bpm
    key_to_deg = {k.upper(): idx + 1 for idx, k in enumerate(active_preset.keys)}

    events: list[NoteEvent] = []
    cur_s = 0.0

    def _emit_chord(degrees: tuple[int, ...], dur_beats: float) -> None:
        nonlocal cur_s
        dur_s = max(0.05, dur_beats * beat_s)
        unique_sorted = tuple(sorted(set(degrees)))
        lbl = "+".join(
            active_preset.labels[d - 1].split()[0] if 1 <= d <= len(active_preset.labels) else str(d)
            for d in unique_sorted
        )
        m_notes = tuple(degree_to_midi_pitch(active_preset, d) for d in unique_sorted)
        events.append(NoteEvent(start_s=cur_s, duration_s=dur_s, degrees=unique_sorted, label=lbl, midi_notes=m_notes))
        cur_s += dur_s

    def _handle_token(tok: str, scale_beats: float, line_no: int) -> None:
        nonlocal cur_s
        t = tok.strip()
        if not t:
            return

        # Bracket subdivision: [1 2] or [1 2 3 4] or [1234] divides scale_beats evenly
        if t.startswith("[") and "]" in t:
            end_idx = t.rfind("]")
            inner = t[1:end_idx].strip()
            suffix = t[end_idx + 1 :]
            _, outer_mult = _parse_duration_suffix("x" + suffix) if suffix else ("x", 1.0)
            total_beats = scale_beats * outer_mult
            sub_tokens = _tokenize_line(inner)
            # If user wrote compact digits like [1234] with no spaces, split into single chars
            if len(sub_tokens) == 1 and re.fullmatch(r"[0-7._rR~]+", sub_tokens[0]) and len(sub_tokens[0]) > 1:
                sub_tokens = list(sub_tokens[0])
            if not sub_tokens:
                return
            per_sub = total_beats / len(sub_tokens)
            for st in sub_tokens:
                _handle_token(st, per_sub, line_no)
            return

        # Chord: (135) or (1 3 5) or (A D J)
        if t.startswith("(") and ")" in t:
            end_idx = t.rfind(")")
            inner = t[1:end_idx].strip()
            suffix = t[end_idx + 1 :]
            _, mult = _parse_duration_suffix("x" + suffix) if suffix else ("x", 1.0)
            dur_beats = scale_beats * mult
            parts = _tokenize_line(inner)
            degrees: list[int] = []
            if len(parts) == 1 and re.fullmatch(r"[1-7]+", parts[0]) and len(parts[0]) > 1:
                parts = list(parts[0])
            elif len(parts) == 1 and all(ch.upper() in key_to_deg for ch in parts[0]) and len(parts[0]) > 1:
                parts = list(parts[0])
            for pt in parts:
                deg = _parse_single_note_atom(pt, active_preset, key_to_deg)
                if deg is not None:
                    degrees.append(deg)
                else:
                    warnings.append(f"Dòng {line_no}: không hiểu nốt '{pt}' trong hợp âm '{t}'")
            if degrees:
                _emit_chord(tuple(degrees), dur_beats)
            else:
                cur_s += dur_beats * beat_s
            return

        # Handle pure sustain '-' or '-:0.5' or '-/2' or '-*2'
        if t == "-" or re.fullmatch(r"-(?:[:*/]\d+(?:\.\d+)?)?\.{0,2}", t):
            _, mult = _parse_duration_suffix("x" + t[1:]) if len(t) > 1 else ("x", 1.0)
            ext_s = scale_beats * mult * beat_s
            if events:
                prev = events[-1]
                events[-1] = NoteEvent(
                    start_s=prev.start_s,
                    duration_s=prev.duration_s + ext_s,
                    degrees=prev.degrees,
                    label=prev.label,
                    midi_notes=prev.midi_notes,
                )
            cur_s += ext_s
            return

        core, mult = _parse_duration_suffix(t)
        dur_beats = scale_beats * mult

        if core in _REST_TOKENS:
            cur_s += dur_beats * beat_s
            return

        deg = _parse_single_note_atom(core, active_preset, key_to_deg)
        if deg is not None:
            _emit_chord((deg,), dur_beats)
            return

        # Compact digit run like "123" or "5565" outside brackets plays sequentially (each scaled)
        if re.fullmatch(r"[1-7]+", core) and len(core) > 1:
            for ch in core:
                d = _parse_single_note_atom(ch, active_preset, key_to_deg)
                if d is not None:
                    _emit_chord((d,), dur_beats)
            return

        warnings.append(f"Dòng {line_no}: bỏ qua ký hiệu không hiểu '{t}'")

    for idx, line in enumerate(body_lines, start=1):
        for tok in _tokenize_line(line):
            _handle_token(tok, 1.0, idx)

    info = f"{len(events)} nốt · {cur_s:.1f}s · {cur_bpm:g} BPM"
    song = Song(
        song_id=song_id,
        title=cur_title,
        artist=cur_artist,
        bpm=cur_bpm,
        preset_id=active_preset.preset_id,
        source_kind="notation",
        notation=str(text or ""),
        events=tuple(events),
        notes_info=info,
    )
    return song, warnings
