# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared Win32 topmost/click-through window utilities, palette, and icon cache."""

from __future__ import annotations

from collections import OrderedDict
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
import sys
import tkinter as tk
from typing import Any

from ...ui_theme import THEME_TOKENS


_GWL_EXSTYLE = -20
_WS_EX_LAYERED = 0x00080000
_WS_EX_TRANSPARENT = 0x00000020
_WS_EX_TOPMOST = 0x00000008
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_NOACTIVATE = 0x08000000
_SWP_NOMOVE = 0x0002
_SWP_NOSIZE = 0x0001
_SWP_NOACTIVATE = 0x0010
_SWP_FRAMECHANGED = 0x0020
_HWND_TOPMOST = -1


@dataclass(frozen=True, slots=True)
class GuidePalette:
    window_bg: str
    header_bg: str
    surface: str
    surface_alt: str
    fg: str
    muted: str
    accent: str
    accent_fg: str
    border: str
    danger: str
    warn_bg: str
    warn_fg: str
    ok_bg: str
    ok_fg: str
    empty_tile: str
    font_family: str


def resolve_guide_palette(theme: str = "dark") -> GuidePalette:
    is_dark = str(theme or "dark").casefold() != "light"
    tok = THEME_TOKENS["dark" if is_dark else "light"]
    if is_dark:
        return GuidePalette(
            window_bg=tok.background,
            header_bg="#241b14",
            surface=tok.surface,
            surface_alt=tok.surface_alt,
            fg=tok.foreground,
            muted=tok.muted,
            accent=tok.accent,
            accent_fg="#2f2217",
            border=tok.border,
            danger="#e06f6c",
            warn_bg="#4a391e",
            warn_fg="#f8d474",
            ok_bg="#283d2c",
            ok_fg="#a5dfa6",
            empty_tile="#30261e",
            font_family="Segoe UI",
        )
    return GuidePalette(
        window_bg=tok.background,
        header_bg="#e7dbc6",
        surface=tok.surface,
        surface_alt=tok.surface_alt,
        fg=tok.foreground,
        muted=tok.muted,
        accent=tok.accent,
        accent_fg="#fffdf7",
        border=tok.border,
        danger="#b54441",
        warn_bg="#f6e7c1",
        warn_fg="#6e4b12",
        ok_bg="#dcebd8",
        ok_fg="#2c5a33",
        empty_tile="#e4d8c3",
        font_family="Segoe UI",
    )


def get_work_area() -> tuple[int, int, int, int]:
    """Return primary monitor work area ``(left, top, right, bottom)``."""
    if sys.platform == "win32":
        try:
            rect = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
        except Exception:
            pass
    return 0, 0, 1366, 728


def compute_drawer_geometry(
    work_area: tuple[int, int, int, int] | None = None,
    *,
    target_w: int = 438,
    target_h: int = 560,
) -> tuple[int, int, int, int]:
    """Clamp drawer dimensions neatly for 1366×768 screens, anchored top-right."""
    wa_l, wa_t, wa_r, wa_b = work_area or get_work_area()
    work_w = max(460, wa_r - wa_l)
    work_h = max(480, wa_b - wa_t)
    w = min(target_w, work_w - 24)
    h = min(target_h, work_h - 40)
    x = wa_r - w - 12
    y = wa_t + max(12, (work_h - h) // 2)
    return int(w), int(h), int(x), int(y)


def resolve_toplevel_hwnd(widget: tk.Misc) -> int:
    if sys.platform != "win32":
        return 0
    try:
        widget.update_idletasks()
        inner = int(widget.winfo_id())
        parent = int(ctypes.windll.user32.GetParent(inner))
        return parent if parent else inner
    except Exception:
        return 0


def apply_overlay_window_styles(
    widget: tk.Misc,
    *,
    click_through: bool = False,
    no_activate: bool = False,
    tool_window: bool = True,
) -> bool:
    """Apply Win32 topmost + optional click-through / no-activate extended styles."""
    if sys.platform != "win32":
        return False
    hwnd = resolve_toplevel_hwnd(widget)
    if not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        style = int(get_long(hwnd, _GWL_EXSTYLE))
        style |= _WS_EX_TOPMOST | _WS_EX_LAYERED
        if tool_window:
            style |= _WS_EX_TOOLWINDOW
        if click_through:
            style |= _WS_EX_TRANSPARENT
        else:
            style &= ~_WS_EX_TRANSPARENT
        if no_activate:
            style |= _WS_EX_NOACTIVATE
        else:
            style &= ~_WS_EX_NOACTIVATE
        set_long(hwnd, _GWL_EXSTYLE, style)
        user32.SetWindowPos(
            hwnd,
            _HWND_TOPMOST,
            0,
            0,
            0,
            0,
            _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE | _SWP_FRAMECHANGED,
        )
        return True
    except Exception:
        return False


def make_draggable(handle_widget: tk.Misc, target_window: tk.Toplevel) -> None:
    """Enable smooth mouse dragging on a custom frameless titlebar widget."""
    drag_state: dict[str, int] = {"dx": 0, "dy": 0}

    def _on_press(event: tk.Event) -> None:
        drag_state["dx"] = int(event.x_root) - int(target_window.winfo_x())
        drag_state["dy"] = int(event.y_root) - int(target_window.winfo_y())

    def _on_drag(event: tk.Event) -> None:
        nx = int(event.x_root) - drag_state["dx"]
        ny = int(event.y_root) - drag_state["dy"]
        target_window.geometry(f"+{nx}+{ny}")

    handle_widget.bind("<ButtonPress-1>", _on_press, add="+")
    handle_widget.bind("<B1-Motion>", _on_drag, add="+")


class IconLoader:
    """LRU-bounded PIL -> ImageTk icon cache keyed by ``(path, size)``."""

    def __init__(self, master: tk.Misc, *, max_entries: int = 240) -> None:
        self._master = master
        self._max_entries = max(32, int(max_entries))
        self._cache: OrderedDict[tuple[str, int], Any] = OrderedDict()

    def get(self, path: Path | None, size: int = 28) -> Any | None:
        if path is None or not path.is_file():
            return None
        key = (str(path), int(size))
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            return cached
        try:
            from PIL import Image, ImageTk

            with Image.open(path) as raw:
                resized = raw.convert("RGBA").resize((int(size), int(size)), Image.Resampling.LANCZOS)
                photo = ImageTk.PhotoImage(resized, master=self._master)
        except Exception:
            return None
        self._cache[key] = photo
        while len(self._cache) > self._max_entries:
            self._cache.popitem(last=False)
        return photo

    def clear(self) -> None:
        self._cache.clear()


def rarity_color(rarity_code: str) -> str:
    return {
        "base": "#9b9388",
        "q-blue": "#5ea6e6",
        "q-purple": "#a97cd8",
        "q-gold": "#ecc14f",
    }.get(rarity_code, "#9b9388")


def color_badge_hex(color_label_vi: str, fallback: str = "#d7b98e") -> str:
    label = (color_label_vi or "").casefold()
    table = (
        ("nhung đen", "#3c3430"),
        ("đen", "#3c3430"),
        ("sao đêm", "#404578"),
        ("trắng", "#f3efe6"),
        ("sương giá", "#e4eef5"),
        ("vàng sữa", "#f2df9e"),
        ("vàng rực", "#f0c239"),
        ("vàng tơ", "#ebd06a"),
        ("vàng", "#ecc14f"),
        ("cam rực", "#ec843c"),
        ("cam", "#e69049"),
        ("đào sữa", "#f4c2ba"),
        ("hồng nhạt", "#f4b9c8"),
        ("ráng hồng", "#ee8ca5"),
        ("ráng gấm", "#e87e70"),
        ("hồng", "#eb8ea7"),
        ("đỏ tía", "#a24066"),
        ("ráng đỏ", "#d45a52"),
        ("đỏ", "#d45650"),
        ("tím thắm", "#7f4da8"),
        ("chạng vạng", "#7c67a6"),
        ("mây tím", "#b08bd4"),
        ("tím", "#9e77c7"),
        ("hè xanh", "#62b5a8"),
        ("lam nhạt", "#94c6eb"),
        ("lam", "#5ea4e3"),
        ("xanh", "#68b581"),
        ("lục", "#68b581"),
        ("champagne", "#ecd3a5"),
    )
    for key, hx in table:
        if key in label:
            return hx
    return fallback
