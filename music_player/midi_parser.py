# PEP HUD — Copyright (c) 2026 Kizakawa (extension of LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pure-Python Standard MIDI File (Format 0 & 1) parser with 7-key auto-transpose."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import struct
from typing import Sequence

from .models import KeyPreset, NoteEvent, PRESETS, Song, degree_to_midi_pitch


_C_MAJOR_PCS: frozenset[int] = frozenset({0, 2, 4, 5, 7, 9, 11})
_PC_TO_DEGREE: dict[int, int] = {0: 1, 2: 2, 4: 3, 5: 4, 7: 5, 9: 6, 11: 7}
_SHARP_SNAP_TO_DEGREE: dict[int, int] = {
    0: 1, 1: 1, 2: 2, 3: 3, 4: 3, 5: 4,
    6: 4, 7: 5, 8: 5, 9: 6, 10: 7, 11: 7,
}


@dataclass(frozen=True, slots=True)
class RawMidiNote:
    track_index: int
    track_name: str
    channel: int
    pitch: int
    velocity: int
    start_s: float
    duration_s: float


@dataclass(frozen=True, slots=True)
class MidiInspectInfo:
    filename: str
    fmt: int
    ticks_per_beat: int
    track_count: int
    initial_bpm: float
    duration_s: float
    total_notes: int
    tracks: tuple[tuple[int, str, int], ...]  # (track_index, track_name, note_count)


@dataclass(frozen=True, slots=True)
class MidiFitReport:
    transpose: int
    in_scale_ratio: float
    input_notes: int
    emitted_events: int
    skipped_accidentals: int
    snapped_accidentals: int


def _read_vlq(buf: bytes, pos: int, end: int) -> tuple[int, int]:
    val = 0
    while pos < end:
        byte = buf[pos]
        pos += 1
        val = (val << 7) | (byte & 0x7F)
        if not (byte & 0x80):
            return val, pos
    return val, pos


def _tick_to_seconds(tick: int, tempo_map: list[tuple[int, int]], ticks_per_beat: int) -> float:
    """Convert absolute MIDI ticks to seconds using a sorted ``(tick, us_per_beat)`` map."""
    if ticks_per_beat <= 0:
        return 0.0
    total_s = 0.0
    prev_tick = 0
    cur_us = 500_000  # default 120 BPM
    for map_tick, us_per_beat in tempo_map:
        if map_tick >= tick:
            break
        if map_tick > prev_tick:
            total_s += (map_tick - prev_tick) * cur_us / (1_000_000.0 * ticks_per_beat)
            prev_tick = map_tick
        cur_us = us_per_beat
    if tick > prev_tick:
        total_s += (tick - prev_tick) * cur_us / (1_000_000.0 * ticks_per_beat)
    return total_s


def inspect_midi_bytes(data: bytes, filename: str = "song.mid") -> tuple[MidiInspectInfo, list[RawMidiNote]]:
    """Parse binary Standard MIDI File bytes (Format 0 or 1) using pure stdlib."""
    if len(data) < 14 or data[:4] != b"MThd":
        raise ValueError("File không đúng định dạng Standard MIDI (thiếu header MThd).")

    hdr_len = struct.unpack(">I", data[4:8])[0]
    if hdr_len < 6 or 8 + hdr_len > len(data):
        raise ValueError("Header MIDI bị lỗi hoặc cắt cụt.")

    fmt, n_tracks, division = struct.unpack(">HHH", data[8:14])
    if division & 0x8000:
        raise ValueError("Chưa hỗ trợ SMPTE timecode MIDI; hãy dùng file MIDI theo tick/beat.")
    ticks_per_beat = max(1, division)

    pos = 8 + hdr_len
    raw_tempo_events: list[tuple[int, int]] = [(0, 500_000)]
    track_notes_ticks: list[tuple[int, str, int, int, int, int, int]] = []  # trk,name,ch,pitch,vel,start_t,end_t
    track_names: dict[int, str] = {}

    for trk_idx in range(n_tracks):
        if pos + 8 > len(data):
            break
        chunk_id = data[pos : pos + 4]
        chunk_len = struct.unpack(">I", data[pos + 4 : pos + 8])[0]
        pos += 8
        chunk_end = min(len(data), pos + chunk_len)
        if chunk_id != b"MTrk":
            pos = chunk_end
            continue

        cur_tick = 0
        running_status = 0
        t_name = f"Track {trk_idx + 1}"
        active_notes: dict[tuple[int, int], list[tuple[int, int]]] = {}
        t_pos = pos

        while t_pos < chunk_end:
            delta, t_pos = _read_vlq(data, t_pos, chunk_end)
            cur_tick += delta
            if t_pos >= chunk_end:
                break

            byte = data[t_pos]
            if byte == 0xFF:
                # Meta event
                t_pos += 1
                if t_pos >= chunk_end:
                    break
                meta_type = data[t_pos]
                t_pos += 1
                meta_len, t_pos = _read_vlq(data, t_pos, chunk_end)
                meta_end = min(chunk_end, t_pos + meta_len)
                payload = data[t_pos:meta_end]
                t_pos = meta_end
                if meta_type == 0x51 and len(payload) == 3:
                    us_per_beat = (payload[0] << 16) | (payload[1] << 8) | payload[2]
                    if us_per_beat > 0:
                        raw_tempo_events.append((cur_tick, us_per_beat))
                elif meta_type == 0x03 and payload:
                    try:
                        decoded = payload.decode("utf-8", errors="ignore").strip()
                    except Exception:
                        decoded = ""
                    if decoded:
                        t_name = decoded
                elif meta_type == 0x2F:
                    break
                continue

            if byte in (0xF0, 0xF7):
                # SysEx event
                t_pos += 1
                sysex_len, t_pos = _read_vlq(data, t_pos, chunk_end)
                t_pos = min(chunk_end, t_pos + sysex_len)
                continue

            if byte & 0x80:
                status = byte
                running_status = status
                t_pos += 1
            else:
                if running_status == 0:
                    t_pos += 1
                    continue
                status = running_status

            msg_type = status & 0xF0
            channel = status & 0x0F

            if msg_type in (0xC0, 0xD0):
                t_pos = min(chunk_end, t_pos + 1)
                continue
            if msg_type in (0x80, 0x90, 0xA0, 0xB0, 0xE0):
                if t_pos + 2 > chunk_end:
                    break
                d1 = data[t_pos] & 0x7F
                d2 = data[t_pos + 1] & 0x7F
                t_pos += 2

                # Automatically skip standard MIDI percussion channel 10 (index 9)
                if channel == 9:
                    continue

                if msg_type == 0x90 and d2 > 0:
                    active_notes.setdefault((channel, d1), []).append((cur_tick, d2))
                elif msg_type == 0x80 or (msg_type == 0x90 and d2 == 0):
                    stack = active_notes.get((channel, d1))
                    if stack:
                        st_tick, vel = stack.pop(0)
                        if cur_tick > st_tick:
                            track_notes_ticks.append((trk_idx, t_name, channel, d1, vel, st_tick, cur_tick))
                continue

            # Unknown status byte; skip safely
            t_pos += 1

        # Cap any unclosed notes safely at 1 beat
        for (channel, pitch), stack in active_notes.items():
            for st_tick, vel in stack:
                end_tick = max(st_tick + ticks_per_beat, cur_tick)
                end_tick = min(end_tick, st_tick + ticks_per_beat * 2)
                track_notes_ticks.append((trk_idx, t_name, channel, pitch, vel, st_tick, end_tick))

        track_names[trk_idx] = t_name
        pos = chunk_end

    # Deduplicate tempo events at identical ticks (keep last)
    tempo_dict: dict[int, int] = {}
    for t_tick, us in sorted(raw_tempo_events, key=lambda x: x[0]):
        tempo_dict[t_tick] = us
    tempo_map = sorted(tempo_dict.items(), key=lambda x: x[0])
    initial_us = tempo_map[0][1] if tempo_map else 500_000
    initial_bpm = round(60_000_000.0 / max(1, initial_us), 2)

    notes: list[RawMidiNote] = []
    counts_by_track: dict[int, int] = {}
    for trk_idx, t_name, channel, pitch, vel, st_tick, end_tick in track_notes_ticks:
        st_s = _tick_to_seconds(st_tick, tempo_map, ticks_per_beat)
        en_s = _tick_to_seconds(end_tick, tempo_map, ticks_per_beat)
        dur_s = max(0.04, en_s - st_s)
        notes.append(
            RawMidiNote(
                track_index=trk_idx,
                track_name=t_name,
                channel=channel,
                pitch=pitch,
                velocity=vel,
                start_s=st_s,
                duration_s=dur_s,
            )
        )
        counts_by_track[trk_idx] = counts_by_track.get(trk_idx, 0) + 1

    notes.sort(key=lambda n: (n.start_s, n.pitch))
    duration_s = max((n.start_s + n.duration_s for n in notes), default=0.0)
    tracks_summary = tuple(
        (idx, track_names.get(idx, f"Track {idx + 1}"), cnt)
        for idx, cnt in sorted(counts_by_track.items())
    )
    info = MidiInspectInfo(
        filename=filename,
        fmt=fmt,
        ticks_per_beat=ticks_per_beat,
        track_count=n_tracks,
        initial_bpm=initial_bpm,
        duration_s=duration_s,
        total_notes=len(notes),
        tracks=tracks_summary,
    )
    return info, notes


def inspect_midi_file(path: str | Path) -> tuple[MidiInspectInfo, list[RawMidiNote]]:
    p = Path(path)
    return inspect_midi_bytes(p.read_bytes(), filename=p.name)


def _find_best_transpose(pitches: Sequence[int]) -> tuple[int, float]:
    """Evaluate shifts ``-6..+5`` against C major diatonic scale; break ties by smallest ``abs(shift)``."""
    if not pitches:
        return 0, 1.0
    candidates = sorted(range(-6, 6), key=lambda s: (abs(s), -s))
    best_shift = 0
    best_ratio = -1.0
    total = float(len(pitches))
    for shift in candidates:
        hits = sum(1 for p in pitches if ((p + shift) % 12) in _C_MAJOR_PCS)
        ratio = hits / total
        if ratio > best_ratio + 1e-9:
            best_ratio = ratio
            best_shift = shift
    return best_shift, best_ratio


def _pitch_to_preset_degree(
    pitch: int,
    preset: KeyPreset,
    *,
    center_midi: int,
    accidental_policy: str,
) -> tuple[int | None, bool]:
    """Map a transposed MIDI pitch into ``1..len(preset.keys)``. Returns ``(degree, was_accidental)``."""
    pc = pitch % 12
    was_accidental = pc not in _C_MAJOR_PCS
    if was_accidental:
        if accidental_policy == "skip":
            return None, True
        diatonic_deg = _SHARP_SNAP_TO_DEGREE[pc]
    else:
        diatonic_deg = _PC_TO_DEGREE[pc]

    max_deg = len(preset.keys)
    if max_deg <= 7:
        return max(1, min(max_deg, diatonic_deg)), was_accidental

    # Center multi-octave presets around the song's median octave
    base_oct = (center_midi // 12) * 12
    # Preset semitones may start at -12 (3-octave) or 0 (2-octave)
    cand_midi = ((pitch // 12) * 12) + preset.semitones[diatonic_deg - 1]
    rel_semis = cand_midi - base_oct
    # Fold into [min_semi, max_semi]
    lo = min(preset.semitones)
    hi = max(preset.semitones)
    while rel_semis < lo:
        rel_semis += 12
    while rel_semis > hi:
        rel_semis -= 12

    # Choose closest matching preset slot
    best_idx = 0
    best_dist = 999
    for idx, semi in enumerate(preset.semitones):
        dist = abs(semi - rel_semis)
        if dist < best_dist:
            best_dist = dist
            best_idx = idx
    return best_idx + 1, was_accidental


def fit_midi_to_preset(
    notes: Sequence[RawMidiNote],
    preset: KeyPreset | None = None,
    *,
    title: str = "MIDI Song",
    bpm: float = 120.0,
    track_filter: int | None = None,
    transpose: int | None = None,
    monophonic: bool = True,
    accidental_policy: str = "snap",
    song_id: str = "midi_import",
) -> tuple[Song, MidiFitReport]:
    """Fit parsed MIDI notes onto ``preset`` with optional auto-transpose & chord folding."""
    active_preset = preset or PRESETS["petit_7key"]
    filtered = [n for n in notes if track_filter is None or n.track_index == track_filter]
    filtered.sort(key=lambda n: (n.start_s, n.pitch))

    if not filtered:
        report = MidiFitReport(0, 1.0, 0, 0, 0, 0)
        return Song(song_id=song_id, title=title, bpm=bpm, preset_id=active_preset.preset_id, source_kind="midi"), report

    if transpose is None:
        shift, ratio = _find_best_transpose([n.pitch for n in filtered])
    else:
        shift = int(transpose)
        hits = sum(1 for n in filtered if ((n.pitch + shift) % 12) in _C_MAJOR_PCS)
        ratio = hits / float(len(filtered))

    transposed_pitches = sorted(n.pitch + shift for n in filtered)
    center_midi = transposed_pitches[len(transposed_pitches) // 2]

    # Map notes and group simultaneous onsets within 20ms
    mapped_groups: list[list[tuple[float, float, int, int]]] = []
    skipped = 0
    snapped = 0
    policy = "skip" if str(accidental_policy).lower() == "skip" else "snap"

    for n in filtered:
        t_pitch = n.pitch + shift
        deg, was_acc = _pitch_to_preset_degree(
            t_pitch, active_preset, center_midi=center_midi, accidental_policy=policy
        )
        if deg is None:
            skipped += 1
            continue
        if was_acc:
            snapped += 1
        item = (n.start_s, n.duration_s, deg, t_pitch)
        if mapped_groups and abs(n.start_s - mapped_groups[-1][0][0]) <= 0.020:
            mapped_groups[-1].append(item)
        else:
            mapped_groups.append([item])

    # Normalize start time so the song begins at 0.0s (no dead intro silence)
    origin_s = mapped_groups[0][0][0] if mapped_groups else 0.0
    events: list[NoteEvent] = []
    for grp in mapped_groups:
        start_s = max(0.0, grp[0][0] - origin_s)
        if monophonic:
            # Keep the highest melody pitch when multiple notes collide
            chosen = max(grp, key=lambda x: x[3])
            degrees = (chosen[2],)
            dur_s = max(0.05, chosen[1])
            midi_tuple = (degree_to_midi_pitch(active_preset, chosen[2]),)
        else:
            # Deduplicate degrees in a chord, keep longest duration
            by_deg: dict[int, float] = {}
            for _st, dur, deg, _mp in grp:
                by_deg[deg] = max(by_deg.get(deg, 0.0), dur)
            degrees = tuple(sorted(by_deg.keys()))
            dur_s = max(0.05, max(by_deg.values()))
            midi_tuple = tuple(degree_to_midi_pitch(active_preset, d) for d in degrees)

        lbl = "+".join(
            active_preset.labels[d - 1].split()[0] if 1 <= d <= len(active_preset.labels) else str(d)
            for d in degrees
        )
        events.append(
            NoteEvent(start_s=start_s, duration_s=dur_s, degrees=degrees, label=lbl, midi_notes=midi_tuple)
        )

    duration_s = max((e.start_s + e.duration_s for e in events), default=0.0)
    sign = "+" if shift > 0 else ""
    info = f"MIDI · {len(events)} nốt · {duration_s:.1f}s · Dịch tông {sign}{shift} ({int(round(ratio*100))}% khớp)"
    song = Song(
        song_id=song_id,
        title=title,
        artist="MIDI Import",
        bpm=float(bpm or 120.0),
        preset_id=active_preset.preset_id,
        source_kind="midi",
        notation="",
        events=tuple(events),
        notes_info=info,
    )
    report = MidiFitReport(
        transpose=shift,
        in_scale_ratio=ratio,
        input_notes=len(filtered),
        emitted_events=len(events),
        skipped_accidentals=skipped,
        snapped_accidentals=snapped,
    )
    return song, report


def parse_midi_file(
    path: str | Path,
    preset: KeyPreset | None = None,
    *,
    track_filter: int | None = None,
    transpose: int | None = None,
    monophonic: bool = True,
    accidental_policy: str = "snap",
) -> tuple[Song, MidiInspectInfo, MidiFitReport]:
    """Convenience wrapper to inspect and fit a MIDI file onto ``preset``."""
    p = Path(path)
    info, notes = inspect_midi_file(p)
    song, report = fit_midi_to_preset(
        notes,
        preset=preset,
        title=p.stem,
        bpm=info.initial_bpm,
        track_filter=track_filter,
        transpose=transpose,
        monophonic=monophonic,
        accidental_policy=accidental_policy,
        song_id=f"midi:{p.stem}",
    )
    return song, info, report


def _encode_vlq(value: int) -> bytes:
    v = max(0, int(value))
    out = [v & 0x7F]
    v >>= 7
    while v > 0:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    return bytes(reversed(out))


def build_simple_midi_bytes(
    notes: Sequence[tuple[int, int, int, int]],
    *,
    ticks_per_beat: int = 480,
    tempo_bpm: float = 120.0,
    fmt: int = 0,
    extra_percussion: Sequence[tuple[int, int, int]] = (),
    tempo_changes: Sequence[tuple[int, float]] = (),
) -> bytes:
    """Build a valid SMF Format 0 or 1 byte string for unit tests and demos.

    ``notes`` items are ``(start_tick, duration_tick, pitch, velocity)``.
    ``extra_percussion`` items are ``(start_tick, duration_tick, pitch)`` on channel 10 (idx 9).
    ``tempo_changes`` items are ``(tick, bpm)``.
    """
    ev_list: list[tuple[int, int, bytes]] = []  # (tick, order, bytes)
    us = max(1, int(round(60_000_000.0 / max(1.0, tempo_bpm))))
    ev_list.append((0, 0, b"\xFF\x51\x03" + us.to_bytes(3, "big")))
    for tick, chg_bpm in tempo_changes:
        c_us = max(1, int(round(60_000_000.0 / max(1.0, chg_bpm))))
        ev_list.append((tick, 0, b"\xFF\x51\x03" + c_us.to_bytes(3, "big")))

    def _notes_to_track_events(
        seq: Sequence[tuple[int, int, int, int]],
        ch: int,
        name: str | None = None,
        include_meta: Sequence[tuple[int, int, bytes]] = (),
    ) -> bytes:
        local: list[tuple[int, int, bytes]] = list(include_meta)
        if name:
            nb = name.encode("utf-8")
            local.append((0, 0, b"\xFF\x03" + _encode_vlq(len(nb)) + nb))
        for st, dur, pitch, vel in seq:
            local.append((st, 2, bytes([0x90 | ch, pitch & 0x7F, vel & 0x7F])))
            local.append((st + max(1, dur), 1, bytes([0x80 | ch, pitch & 0x7F, 0])))
        local.sort(key=lambda x: (x[0], x[1]))
        buf = bytearray()
        prev = 0
        for tick, _ord, payload in local:
            buf.extend(_encode_vlq(tick - prev))
            buf.extend(payload)
            prev = tick
        buf.extend(b"\x00\xFF\x2F\x00")
        return b"MTrk" + struct.pack(">I", len(buf)) + bytes(buf)

    if fmt == 1:
        t0 = _notes_to_track_events([], 0, name="Tempo", include_meta=ev_list)
        t1 = _notes_to_track_events(notes, 0, name="Melody")
        tracks = [t0, t1]
        if extra_percussion:
            p_seq = [(st, dur, p, 90) for st, dur, p in extra_percussion]
            tracks.append(_notes_to_track_events(p_seq, 9, name="Drums"))
        header = b"MThd" + struct.pack(">IHHH", 6, 1, len(tracks), ticks_per_beat)
        return header + b"".join(tracks)

    # Format 0
    combined_meta = list(ev_list)
    for st, dur, p in extra_percussion:
        combined_meta.append((st, 2, bytes([0x99, p & 0x7F, 90])))
        combined_meta.append((st + max(1, dur), 1, bytes([0x89, p & 0x7F, 0])))
    t0 = _notes_to_track_events(notes, 0, name="Main", include_meta=combined_meta)
    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, ticks_per_beat)
    return header + t0
