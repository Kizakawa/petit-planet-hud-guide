# PEP HUD — Copyright (c) 2026 Kizakawa (extension of LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cozy floating native Tkinter UI for the Petit Planet Music Auto-Player."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any

from .audio_preview import FluteAudioPreview
from .hotkeys import (
    GlobalMusicHotkeyManager,
    HOTKEY_PLAY_PAUSE,
    HOTKEY_STOP,
    HOTKEY_TOGGLE_WINDOW,
)
from .key_sender import (
    KEY_NAME_TO_VK,
    KeySenderProtocol,
    MockKeySender,
    Win32KeySender,
    is_process_elevated,
    list_visible_windows,
    normalize_key_name,
    relaunch_as_admin,
)
from .library import SongLibrary
from .midi_parser import MidiInspectInfo, RawMidiNote, fit_midi_to_preset, inspect_midi_file
from .models import KeyPreset, PRESETS, Song, degree_to_midi_pitch
from .notation import parse_notation
from .playback import PlaybackConfig, PlaybackEngine


_GWL_EXSTYLE = -20
_WS_EX_TOPMOST = 0x00000008
_HWND_TOPMOST = -1
_HWND_NOTOPMOST = -2
_SWP_NOMOVE = 0x0002
_SWP_NOSIZE = 0x0001
_SWP_NOACTIVATE = 0x0010


@dataclass(frozen=True, slots=True)
class MusicPalette:
    bg: str
    header_bg: str
    surface: str
    surface_alt: str
    fg: str
    muted: str
    accent: str
    accent_fg: str
    accent_soft: str
    border: str
    ok: str
    danger: str
    note_bg: str
    note_border: str
    note_active_bg: str
    note_active_fg: str
    font: str = "Segoe UI"


PALETTES: dict[str, MusicPalette] = {
    "dark": MusicPalette(
        bg="#241b14",
        header_bg="#1c150f",
        surface="#2f241c",
        surface_alt="#3a2d23",
        fg="#f4ead7",
        muted="#c5b49b",
        accent="#e2a84b",
        accent_fg="#261b12",
        accent_soft="#4a391e",
        border="#524133",
        ok="#8bd18d",
        danger="#e06f6c",
        note_bg="#f4ead7",
        note_border="#c9b491",
        note_active_bg="#e2a84b",
        note_active_fg="#241b14",
    ),
    "light": MusicPalette(
        bg="#e7dbc6",
        header_bg="#dcccb0",
        surface="#f5eedc",
        surface_alt="#ece2cc",
        fg="#2f2217",
        muted="#6d5a47",
        accent="#b87421",
        accent_fg="#fffdf7",
        accent_soft="#eedbb8",
        border="#c9b89c",
        ok="#2f6f36",
        danger="#b54441",
        note_bg="#fffaf0",
        note_border="#b89d72",
        note_active_bg="#e2a84b",
        note_active_fg="#241b14",
    ),
}


def _fmt_time(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    return f"{sec // 60}:{sec % 60:02d}"


def _resolve_hwnd(widget: tk.Misc) -> int:
    if sys.platform != "win32":
        return 0
    try:
        widget.update_idletasks()
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetParent.argtypes = (wintypes.HWND,)
        user32.GetParent.restype = wintypes.HWND
        inner = int(widget.winfo_id())
        parent = user32.GetParent(wintypes.HWND(inner))
        return int(parent) if parent else inner
    except Exception:
        return 0


def _apply_topmost(widget: tk.Misc, enabled: bool) -> None:
    try:
        widget.attributes("-topmost", bool(enabled))
    except tk.TclError:
        pass
    if sys.platform != "win32":
        return
    hwnd = _resolve_hwnd(widget)
    if not hwnd:
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetWindowPos.argtypes = (
            wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, wintypes.UINT,
        )
        user32.SetWindowPos.restype = wintypes.BOOL
        insert_after = _HWND_TOPMOST if enabled else _HWND_NOTOPMOST
        user32.SetWindowPos(
            wintypes.HWND(hwnd),
            wintypes.HWND(insert_after),
            0, 0, 0, 0,
            _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE,
        )
    except Exception:
        pass


class MusicPlayerApp:
    """Floating desktop auto-player tailored to Petit Planet's 7-key flute & beyond."""

    def __init__(
        self,
        root: tk.Tk,
        *,
        sender: KeySenderProtocol | None = None,
        library: SongLibrary | None = None,
        theme: str | None = None,
        enable_hotkeys: bool = True,
        dry_run: bool = False,
    ) -> None:
        self.root = root
        self.library = library or SongLibrary()
        self.dry_run = bool(dry_run)
        if sender is not None:
            self.sender: KeySenderProtocol = sender
        elif dry_run:
            self.sender = MockKeySender(str(self.library.settings.get("input_mode") or "scancode"))
        else:
            self.sender = Win32KeySender(str(self.library.settings.get("input_mode") or "scancode"))

        self.preview = FluteAudioPreview(enabled=True)
        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.engine = PlaybackEngine(
            self.sender,
            preview=self.preview,
            on_event=lambda kind, data: self._ui_queue.put(("playback", (kind, data))),
        )

        self._theme = str(theme or self.library.settings.get("theme") or "dark")
        if self._theme not in PALETTES:
            self._theme = "dark"
        self.palette: MusicPalette = PALETTES[self._theme]
        self._always_on_top = bool(self.library.settings.get("always_on_top", True))
        self._mini_mode = False
        self._destroyed = False
        self._poll_job: str | None = None
        self._poll_tick: int = 0
        self._editor_job: str | None = None
        self._rebind_idx: int | None = None
        self._rebind_bind_id: str | None = None
        self._active_tab = "library"
        self._active_degrees: set[int] = set()
        self._note_tiles: list[tuple[tk.Frame, tk.Label, tk.Label]] = []
        self._keymap_buttons: list[tk.Button] = []
        self._window_map: dict[str, int] = {"Tự do (cửa sổ đang chọn)": 0}
        self._is_admin = is_process_elevated()

        # Loaded MIDI state for instant re-fitting
        self._midi_info: MidiInspectInfo | None = None
        self._midi_notes: list[RawMidiNote] = []
        self._midi_path: Path | None = None
        self._midi_track_map: dict[str, int | None] = {"Tất cả (bỏ trống)": None}

        # State variables
        self._search_var = tk.StringVar(value="")
        self._speed_var = tk.DoubleVar(value=float(self.library.settings.get("speed", 1.0)))
        self._countdown_var = tk.DoubleVar(value=float(self.library.settings.get("countdown_s", 3.0)))
        self._hold_pct_var = tk.IntVar(value=int(round(float(self.library.settings.get("hold_ratio", 0.80)) * 100)))
        self._humanize_var = tk.IntVar(value=int(self.library.settings.get("humanize_ms", 0)))
        self._loop_var = tk.BooleanVar(value=bool(self.library.settings.get("loop", False)))
        self._mono_var = tk.BooleanVar(value=bool(self.library.settings.get("monophonic", True)))
        self._focus_guard_var = tk.BooleanVar(value=bool(self.library.settings.get("require_target_focus", False)))
        self._input_mode_var = tk.StringVar(value=str(self.library.settings.get("input_mode", "scancode")))
        self._preset_var = tk.StringVar(value=str(self.library.settings.get("preset_id", "petit_7key")))
        self._target_win_var = tk.StringVar(value="Tự do (cửa sổ đang chọn)")

        # MIDI controls
        self._midi_track_var = tk.StringVar(value="Tất cả (bỏ trống)")
        self._midi_auto_tr_var = tk.BooleanVar(value=True)
        self._midi_tr_var = tk.IntVar(value=0)
        self._midi_acc_var = tk.StringVar(value="snap")
        self._midi_info_var = tk.StringVar(value="Chưa mở file MIDI (.mid).")

        # Sheet editor controls
        self._editor_title_var = tk.StringVar(value="Bài tự soạn")
        self._editor_bpm_var = tk.DoubleVar(value=112.0)
        self._editor_status_var = tk.StringVar(value="")

        # Transport display vars
        self._song_title_var = tk.StringVar(value="Chưa chọn bài nhạc")
        self._song_meta_var = tk.StringVar(value="")
        self._time_var = tk.StringVar(value="0:00 / 0:00")
        self._status_var = tk.StringVar(
            value=f"Sẵn sàng · {HOTKEY_PLAY_PAUSE} Đánh/Tạm dừng · {HOTKEY_STOP} Dừng · {HOTKEY_TOGGLE_WINDOW} Ẩn/Hiện"
            + (" · [DRY-RUN]" if self.dry_run else "")
        )
        self._mini_notes_var = tk.StringVar(value="♪ —")
        self._progress_var = tk.DoubleVar(value=0.0)

        self.current_preset: KeyPreset = self.library.resolve_preset(self._preset_var.get())
        self._songs: list[Song] = []
        self.current_song: Song | None = None

        self._configure_root()
        self._build_ui()
        self._refresh_song_list(select_first=True)
        self._refresh_windows()
        self._apply_theme_to_all()
        _apply_topmost(self.root, self._always_on_top)
        self.engine.set_own_hwnds({_resolve_hwnd(self.root)})

        # Global hotkeys
        self.hotkeys: GlobalMusicHotkeyManager | None = None
        if enable_hotkeys:
            self.hotkeys = GlobalMusicHotkeyManager(
                on_play_pause=self.toggle_play_pause,
                on_stop=self.stop_playback,
                on_toggle_window=self.toggle_window_visibility,
                dispatch=lambda fn: self._ui_queue.put(("call", fn)),
            )
            self.hotkeys.start()

        self._search_var.trace_add("write", lambda *_: self._refresh_song_list(select_first=False))
        self.root.protocol("WM_DELETE_WINDOW", self.destroy)
        self._schedule_poll()

    # ── Window setup & geometry ────────────────────────────────────────────────
    def _configure_root(self) -> None:
        self.root.title("Petit Planet — Tự Động Chơi Nhạc")
        self.root.geometry("500x690")
        self.root.minsize(430, 560)
        self.root.configure(bg=self.palette.bg)

    def _own_hwnd(self) -> int:
        return _resolve_hwnd(self.root)

    def toggle_window_visibility(self) -> None:
        if self._destroyed:
            return
        if self.root.state() == "withdrawn":
            self.root.deiconify()
            self.root.lift()
            _apply_topmost(self.root, self._always_on_top)
        else:
            self.root.withdraw()

    def toggle_topmost(self) -> None:
        self._always_on_top = not self._always_on_top
        self.library.settings["always_on_top"] = self._always_on_top
        self.library.save_settings()
        _apply_topmost(self.root, self._always_on_top)
        self._btn_pin.configure(fg=self.palette.accent if self._always_on_top else self.palette.muted)

    def toggle_theme(self) -> None:
        self.set_theme("light" if self._theme == "dark" else "dark")

    def set_theme(self, theme: str) -> None:
        self._theme = "light" if str(theme).lower() == "light" else "dark"
        self.palette = PALETTES[self._theme]
        self.library.settings["theme"] = self._theme
        self.library.save_settings()
        self._apply_theme_to_all()

    def toggle_mini_mode(self) -> None:
        self._mini_mode = not self._mini_mode
        if self._mini_mode:
            self._saved_geom = self.root.geometry()
            self._body_frame.pack_forget()
            self._mini_frame.pack(fill="x", padx=8, pady=(0, 8))
            self._btn_mini.configure(text="▴ Mở rộng")
            self.root.minsize(410, 88)
            self.root.geometry(f"430x102+{self.root.winfo_x()}+{self.root.winfo_y()}")
        else:
            self._mini_frame.pack_forget()
            self._body_frame.pack(fill="both", expand=True)
            self._btn_mini.configure(text="▾ Thu gọn")
            self.root.minsize(430, 560)
            geom = getattr(self, "_saved_geom", "500x690")
            self.root.geometry(geom)

    def _on_elevate_clicked(self) -> None:
        if self._is_admin:
            return
        if messagebox.askyesno(
            "Nâng quyền Administrator",
            "Một số game chạy quyền Admin sẽ chặn phím SendInput từ app quyền thường.\n"
            "Mở lại công cụ với quyền Administrator ngay bây giờ?",
            parent=self.root,
        ):
            self.save_preferences()
            if relaunch_as_admin():
                self.destroy()

    # ── UI Construction ────────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        # Header Bar
        self._header = tk.Frame(self.root, padx=10, pady=6)
        self._header.pack(fill="x")

        self._title_lbl = tk.Label(self._header, text="♪ Petit Music Auto-Player", font=(self.palette.font, 10, "bold"))
        self._title_lbl.pack(side="left")

        admin_txt = "🛡 Admin" if self._is_admin else "⚠ Nâng quyền"
        self._btn_admin = tk.Button(
            self._header, text=admin_txt, command=self._on_elevate_clicked,
            bd=0, padx=6, pady=2, font=(self.palette.font, 8, "bold"),
            cursor="hand2" if not self._is_admin else "arrow",
        )
        self._btn_admin.pack(side="left", padx=(8, 0))

        self._btn_mini = tk.Button(
            self._header, text="▾ Thu gọn", command=self.toggle_mini_mode,
            bd=0, padx=6, pady=2, font=(self.palette.font, 8, "bold"), cursor="hand2",
        )
        self._btn_mini.pack(side="right")

        self._btn_pin = tk.Button(
            self._header, text="📌", command=self.toggle_topmost,
            bd=0, padx=5, pady=2, font=(self.palette.font, 9), cursor="hand2",
        )
        self._btn_pin.pack(side="right", padx=(0, 2))

        self._btn_theme = tk.Button(
            self._header, text="🌙" if self._theme == "dark" else "☀️", command=self.toggle_theme,
            bd=0, padx=5, pady=2, font=(self.palette.font, 9), cursor="hand2",
        )
        self._btn_theme.pack(side="right", padx=(0, 2))

        # Mini-Bar (visible only in collapsed mode)
        self._mini_frame = tk.Frame(self.root, padx=8, pady=6)
        mini_top = tk.Frame(self._mini_frame)
        mini_top.pack(fill="x")
        self._mini_title_lbl = tk.Label(mini_top, textvariable=self._song_title_var, font=(self.palette.font, 9, "bold"), anchor="w")
        self._mini_title_lbl.pack(side="left", fill="x", expand=True)
        self._mini_note_lbl = tk.Label(mini_top, textvariable=self._mini_notes_var, font=(self.palette.font, 9, "bold"))
        self._mini_note_lbl.pack(side="right", padx=(6, 0))
        self._mini_controls = tk.Frame(self._mini_frame)
        self._mini_controls.pack(fill="x", pady=(4, 0))
        self._mini_btn_play = tk.Button(
            self._mini_controls, text="▶ Đánh (F6)", command=self.toggle_play_pause,
            bd=0, padx=10, pady=3, font=(self.palette.font, 8, "bold"), cursor="hand2",
        )
        self._mini_btn_play.pack(side="left")
        self._mini_btn_stop = tk.Button(
            self._mini_controls, text="⏹ Dừng (F7)", command=self.stop_playback,
            bd=0, padx=10, pady=3, font=(self.palette.font, 8, "bold"), cursor="hand2",
        )
        self._mini_btn_stop.pack(side="left", padx=(6, 0))
        self._mini_time_lbl = tk.Label(self._mini_controls, textvariable=self._time_var, font=(self.palette.font, 8))
        self._mini_time_lbl.pack(side="right")

        # Main Body
        self._body_frame = tk.Frame(self.root)
        self._body_frame.pack(fill="both", expand=True)

        # Live Note Strip
        self._strip_card = tk.Frame(self._body_frame, padx=8, pady=7, highlightthickness=1)
        self._strip_card.pack(fill="x", padx=10, pady=(6, 6))
        self._strip_caption = tk.Label(
            self._strip_card,
            text="Bấm vào nốt để nghe thử tiếng sáo · Nốt đang đánh sẽ sáng vàng:",
            font=(self.palette.font, 8),
            anchor="w",
        )
        self._strip_caption.pack(fill="x", pady=(0, 4))
        self._strip_grid = tk.Frame(self._strip_card)
        self._strip_grid.pack(fill="x")
        self._rebuild_note_strip()

        # Transport Card
        self._transport = tk.Frame(self._body_frame, padx=10, pady=8, highlightthickness=1)
        self._transport.pack(fill="x", padx=10, pady=(0, 6))

        t_top = tk.Frame(self._transport)
        t_top.pack(fill="x")
        self._song_title_lbl = tk.Label(t_top, textvariable=self._song_title_var, font=(self.palette.font, 10, "bold"), anchor="w")
        self._song_title_lbl.pack(side="left", fill="x", expand=True)
        self._time_lbl = tk.Label(t_top, textvariable=self._time_var, font=(self.palette.font, 8))
        self._time_lbl.pack(side="right")

        self._song_meta_lbl = tk.Label(self._transport, textvariable=self._song_meta_var, font=(self.palette.font, 8), anchor="w")
        self._song_meta_lbl.pack(fill="x", pady=(1, 4))

        self._progress = ttk.Progressbar(self._transport, variable=self._progress_var, maximum=100.0)
        self._progress.pack(fill="x", pady=(0, 6))

        t_btns = tk.Frame(self._transport)
        t_btns.pack(fill="x")
        self._btn_play = tk.Button(
            t_btns, text=f"▶ Tự động đánh ({HOTKEY_PLAY_PAUSE})", command=lambda: self.start_playback(preview_only=False),
            bd=0, padx=12, pady=5, font=(self.palette.font, 9, "bold"), cursor="hand2",
        )
        self._btn_play.pack(side="left")
        self._btn_preview = tk.Button(
            t_btns, text="🔊 Nghe thử", command=lambda: self.start_playback(preview_only=True),
            bd=0, padx=10, pady=5, font=(self.palette.font, 9, "bold"), cursor="hand2",
        )
        self._btn_preview.pack(side="left", padx=(6, 0))
        self._btn_pause = tk.Button(
            t_btns, text="⏸", command=self.toggle_pause_only,
            bd=0, padx=9, pady=5, font=(self.palette.font, 9, "bold"), cursor="hand2",
        )
        self._btn_pause.pack(side="left", padx=(6, 0))
        self._btn_stop = tk.Button(
            t_btns, text=f"⏹ Dừng ({HOTKEY_STOP})", command=self.stop_playback,
            bd=0, padx=10, pady=5, font=(self.palette.font, 9, "bold"), cursor="hand2",
        )
        self._btn_stop.pack(side="right")

        # Playback tuning row
        t_opts = tk.Frame(self._transport)
        t_opts.pack(fill="x", pady=(7, 0))
        self._lbl_speed = tk.Label(t_opts, text="Tốc độ:", font=(self.palette.font, 8))
        self._lbl_speed.pack(side="left")
        self._spn_speed = tk.Spinbox(
            t_opts, from_=0.5, to=2.0, increment=0.1, width=4,
            textvariable=self._speed_var, format="%.1f", font=(self.palette.font, 8),
        )
        self._spn_speed.pack(side="left", padx=(2, 8))

        self._lbl_cd = tk.Label(t_opts, text="Đếm ngược(s):", font=(self.palette.font, 8))
        self._lbl_cd.pack(side="left")
        self._spn_cd = tk.Spinbox(
            t_opts, from_=0, to=5, increment=1, width=3,
            textvariable=self._countdown_var, font=(self.palette.font, 8),
        )
        self._spn_cd.pack(side="left", padx=(2, 8))

        self._lbl_hold = tk.Label(t_opts, text="Giữ(%):", font=(self.palette.font, 8))
        self._lbl_hold.pack(side="left")
        self._spn_hold = tk.Spinbox(
            t_opts, from_=40, to=95, increment=5, width=3,
            textvariable=self._hold_pct_var, font=(self.palette.font, 8),
        )
        self._spn_hold.pack(side="left", padx=(2, 8))

        self._chk_loop = tk.Checkbutton(t_opts, text="Lặp", variable=self._loop_var, font=(self.palette.font, 8), bd=0)
        self._chk_loop.pack(side="left")
        self._chk_mono = tk.Checkbutton(t_opts, text="Đơn âm", variable=self._mono_var, command=self._on_mono_changed, font=(self.palette.font, 8), bd=0)
        self._chk_mono.pack(side="right")

        # Tabs
        self._tab_bar = tk.Frame(self._body_frame, padx=10, pady=2)
        self._tab_bar.pack(fill="x")
        self._tab_buttons: dict[str, tk.Button] = {}
        for key, label in (
            ("library", "🎼 Thư viện & MIDI"),
            ("editor", "✏️ Soạn / Dán Sheet"),
            ("settings", "⚙ Phím & Game"),
        ):
            b = tk.Button(
                self._tab_bar, text=label, command=lambda k=key: self.switch_tab(k),
                bd=0, padx=10, pady=5, font=(self.palette.font, 9, "bold"), cursor="hand2",
            )
            b.pack(side="left", padx=(0, 4))
            self._tab_buttons[key] = b

        self._tab_host = tk.Frame(self._body_frame, padx=10, pady=6)
        self._tab_host.pack(fill="both", expand=True)

        self._tab_library = self._build_library_tab(self._tab_host)
        self._tab_editor = self._build_editor_tab(self._tab_host)
        self._tab_settings = self._build_settings_tab(self._tab_host)
        self._tab_frames = {
            "library": self._tab_library,
            "editor": self._tab_editor,
            "settings": self._tab_settings,
        }

        # Status bar
        self._status_bar = tk.Label(
            self.root, textvariable=self._status_var, anchor="w",
            padx=10, pady=5, font=(self.palette.font, 8),
        )
        self._status_bar.pack(fill="x", side="bottom")

        self.switch_tab("library")

    def _build_library_tab(self, parent: tk.Misc) -> tk.Frame:
        frame = tk.Frame(parent)

        # Search + Open MIDI row
        top = tk.Frame(frame)
        top.pack(fill="x", pady=(0, 6))
        self._search_lbl = tk.Label(top, text="🔎", font=(self.palette.font, 9))
        self._search_lbl.pack(side="left")
        self._search_entry = tk.Entry(top, textvariable=self._search_var, font=(self.palette.font, 9), relief="flat")
        self._search_entry.pack(side="left", fill="x", expand=True, padx=(4, 6), ipady=3)
        self._btn_open_midi = tk.Button(
            top, text="📂 Mở MIDI (.mid)", command=self._open_midi_dialog,
            bd=0, padx=9, pady=4, font=(self.palette.font, 8, "bold"), cursor="hand2",
        )
        self._btn_open_midi.pack(side="right")
        self._btn_reload_lib = tk.Button(
            top, text="🔄", command=lambda: self._reload_library(auto=False),
            bd=0, padx=7, pady=4, font=(self.palette.font, 8, "bold"), cursor="hand2",
        )
        self._btn_reload_lib.pack(side="right", padx=(0, 4))

        # Song listbox with scrollbar
        list_wrap = tk.Frame(frame, highlightthickness=1)
        list_wrap.pack(fill="both", expand=True)
        self._list_wrap = list_wrap
        scroll = tk.Scrollbar(list_wrap, orient="vertical")
        self._song_listbox = tk.Listbox(
            list_wrap, yscrollcommand=scroll.set, activestyle="none",
            borderwidth=0, highlightthickness=0, font=(self.palette.font, 9), exportselection=False,
        )
        scroll.config(command=self._song_listbox.yview)
        self._song_listbox.pack(side="left", fill="both", expand=True, padx=2, pady=2)
        scroll.pack(side="right", fill="y")
        self._song_listbox.bind("<<ListboxSelect>>", self._on_song_selected)
        self._song_listbox.bind("<Double-Button-1>", lambda _e: self.start_playback(preview_only=True))

        # MIDI Inspector Card
        self._midi_card = tk.Frame(frame, padx=8, pady=6, highlightthickness=1)
        self._midi_card.pack(fill="x", pady=(6, 0))
        self._midi_info_lbl = tk.Label(self._midi_card, textvariable=self._midi_info_var, font=(self.palette.font, 8), anchor="w", wraplength=440, justify="left")
        self._midi_info_lbl.pack(fill="x")

        m_row = tk.Frame(self._midi_card)
        m_row.pack(fill="x", pady=(4, 0))
        self._midi_trk_lbl = tk.Label(m_row, text="Track:", font=(self.palette.font, 8))
        self._midi_trk_lbl.pack(side="left")
        self._midi_track_menu = tk.OptionMenu(m_row, self._midi_track_var, "Tất cả (bỏ trống)", command=lambda _: self._refit_midi())
        self._midi_track_menu.configure(bd=0, highlightthickness=0, font=(self.palette.font, 8))
        self._midi_track_menu.pack(side="left", padx=(2, 8))

        self._chk_auto_tr = tk.Checkbutton(m_row, text="Tự dịch tông", variable=self._midi_auto_tr_var, command=self._refit_midi, font=(self.palette.font, 8), bd=0)
        self._chk_auto_tr.pack(side="left")
        self._spn_tr = tk.Spinbox(m_row, from_=-12, to=12, width=3, textvariable=self._midi_tr_var, command=self._on_manual_transpose, font=(self.palette.font, 8))
        self._spn_tr.pack(side="left", padx=(2, 8))

        self._midi_acc_lbl = tk.Label(m_row, text="Dấu hóa:", font=(self.palette.font, 8))
        self._midi_acc_lbl.pack(side="left")
        self._midi_acc_menu = tk.OptionMenu(m_row, self._midi_acc_var, "snap", "skip", command=lambda _: self._refit_midi())
        self._midi_acc_menu.configure(bd=0, highlightthickness=0, font=(self.palette.font, 8))
        self._midi_acc_menu.pack(side="left", padx=(2, 0))

        return frame

    def _build_editor_tab(self, parent: tk.Misc) -> tk.Frame:
        frame = tk.Frame(parent)

        meta = tk.Frame(frame)
        meta.pack(fill="x", pady=(0, 6))
        self._ed_lbl_title = tk.Label(meta, text="Tên bài:", font=(self.palette.font, 8))
        self._ed_lbl_title.pack(side="left")
        self._ed_title_entry = tk.Entry(meta, textvariable=self._editor_title_var, font=(self.palette.font, 9), relief="flat")
        self._ed_title_entry.pack(side="left", fill="x", expand=True, padx=(4, 8), ipady=2)
        self._ed_lbl_bpm = tk.Label(meta, text="BPM:", font=(self.palette.font, 8))
        self._ed_lbl_bpm.pack(side="left")
        self._ed_bpm_spin = tk.Spinbox(meta, from_=40, to=260, width=4, textvariable=self._editor_bpm_var, font=(self.palette.font, 8))
        self._ed_bpm_spin.pack(side="left", padx=(2, 0))

        self._ed_help = tk.Label(
            frame,
            text="Cú pháp: số 1–7 (hoặc phím A S D F J K L / do re mi...) · [1 2] đánh nhanh · - ngân dài · 0 nghỉ · | ô nhịp · (135) hợp âm · 3. chấm dôi · 2/2 nửa phách",
            font=(self.palette.font, 8), anchor="w", justify="left", wraplength=455,
        )
        self._ed_help.pack(fill="x", pady=(0, 4))

        self._ed_wrap = tk.Frame(frame, highlightthickness=1)
        self._ed_wrap.pack(fill="both", expand=True)
        self._ed_text = tk.Text(
            self._ed_wrap, wrap="word", undo=True, borderwidth=0, highlightthickness=0,
            font=("Consolas", 10), padx=8, pady=6,
        )
        self._ed_text.pack(fill="both", expand=True)
        self._ed_text.bind("<KeyRelease>", lambda _e: self._schedule_editor_preview())

        self._ed_status_lbl = tk.Label(frame, textvariable=self._editor_status_var, font=(self.palette.font, 8), anchor="w", wraplength=455, justify="left")
        self._ed_status_lbl.pack(fill="x", pady=(4, 4))

        btns = tk.Frame(frame)
        btns.pack(fill="x")
        self._btn_ed_apply = tk.Button(btns, text="✓ Áp dụng", command=self._apply_editor_song, bd=0, padx=10, pady=4, font=(self.palette.font, 8, "bold"), cursor="hand2")
        self._btn_ed_apply.pack(side="left")
        self._btn_ed_save = tk.Button(btns, text="💾 Lưu vào thư viện", command=self._save_editor_song, bd=0, padx=10, pady=4, font=(self.palette.font, 8, "bold"), cursor="hand2")
        self._btn_ed_save.pack(side="left", padx=(6, 0))
        self._btn_ed_delete = tk.Button(btns, text="🗑 Xóa bài đang chọn", command=self._delete_selected_custom_song, bd=0, padx=10, pady=4, font=(self.palette.font, 8, "bold"), cursor="hand2")
        self._btn_ed_delete.pack(side="right")

        return frame

    def _build_settings_tab(self, parent: tk.Misc) -> tk.Frame:
        frame = tk.Frame(parent)

        # Preset row
        p_card = tk.Frame(frame, padx=8, pady=7, highlightthickness=1)
        p_card.pack(fill="x", pady=(0, 6))
        self._p_card = p_card
        p_row = tk.Frame(p_card)
        p_row.pack(fill="x")
        self._lbl_preset = tk.Label(p_row, text="Bố cục phím:", font=(self.palette.font, 8, "bold"))
        self._lbl_preset.pack(side="left")
        preset_ids = list(PRESETS.keys())
        self._preset_menu = tk.OptionMenu(p_row, self._preset_var, *preset_ids, command=self._on_preset_changed)
        self._preset_menu.configure(bd=0, highlightthickness=0, font=(self.palette.font, 8))
        self._preset_menu.pack(side="left", padx=(6, 6))
        self._btn_reset_keys = tk.Button(p_row, text="↺ Mặc định", command=self._reset_preset_keys, bd=0, padx=8, pady=2, font=(self.palette.font, 8), cursor="hand2")
        self._btn_reset_keys.pack(side="right")

        self._keymap_hint = tk.Label(p_card, text="Nhấn vào ô phím để gán lại (Esc để hủy):", font=(self.palette.font, 8), anchor="w")
        self._keymap_hint.pack(fill="x", pady=(5, 3))
        self._keymap_grid = tk.Frame(p_card)
        self._keymap_grid.pack(fill="x")
        self._rebuild_keymap_grid()

        # Target Window & Driver Card
        g_card = tk.Frame(frame, padx=8, pady=7, highlightthickness=1)
        g_card.pack(fill="x", pady=(0, 6))
        self._g_card = g_card

        w_row = tk.Frame(g_card)
        w_row.pack(fill="x")
        self._lbl_win = tk.Label(w_row, text="Cửa sổ game:", font=(self.palette.font, 8, "bold"))
        self._lbl_win.pack(side="left")
        self._btn_refresh_win = tk.Button(w_row, text="🔄 Làm mới", command=self._refresh_windows, bd=0, padx=7, pady=2, font=(self.palette.font, 8), cursor="hand2")
        self._btn_refresh_win.pack(side="right")
        self._win_menu = tk.OptionMenu(w_row, self._target_win_var, "Tự do (cửa sổ đang chọn)")
        self._win_menu.configure(bd=0, highlightthickness=0, font=(self.palette.font, 8), anchor="w")
        self._win_menu.pack(side="left", fill="x", expand=True, padx=(4, 6))

        self._chk_focus_guard = tk.Checkbutton(
            g_card, text="Tự tạm dừng khi chuyển ra khỏi cửa sổ game đã chọn",
            variable=self._focus_guard_var, command=self.save_preferences, font=(self.palette.font, 8), bd=0,
        )
        self._chk_focus_guard.pack(anchor="w", pady=(5, 4))

        d_row = tk.Frame(g_card)
        d_row.pack(fill="x")
        self._lbl_drv = tk.Label(d_row, text="Kiểu gửi phím:", font=(self.palette.font, 8, "bold"))
        self._lbl_drv.pack(side="left")
        self._rb_scan = tk.Radiobutton(d_row, text="ScanCode (Khuyên dùng cho game)", variable=self._input_mode_var, value="scancode", command=self._on_input_mode_changed, font=(self.palette.font, 8), bd=0)
        self._rb_scan.pack(side="left", padx=(6, 6))
        self._rb_vk = tk.Radiobutton(d_row, text="VirtualKey", variable=self._input_mode_var, value="vk", command=self._on_input_mode_changed, font=(self.palette.font, 8), bd=0)
        self._rb_vk.pack(side="left")

        h_row = tk.Frame(g_card)
        h_row.pack(fill="x", pady=(6, 0))
        self._lbl_hum = tk.Label(h_row, text="Humanize (ms):", font=(self.palette.font, 8))
        self._lbl_hum.pack(side="left")
        self._spn_hum = tk.Spinbox(h_row, from_=0, to=20, increment=1, width=3, textvariable=self._humanize_var, font=(self.palette.font, 8))
        self._spn_hum.pack(side="left", padx=(4, 12))
        self._btn_test_key = tk.Button(
            h_row, text="🧪 Gửi thử phím A (sau 2s)", command=self._send_test_key_async,
            bd=0, padx=10, pady=4, font=(self.palette.font, 8, "bold"), cursor="hand2",
        )
        self._btn_test_key.pack(side="right")

        self._tip_lbl = tk.Label(
            frame,
            text=(
                "💡 Mẹo kiểm tra an toàn: Hãy mở Notepad, chọn cửa sổ Notepad rồi bấm "
                "\"Gửi thử phím A\" hoặc \"Tự động đánh\" để thấy phím A S D F J K L gõ ra đúng nhịp trước khi vào Petit Planet. "
                "Nếu vào game chưa nhận phím, thử bấm \"⚠ Nâng quyền\" (Run as Admin) hoặc đổi sang VirtualKey."
            ),
            font=(self.palette.font, 8), justify="left", anchor="w", wraplength=455,
        )
        self._tip_lbl.pack(fill="x", pady=(4, 0))

        return frame

    # ── Dynamic widgets ────────────────────────────────────────────────────────
    def _rebuild_note_strip(self) -> None:
        for child in self._strip_grid.winfo_children():
            child.destroy()
        self._note_tiles.clear()
        p = self.palette
        keys = self.current_preset.keys
        labels = self.current_preset.labels
        # Show first 7 prominently on 1 row; wrap extra octaves cleanly
        cols = 7 if len(keys) <= 14 else 7
        for idx, (key_name, lbl) in enumerate(zip(keys, labels)):
            degree = idx + 1
            if idx >= 14:
                continue  # keep strip compact on 21-key presets
            r, c = divmod(idx, cols)
            tile = tk.Frame(self._strip_grid, bg=p.note_bg, highlightbackground=p.note_border, highlightthickness=2, padx=4, pady=5, cursor="hand2")
            tile.grid(row=r, column=c, padx=3, pady=2, sticky="nsew")
            self._strip_grid.grid_columnconfigure(c, weight=1)
            lbl_top = tk.Label(tile, text=lbl, bg=p.note_bg, fg="#2f2217", font=(p.font, 8, "bold"))
            lbl_top.pack()
            lbl_key = tk.Label(tile, text=f"[{key_name}]", bg="#2f2217", fg="#f4ead7", font=(p.font, 8, "bold"), padx=6, pady=1)
            lbl_key.pack(pady=(3, 0))
            for w in (tile, lbl_top, lbl_key):
                w.bind("<Button-1>", lambda _e, d=degree: self._on_note_tile_clicked(d))
            self._note_tiles.append((tile, lbl_top, lbl_key))

    def _rebuild_keymap_grid(self) -> None:
        for child in self._keymap_grid.winfo_children():
            child.destroy()
        self._keymap_buttons.clear()
        p = self.palette
        cols = 7
        for idx, (key_name, lbl) in enumerate(zip(self.current_preset.keys, self.current_preset.labels)):
            r, c = divmod(idx, cols)
            short_lbl = lbl.split()[0]
            btn = tk.Button(
                self._keymap_grid,
                text=f"{short_lbl}\n{key_name}",
                command=lambda i=idx: self._begin_rebind(i),
                bg=p.surface_alt, fg=p.fg, activebackground=p.accent, activeforeground=p.accent_fg,
                bd=0, width=5, pady=3, font=(p.font, 8, "bold"), cursor="hand2",
            )
            btn.grid(row=r, column=c, padx=2, pady=2, sticky="nsew")
            self._keymap_grid.grid_columnconfigure(c, weight=1)
            self._keymap_buttons.append(btn)

    def _set_note_highlight(self, degree: int, active: bool) -> None:
        if active:
            self._active_degrees.add(degree)
        else:
            self._active_degrees.discard(degree)
        idx = degree - 1
        if 0 <= idx < len(self._note_tiles):
            tile, lbl_top, lbl_key = self._note_tiles[idx]
            p = self.palette
            if active:
                tile.configure(bg=p.note_active_bg, highlightbackground=p.fg)
                lbl_top.configure(bg=p.note_active_bg, fg=p.note_active_fg)
                lbl_key.configure(bg=p.note_active_fg, fg=p.note_active_bg)
            else:
                tile.configure(bg=p.note_bg, highlightbackground=p.note_border)
                lbl_top.configure(bg=p.note_bg, fg="#2f2217")
                lbl_key.configure(bg="#2f2217", fg="#f4ead7")
        if self._active_degrees:
            parts = []
            for d in sorted(self._active_degrees):
                if 1 <= d <= len(self.current_preset.keys):
                    parts.append(self.current_preset.keys[d - 1])
            self._mini_notes_var.set("♪ " + " ".join(parts))
        else:
            self._mini_notes_var.set("♪ —")

    def _on_note_tile_clicked(self, degree: int) -> None:
        pitch = degree_to_midi_pitch(self.current_preset, degree)
        self.preview.play_pitch(pitch, duration_s=0.28)
        self._set_note_highlight(degree, True)
        self.root.after(220, lambda d=degree: self._set_note_highlight(d, False) if not self._destroyed else None)

    # ── Theme styling ──────────────────────────────────────────────────────────
    def _apply_theme_to_all(self) -> None:
        p = self.palette
        self.root.configure(bg=p.bg)
        self._header.configure(bg=p.header_bg)
        self._title_lbl.configure(bg=p.header_bg, fg=p.accent)
        self._btn_admin.configure(
            bg=p.accent_soft if self._is_admin else p.danger,
            fg=p.ok if self._is_admin else "#ffffff",
            activebackground=p.surface_alt, activeforeground=p.fg,
        )
        self._btn_mini.configure(bg=p.surface_alt, fg=p.fg, activebackground=p.accent, activeforeground=p.accent_fg)
        self._btn_pin.configure(bg=p.header_bg, fg=p.accent if self._always_on_top else p.muted, activebackground=p.surface_alt)
        self._btn_theme.configure(
            text="🌙" if self._theme == "dark" else "☀️",
            bg=p.header_bg, fg=p.fg, activebackground=p.surface_alt,
        )

        # Mini frame
        self._mini_frame.configure(bg=p.surface)
        for child in self._mini_frame.winfo_children():
            if isinstance(child, tk.Frame):
                child.configure(bg=p.surface)
        self._mini_title_lbl.configure(bg=p.surface, fg=p.fg)
        self._mini_note_lbl.configure(bg=p.surface, fg=p.accent)
        self._mini_time_lbl.configure(bg=p.surface, fg=p.muted)
        self._mini_btn_play.configure(bg=p.accent, fg=p.accent_fg, activebackground=p.accent_soft, activeforeground=p.fg)
        self._mini_btn_stop.configure(bg=p.surface_alt, fg=p.danger, activebackground=p.danger, activeforeground="#ffffff")

        self._body_frame.configure(bg=p.bg)
        self._strip_card.configure(bg=p.surface, highlightbackground=p.border)
        self._strip_caption.configure(bg=p.surface, fg=p.muted)
        self._strip_grid.configure(bg=p.surface)
        for d in range(1, len(self._note_tiles) + 1):
            self._set_note_highlight(d, d in self._active_degrees)

        self._transport.configure(bg=p.surface, highlightbackground=p.border)
        for child in self._transport.winfo_children():
            if isinstance(child, tk.Frame):
                child.configure(bg=p.surface)
        self._song_title_lbl.configure(bg=p.surface, fg=p.fg)
        self._time_lbl.configure(bg=p.surface, fg=p.muted)
        self._song_meta_lbl.configure(bg=p.surface, fg=p.muted)
        self._btn_play.configure(bg=p.accent, fg=p.accent_fg, activebackground=p.accent_soft, activeforeground=p.fg)
        self._btn_preview.configure(bg=p.surface_alt, fg=p.fg, activebackground=p.accent, activeforeground=p.accent_fg)
        self._btn_pause.configure(bg=p.surface_alt, fg=p.fg, activebackground=p.accent, activeforeground=p.accent_fg)
        self._btn_stop.configure(bg=p.surface_alt, fg=p.danger, activebackground=p.danger, activeforeground="#ffffff")
        for lbl in (self._lbl_speed, self._lbl_cd, self._lbl_hold):
            lbl.configure(bg=p.surface, fg=p.muted)
        for spn in (self._spn_speed, self._spn_cd, self._spn_hold):
            spn.configure(bg=p.surface_alt, fg=p.fg, insertbackground=p.fg, buttonbackground=p.surface_alt, relief="flat")
        for chk in (self._chk_loop, self._chk_mono):
            chk.configure(bg=p.surface, fg=p.fg, selectcolor=p.surface_alt, activebackground=p.surface, activeforeground=p.fg)

        self._tab_bar.configure(bg=p.bg)
        self._tab_host.configure(bg=p.bg)
        self._status_bar.configure(bg=p.header_bg, fg=p.muted)
        self._update_tab_button_colors()

        # Library tab
        self._tab_library.configure(bg=p.bg)
        for child in self._tab_library.winfo_children():
            if isinstance(child, tk.Frame) and child not in (self._list_wrap, self._midi_card):
                child.configure(bg=p.bg)
        self._search_lbl.configure(bg=p.bg, fg=p.muted)
        self._search_entry.configure(bg=p.surface, fg=p.fg, insertbackground=p.fg)
        self._btn_open_midi.configure(bg=p.accent_soft, fg=p.accent, activebackground=p.accent, activeforeground=p.accent_fg)
        self._btn_reload_lib.configure(bg=p.surface_alt, fg=p.fg, activebackground=p.accent, activeforeground=p.accent_fg)
        self._list_wrap.configure(bg=p.surface, highlightbackground=p.border)
        self._song_listbox.configure(bg=p.surface, fg=p.fg, selectbackground=p.accent, selectforeground=p.accent_fg)
        self._midi_card.configure(bg=p.surface, highlightbackground=p.border)
        for child in self._midi_card.winfo_children():
            if isinstance(child, tk.Frame):
                child.configure(bg=p.surface)
        self._midi_info_lbl.configure(bg=p.surface, fg=p.muted)
        self._midi_trk_lbl.configure(bg=p.surface, fg=p.muted)
        self._midi_acc_lbl.configure(bg=p.surface, fg=p.muted)
        self._chk_auto_tr.configure(bg=p.surface, fg=p.fg, selectcolor=p.surface_alt, activebackground=p.surface, activeforeground=p.fg)
        self._spn_tr.configure(bg=p.surface_alt, fg=p.fg, insertbackground=p.fg, buttonbackground=p.surface_alt, relief="flat")
        for om in (self._midi_track_menu, self._midi_acc_menu):
            om.configure(bg=p.surface_alt, fg=p.fg, activebackground=p.accent, activeforeground=p.accent_fg)
            om["menu"].configure(bg=p.surface, fg=p.fg, activebackground=p.accent, activeforeground=p.accent_fg)

        # Editor tab
        self._tab_editor.configure(bg=p.bg)
        for child in self._tab_editor.winfo_children():
            if isinstance(child, tk.Frame) and child is not self._ed_wrap:
                child.configure(bg=p.bg)
        self._ed_lbl_title.configure(bg=p.bg, fg=p.muted)
        self._ed_lbl_bpm.configure(bg=p.bg, fg=p.muted)
        self._ed_title_entry.configure(bg=p.surface, fg=p.fg, insertbackground=p.fg)
        self._ed_bpm_spin.configure(bg=p.surface, fg=p.fg, insertbackground=p.fg, buttonbackground=p.surface_alt, relief="flat")
        self._ed_help.configure(bg=p.bg, fg=p.muted)
        self._ed_wrap.configure(bg=p.surface, highlightbackground=p.border)
        self._ed_text.configure(bg=p.surface, fg=p.fg, insertbackground=p.accent)
        self._ed_status_lbl.configure(bg=p.bg, fg=p.accent)
        self._btn_ed_apply.configure(bg=p.accent, fg=p.accent_fg, activebackground=p.accent_soft, activeforeground=p.fg)
        self._btn_ed_save.configure(bg=p.surface_alt, fg=p.fg, activebackground=p.accent, activeforeground=p.accent_fg)
        self._btn_ed_delete.configure(bg=p.surface_alt, fg=p.danger, activebackground=p.danger, activeforeground="#ffffff")

        # Settings tab
        self._tab_settings.configure(bg=p.bg)
        self._p_card.configure(bg=p.surface, highlightbackground=p.border)
        for child in self._p_card.winfo_children():
            if isinstance(child, tk.Frame):
                child.configure(bg=p.surface)
        self._lbl_preset.configure(bg=p.surface, fg=p.fg)
        self._keymap_hint.configure(bg=p.surface, fg=p.muted)
        self._keymap_grid.configure(bg=p.surface)
        self._btn_reset_keys.configure(bg=p.surface_alt, fg=p.muted, activebackground=p.accent, activeforeground=p.accent_fg)
        self._preset_menu.configure(bg=p.surface_alt, fg=p.fg, activebackground=p.accent, activeforeground=p.accent_fg)
        self._preset_menu["menu"].configure(bg=p.surface, fg=p.fg, activebackground=p.accent, activeforeground=p.accent_fg)
        for b in self._keymap_buttons:
            b.configure(bg=p.surface_alt, fg=p.fg, activebackground=p.accent, activeforeground=p.accent_fg)

        self._g_card.configure(bg=p.surface, highlightbackground=p.border)
        for child in self._g_card.winfo_children():
            if isinstance(child, tk.Frame):
                child.configure(bg=p.surface)
        self._lbl_win.configure(bg=p.surface, fg=p.fg)
        self._lbl_drv.configure(bg=p.surface, fg=p.fg)
        self._lbl_hum.configure(bg=p.surface, fg=p.muted)
        self._btn_refresh_win.configure(bg=p.surface_alt, fg=p.fg, activebackground=p.accent, activeforeground=p.accent_fg)
        self._win_menu.configure(bg=p.surface_alt, fg=p.fg, activebackground=p.accent, activeforeground=p.accent_fg)
        self._win_menu["menu"].configure(bg=p.surface, fg=p.fg, activebackground=p.accent, activeforeground=p.accent_fg)
        self._chk_focus_guard.configure(bg=p.surface, fg=p.fg, selectcolor=p.surface_alt, activebackground=p.surface, activeforeground=p.fg)
        for rb in (self._rb_scan, self._rb_vk):
            rb.configure(bg=p.surface, fg=p.fg, selectcolor=p.surface_alt, activebackground=p.surface, activeforeground=p.fg)
        self._spn_hum.configure(bg=p.surface_alt, fg=p.fg, insertbackground=p.fg, buttonbackground=p.surface_alt, relief="flat")
        self._btn_test_key.configure(bg=p.accent_soft, fg=p.accent, activebackground=p.accent, activeforeground=p.accent_fg)
        self._tip_lbl.configure(bg=p.bg, fg=p.muted)

    def _update_tab_button_colors(self) -> None:
        p = self.palette
        for k, btn in self._tab_buttons.items():
            active = k == self._active_tab
            btn.configure(bg=p.accent if active else p.surface_alt, fg=p.accent_fg if active else p.fg)

    def switch_tab(self, key: str) -> None:
        if key not in self._tab_frames:
            return
        self._active_tab = key
        for k, frame in self._tab_frames.items():
            if k == key:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()
        self._update_tab_button_colors()

    # ── Song library, MIDI & editor logic ──────────────────────────────────────
    def _refresh_song_list(self, *, select_first: bool = False) -> None:
        self._songs = self.library.list_songs(query=self._search_var.get(), preset=self.current_preset)
        self._song_listbox.delete(0, "end")
        for s in self._songs:
            prefix = "★ " if s.source_kind == "custom" else "♪ "
            self._song_listbox.insert("end", f"{prefix}{s.title}  ({s.bpm:g} BPM · {s.duration_s:.0f}s)")
        if select_first and self._songs:
            self._song_listbox.selection_set(0)
            self._select_song(self._songs[0])

    def _on_song_selected(self, _event: tk.Event) -> None:
        sel = self._song_listbox.curselection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self._songs):
            self._select_song(self._songs[idx])

    def _select_song(self, song: Song) -> None:
        self.current_song = song
        self._song_title_var.set(song.title)
        info = song.notes_info or f"{len(song.events)} nốt · {song.bpm:g} BPM"
        self._song_meta_var.set(info)
        self._time_var.set(f"0:00 / {_fmt_time(song.duration_s)}")
        self._progress_var.set(0.0)
        if song.notation:
            self._editor_title_var.set(song.title)
            self._editor_bpm_var.set(song.bpm)
            self._ed_text.delete("1.0", "end")
            self._ed_text.insert("1.0", song.notation)
            self._update_editor_preview()

    def _open_midi_dialog(self) -> None:
        path_str = filedialog.askopenfilename(
            parent=self.root,
            title="Chọn file MIDI (.mid)",
            filetypes=[("MIDI files", "*.mid *.midi"), ("All files", "*.*")],
        )
        if not path_str:
            return
        self.load_midi_file(Path(path_str))

    def load_midi_file(self, path: Path) -> None:
        try:
            info, raw_notes = inspect_midi_file(path)
        except Exception as exc:
            self._midi_info_var.set(f"⚠ Không đọc được MIDI: {exc}")
            return
        self._midi_path = path
        self._midi_info = info
        self._midi_notes = raw_notes

        # Populate track dropdown
        self._midi_track_map = {"Tất cả (bỏ trống)": None}
        for t_idx, t_name, cnt in info.tracks:
            label = f"{t_idx + 1}: {t_name} ({cnt})"
            self._midi_track_map[label] = t_idx

        menu = self._midi_track_menu["menu"]
        menu.delete(0, "end")
        for lbl in self._midi_track_map.keys():
            menu.add_command(label=lbl, command=lambda v=lbl: (self._midi_track_var.set(v), self._refit_midi()))
        self._midi_track_var.set("Tất cả (bỏ trống)")
        self._midi_auto_tr_var.set(True)
        self._refit_midi()

    def _on_manual_transpose(self) -> None:
        self._midi_auto_tr_var.set(False)
        self._refit_midi()

    def _on_mono_changed(self) -> None:
        self.save_preferences()
        if self._midi_notes:
            self._refit_midi()

    def _refit_midi(self) -> None:
        if not self._midi_notes or self._midi_info is None or self._midi_path is None:
            return
        track_filter = self._midi_track_map.get(self._midi_track_var.get())
        tr = None if self._midi_auto_tr_var.get() else int(self._midi_tr_var.get())
        song, report = fit_midi_to_preset(
            self._midi_notes,
            preset=self.current_preset,
            title=f"[MIDI] {self._midi_path.stem}",
            bpm=self._midi_info.initial_bpm,
            track_filter=track_filter,
            transpose=tr,
            monophonic=bool(self._mono_var.get()),
            accidental_policy=self._midi_acc_var.get(),
            song_id=f"midi:{self._midi_path.stem}",
        )
        if self._midi_auto_tr_var.get():
            self._midi_tr_var.set(report.transpose)
        sign = "+" if report.transpose > 0 else ""
        self._midi_info_var.set(
            f"✓ {self._midi_info.filename} · {report.emitted_events} sự kiện · "
            f"Tông {sign}{report.transpose} ({int(round(report.in_scale_ratio * 100))}% khớp) · "
            f"Làm tròn: {report.snapped_accidentals}, bỏ: {report.skipped_accidentals}"
        )
        self._select_song(song)
        self._status_var.set(f"✓ Đã nạp MIDI: {song.title}")

    def _schedule_editor_preview(self) -> None:
        if self._editor_job is not None:
            try:
                self.root.after_cancel(self._editor_job)
            except tk.TclError:
                pass
        self._editor_job = self.root.after(200, self._update_editor_preview)

    def _update_editor_preview(self) -> None:
        self._editor_job = None
        txt = self._ed_text.get("1.0", "end").strip()
        if not txt:
            self._editor_status_var.set("Nhập nốt nhạc (vd: 1 1 5 5 | 6 6 5 -)...")
            return
        try:
            bpm = float(self._editor_bpm_var.get() or 110.0)
        except (ValueError, tk.TclError):
            bpm = 110.0
        song, warnings = parse_notation(
            txt, default_bpm=bpm, preset=self.current_preset, title=self._editor_title_var.get()
        )
        msg = f"✓ {len(song.events)} nốt · {song.duration_s:.1f}s · {song.bpm:g} BPM"
        if warnings:
            msg += f" · ⚠ {len(warnings)} cảnh báo ({warnings[0]})"
        self._editor_status_var.set(msg)

    def _apply_editor_song(self) -> None:
        txt = self._ed_text.get("1.0", "end").strip()
        try:
            bpm = float(self._editor_bpm_var.get() or 110.0)
        except (ValueError, tk.TclError):
            bpm = 110.0
        song, warnings = parse_notation(
            txt, default_bpm=bpm, preset=self.current_preset, title=self._editor_title_var.get()
        )
        if not song.events:
            self._status_var.set("⚠ Không có nốt hợp lệ nào trong ô soạn thảo.")
            return
        self.current_song = song
        self._song_title_var.set(song.title)
        self._song_meta_var.set(song.notes_info)
        self._time_var.set(f"0:00 / {_fmt_time(song.duration_s)}")
        self._progress_var.set(0.0)
        self._status_var.set(f"✓ Đã nạp sheet: {song.title}" + (f" ({len(warnings)} cảnh báo)" if warnings else ""))

    def _save_editor_song(self) -> None:
        txt = self._ed_text.get("1.0", "end").strip()
        if not txt:
            return
        try:
            bpm = float(self._editor_bpm_var.get() or 110.0)
        except (ValueError, tk.TclError):
            bpm = 110.0
        cur_id = self.current_song.song_id if (self.current_song and self.current_song.source_kind == "custom") else None
        saved = self.library.save_custom_song(
            title=self._editor_title_var.get() or "Bài tự soạn",
            notation=txt,
            bpm=bpm,
            preset_id=self.current_preset.preset_id,
            song_id=cur_id,
        )
        self._refresh_song_list(select_first=False)
        self._select_song(saved)
        self._status_var.set(f"💾 Đã lưu bài '{saved.title}' vào thư viện.")

    def _delete_selected_custom_song(self) -> None:
        if self.current_song is None or self.current_song.source_kind != "custom":
            self._status_var.set("ℹ Chỉ xóa được bài nhạc tự lưu (đánh dấu ★).")
            return
        if self.library.delete_custom_song(self.current_song.song_id):
            self._status_var.set(f"🗑 Đã xóa '{self.current_song.title}'.")
            self._refresh_song_list(select_first=True)

    # ── Settings, rebinding & window targeting ─────────────────────────────────
    def _on_preset_changed(self, preset_id: str) -> None:
        self._cancel_rebind()
        self.library.settings["preset_id"] = preset_id
        self.library.save_settings()
        self.current_preset = self.library.resolve_preset(preset_id)
        self._rebuild_note_strip()
        self._rebuild_keymap_grid()
        self._refresh_song_list(select_first=False)
        if self._midi_notes:
            self._refit_midi()
        self._status_var.set(f"✓ Đã đổi bố cục sang: {self.current_preset.name}")

    def _reset_preset_keys(self) -> None:
        self._cancel_rebind()
        self.library.set_custom_keys(self.current_preset.preset_id, None)
        self.current_preset = self.library.resolve_preset(self.current_preset.preset_id)
        self._rebuild_note_strip()
        self._rebuild_keymap_grid()
        self._status_var.set("↺ Đã khôi phục phím mặc định.")

    def _begin_rebind(self, idx: int) -> None:
        self._cancel_rebind()
        if not (0 <= idx < len(self._keymap_buttons)):
            return
        self._rebind_idx = idx
        self._keymap_buttons[idx].configure(text="Nhấn\nphím...", bg=self.palette.accent, fg=self.palette.accent_fg)
        self._rebind_bind_id = self.root.bind("<KeyPress>", self._on_rebind_keypress, add="+")

    def _cancel_rebind(self) -> None:
        if self._rebind_bind_id is not None:
            try:
                self.root.unbind("<KeyPress>", self._rebind_bind_id)
            except tk.TclError:
                pass
            self._rebind_bind_id = None
        if self._rebind_idx is not None and 0 <= self._rebind_idx < len(self._keymap_buttons):
            idx = self._rebind_idx
            short_lbl = self.current_preset.labels[idx].split()[0]
            self._keymap_buttons[idx].configure(
                text=f"{short_lbl}\n{self.current_preset.keys[idx]}",
                bg=self.palette.surface_alt, fg=self.palette.fg,
            )
        self._rebind_idx = None

    def _on_rebind_keypress(self, event: tk.Event) -> None:
        idx = self._rebind_idx
        if idx is None:
            return
        if event.keysym == "Escape":
            self._cancel_rebind()
            return
        norm = normalize_key_name(event.keysym)
        if norm not in KEY_NAME_TO_VK:
            self._status_var.set(f"⚠ Phím '{event.keysym}' chưa được hỗ trợ.")
            self._cancel_rebind()
            return
        new_keys = list(self.current_preset.keys)
        new_keys[idx] = norm
        self._cancel_rebind()
        self.library.set_custom_keys(self.current_preset.preset_id, new_keys)
        self.current_preset = self.library.resolve_preset(self.current_preset.preset_id)
        self._rebuild_note_strip()
        self._rebuild_keymap_grid()
        self._status_var.set(f"✓ Đã gán nốt {self.current_preset.labels[idx]} → phím [{norm}]")

    def _on_input_mode_changed(self) -> None:
        mode = self._input_mode_var.get()
        self.sender.set_input_mode(mode)
        self.save_preferences()
        self._status_var.set(f"✓ Kiểu gửi phím: {'ScanCode (DirectX/Unity)' if mode == 'scancode' else 'VirtualKey'}")

    def _refresh_windows(self) -> None:
        own = self._own_hwnd()
        wins = list_visible_windows(exclude_hwnds={own} if own else set())
        self._window_map = {"Tự do (cửa sổ đang chọn)": 0}
        for hwnd, title in wins:
            short = title if len(title) <= 44 else title[:41] + "..."
            label = f"{short} [{hwnd % 10000:04d}]"
            self._window_map[label] = hwnd
        menu = self._win_menu["menu"]
        menu.delete(0, "end")
        for lbl in self._window_map.keys():
            menu.add_command(label=lbl, command=lambda v=lbl: self._target_win_var.set(v))
        if self._target_win_var.get() not in self._window_map:
            self._target_win_var.set("Tự do (cửa sổ đang chọn)")

    def _send_test_key_async(self) -> None:
        test_key = self.current_preset.keys[0] if self.current_preset.keys else "A"
        self._status_var.set(f"⏳ Sẽ gửi thử phím [{test_key}] sau 2 giây — hãy click vào Notepad/game...")

        def _worker() -> None:
            time.sleep(2.0)
            ok = self.sender.tap(test_key, hold_s=0.10)
            msg = f"✓ Đã gửi thử phím [{test_key}]." if ok else f"⚠ Gửi thử phím [{test_key}] thất bại (thử nâng quyền Admin)."
            self._ui_queue.put(("call", lambda m=msg: self._status_var.set(m)))

        threading.Thread(target=_worker, name="petit-music-testkey", daemon=True).start()

    def save_preferences(self) -> None:
        s = self.library.settings
        try:
            s["speed"] = float(self._speed_var.get())
        except (ValueError, tk.TclError):
            pass
        try:
            s["countdown_s"] = float(self._countdown_var.get())
        except (ValueError, tk.TclError):
            pass
        try:
            s["hold_ratio"] = max(0.35, min(0.95, float(self._hold_pct_var.get()) / 100.0))
        except (ValueError, tk.TclError):
            pass
        try:
            s["humanize_ms"] = max(0, min(20, int(self._humanize_var.get())))
        except (ValueError, tk.TclError):
            pass
        s["loop"] = bool(self._loop_var.get())
        s["monophonic"] = bool(self._mono_var.get())
        s["require_target_focus"] = bool(self._focus_guard_var.get())
        s["input_mode"] = self._input_mode_var.get()
        s["theme"] = self._theme
        s["always_on_top"] = self._always_on_top
        self.library.save_settings()

    # ── Playback control & event pump ──────────────────────────────────────────
    def _build_config(self, *, preview_only: bool) -> PlaybackConfig:
        self.save_preferences()
        try:
            speed = float(self._speed_var.get())
        except (ValueError, tk.TclError):
            speed = 1.0
        try:
            cd = float(self._countdown_var.get())
        except (ValueError, tk.TclError):
            cd = 3.0
        try:
            hold = max(0.35, min(0.95, float(self._hold_pct_var.get()) / 100.0))
        except (ValueError, tk.TclError):
            hold = 0.80
        try:
            hum = max(0, min(20, int(self._humanize_var.get())))
        except (ValueError, tk.TclError):
            hum = 0
        target_hwnd = self._window_map.get(self._target_win_var.get(), 0)
        return PlaybackConfig(
            speed=speed,
            countdown_s=cd,
            hold_ratio=hold,
            humanize_ms=hum,
            loop=bool(self._loop_var.get()),
            monophonic=bool(self._mono_var.get()),
            preview_only=bool(preview_only),
            target_hwnd=target_hwnd,
            require_target_focus=bool(self._focus_guard_var.get()),
        )

    def start_playback(self, *, preview_only: bool = False) -> None:
        if self.current_song is None:
            self._status_var.set("⚠ Hãy chọn một bài nhạc hoặc mở file MIDI trước.")
            return
        self.engine.set_own_hwnds({self._own_hwnd()})
        cfg = self._build_config(preview_only=preview_only)
        self.engine.start(self.current_song, self.current_preset, cfg)

    def toggle_play_pause(self) -> None:
        st = self.engine.state
        if st in ("playing", "paused"):
            self.engine.toggle_pause()
        elif st == "countdown":
            self.stop_playback()
        else:
            self.start_playback(preview_only=False)

    def toggle_pause_only(self) -> None:
        if self.engine.state in ("playing", "paused"):
            self.engine.toggle_pause()

    def stop_playback(self) -> None:
        self.engine.stop()
        for d in list(self._active_degrees):
            self._set_note_highlight(d, False)
        self._progress_var.set(0.0)
        if self.current_song is not None:
            self._time_var.set(f"0:00 / {_fmt_time(self.current_song.duration_s)}")

    def _reload_library(self, *, auto: bool = False) -> None:
        if auto and not self.library.reload_if_changed():
            return
        if not auto:
            self.library._load()
        prev_id = self.current_song.song_id if self.current_song is not None else None
        prev_title = self.current_song.title if self.current_song is not None else None
        self._refresh_song_list(select_first=False)
        target_idx = 0 if self._songs else None
        for idx, s in enumerate(self._songs):
            if (prev_id and s.song_id == prev_id) or (prev_title and s.title == prev_title):
                target_idx = idx
                break
        if target_idx is not None:
            self._song_listbox.selection_clear(0, "end")
            self._song_listbox.selection_set(target_idx)
            self._select_song(self._songs[target_idx])
        if not auto:
            self._status_var.set(f"🔄 Đã tải lại thư viện ({len(self._songs)} bài).")

    def _schedule_poll(self) -> None:
        if self._destroyed:
            return
        try:
            while True:
                kind, payload = self._ui_queue.get_nowait()
                if kind == "call":
                    try:
                        payload()
                    except Exception:
                        pass
                elif kind == "playback":
                    ev_kind, data = payload
                    self._handle_playback_event(ev_kind, data)
        except queue.Empty:
            pass
        self._poll_tick += 1
        if self._poll_tick % 50 == 0 and not self.engine.is_active:
            try:
                self._reload_library(auto=True)
            except Exception:
                pass
        try:
            self._poll_job = self.root.after(40, self._schedule_poll)
        except tk.TclError:
            self._poll_job = None

    def _handle_playback_event(self, kind: str, data: dict[str, Any]) -> None:
        if self._destroyed:
            return
        if kind == "state":
            st = data.get("state", "idle")
            reason = data.get("reason", "")
            if st == "playing":
                self._status_var.set(f"♪ Đang chơi... ({HOTKEY_PLAY_PAUSE} tạm dừng · {HOTKEY_STOP} dừng khẩn cấp)")
                self._mini_btn_play.configure(text=f"⏸ ({HOTKEY_PLAY_PAUSE})")
            elif st == "paused":
                why = " (rời cửa sổ game)" if reason == "focus_lost" else ""
                self._status_var.set(f"⏸ Đã tạm dừng{why} — nhấn {HOTKEY_PLAY_PAUSE} để tiếp tục.")
                self._mini_btn_play.configure(text=f"▶ ({HOTKEY_PLAY_PAUSE})")
            elif st == "idle":
                self._mini_btn_play.configure(text=f"▶ Đánh ({HOTKEY_PLAY_PAUSE})")
                for d in list(self._active_degrees):
                    self._set_note_highlight(d, False)
                if reason == "stopped":
                    self._status_var.set("⏹ Đã dừng phát & nhả toàn bộ phím.")
        elif kind == "countdown":
            sec = data.get("seconds", 1)
            self._status_var.set(f"⏳ Bắt đầu sau {sec}s — hãy click vào cửa sổ game Petit Planet!")
        elif kind == "progress":
            el = float(data.get("elapsed_s", 0.0))
            tot = max(0.01, float(data.get("total_s", 1.0)))
            self._progress_var.set(min(100.0, max(0.0, (el / tot) * 100.0)))
            self._time_var.set(f"{_fmt_time(el)} / {_fmt_time(tot)}")
        elif kind == "note_on":
            self._set_note_highlight(int(data.get("degree", 1)), True)
        elif kind == "note_off":
            self._set_note_highlight(int(data.get("degree", 1)), False)
        elif kind == "finished":
            self._progress_var.set(100.0)
            self._status_var.set("✓ Đã phát xong bài nhạc!")
        elif kind == "error":
            self._status_var.set(f"⚠ Lỗi: {data.get('message', '')}")

    def destroy(self) -> None:
        if self._destroyed:
            return
        self._destroyed = True
        self._cancel_rebind()
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None
        if self._editor_job is not None:
            try:
                self.root.after_cancel(self._editor_job)
            except tk.TclError:
                pass
            self._editor_job = None
        self.engine.stop()
        self.sender.release_all()
        if self.hotkeys is not None:
            self.hotkeys.stop()
            self.hotkeys = None
        self.save_preferences()
        try:
            self.root.destroy()
        except tk.TclError:
            pass
