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
_HWND_NOTOPMOST = -2


def _get_user32() -> Any:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetParent.argtypes = (wintypes.HWND,)
    user32.GetParent.restype = wintypes.HWND
    if hasattr(user32, "GetWindowLongPtrW"):
        user32.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
        user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    else:
        user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
        user32.GetWindowLongW.restype = wintypes.LONG
    if hasattr(user32, "SetWindowLongPtrW"):
        user32.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
        user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    else:
        user32.SetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.LONG)
        user32.SetWindowLongW.restype = wintypes.LONG
    user32.SetWindowPos.argtypes = (
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    )
    user32.SetWindowPos.restype = wintypes.BOOL
    return user32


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
    is_dark: bool = True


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
            is_dark=True,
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
        is_dark=False,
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
        user32 = _get_user32()
        inner = int(widget.winfo_id())
        parent = user32.GetParent(wintypes.HWND(inner))
        return int(parent) if parent else inner
    except Exception:
        return 0


def apply_overlay_window_styles(
    widget: tk.Misc,
    *,
    click_through: bool = False,
    no_activate: bool = False,
    tool_window: bool = True,
) -> bool:
    """Apply 64-bit-safe Win32 topmost + optional click-through / no-activate extended styles."""
    try:
        widget.attributes("-topmost", True)
    except tk.TclError:
        pass
    if sys.platform != "win32":
        return False
    hwnd = resolve_toplevel_hwnd(widget)
    if not hwnd:
        return False
    try:
        user32 = _get_user32()
        get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        hwnd_obj = wintypes.HWND(hwnd)
        style = int(get_long(hwnd_obj, _GWL_EXSTYLE))
        style |= _WS_EX_TOPMOST
        if click_through:
            style |= _WS_EX_LAYERED | _WS_EX_TRANSPARENT
        else:
            style &= ~_WS_EX_TRANSPARENT
        if tool_window:
            style |= _WS_EX_TOOLWINDOW
        if no_activate:
            style |= _WS_EX_NOACTIVATE
        else:
            style &= ~_WS_EX_NOACTIVATE
        set_long(hwnd_obj, _GWL_EXSTYLE, style)
        flags = _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE | _SWP_FRAMECHANGED
        user32.SetWindowPos(hwnd_obj, wintypes.HWND(_HWND_TOPMOST), 0, 0, 0, 0, flags)
        verified = int(get_long(hwnd_obj, _GWL_EXSTYLE))
        return bool(verified & _WS_EX_TOPMOST)
    except Exception:
        return False


def raise_window_topmost(widget: tk.Misc) -> bool:
    """Lightweight zero-flicker Z-order re-assertion above borderless fullscreen windows."""
    if sys.platform != "win32":
        return False
    hwnd = resolve_toplevel_hwnd(widget)
    if not hwnd:
        return False
    try:
        user32 = _get_user32()
        return bool(
            user32.SetWindowPos(
                wintypes.HWND(hwnd),
                wintypes.HWND(_HWND_TOPMOST),
                0,
                0,
                0,
                0,
                _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE,
            )
        )
    except Exception:
        return False


def set_window_always_on_top(widget: tk.Misc, enabled: bool) -> bool:
    """Toggle always-on-top Z-order using both Tk and 64-bit-safe Win32 ``SetWindowPos``."""
    on = bool(enabled)
    try:
        widget.attributes("-topmost", on)
    except tk.TclError:
        pass
    if sys.platform != "win32":
        return False
    hwnd = resolve_toplevel_hwnd(widget)
    if not hwnd:
        return False
    try:
        user32 = _get_user32()
        z_after = wintypes.HWND(_HWND_TOPMOST if on else _HWND_NOTOPMOST)
        return bool(
            user32.SetWindowPos(
                wintypes.HWND(hwnd),
                z_after,
                0,
                0,
                0,
                0,
                _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE,
            )
        )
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


def rarity_color(rarity_code: str, *, is_dark: bool = True) -> str:
    if is_dark:
        return {
            "base": "#9b9388",
            "q-blue": "#5ea6e6",
            "q-purple": "#a97cd8",
            "q-gold": "#ecc14f",
        }.get(rarity_code, "#9b9388")
    return {
        "base": "#6b6359",
        "q-blue": "#2c6ea8",
        "q-purple": "#7c49b5",
        "q-gold": "#9b6d10",
    }.get(rarity_code, "#6b6359")


def _hex_relative_luminance(hex_color: str) -> float | None:
    s = str(hex_color or "").strip().lstrip("#")
    if len(s) != 6:
        return None
    try:
        vals = [int(s[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    except ValueError:
        return None
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in vals]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def readable_fg(swatch_hex: str, bg_hex: str, fallback: str, min_ratio: float = 3.0) -> str:
    """Return ``swatch_hex`` if WCAG contrast against ``bg_hex`` meets ``min_ratio``, else ``fallback``."""
    lum_fg = _hex_relative_luminance(swatch_hex)
    lum_bg = _hex_relative_luminance(bg_hex)
    if lum_fg is None or lum_bg is None:
        return fallback
    hi, lo = max(lum_fg, lum_bg), min(lum_fg, lum_bg)
    ratio = (hi + 0.05) / (lo + 0.05)
    return swatch_hex if ratio >= float(min_ratio) else fallback


def style_option_menu(
    menu_widget: tk.OptionMenu,
    palette: GuidePalette,
    *,
    font_size: int = 8,
    bold: bool = False,
    width: int | None = None,
) -> None:
    """Style both an ``OptionMenu`` button and its dropdown popup menu."""
    font = (palette.font_family, font_size, "bold") if bold else (palette.font_family, font_size)
    cfg: dict[str, Any] = {
        "bg": palette.surface_alt,
        "fg": palette.fg,
        "activebackground": palette.accent,
        "activeforeground": palette.accent_fg,
        "highlightthickness": 0,
        "bd": 0,
        "font": font,
    }
    if width is not None:
        cfg["width"] = width
    menu_widget.configure(**cfg)
    try:
        menu_widget["menu"].configure(
            bg=palette.surface_alt,
            fg=palette.fg,
            activebackground=palette.accent,
            activeforeground=palette.accent_fg,
            bd=0,
            tearoff=0,
        )
    except tk.TclError:
        pass


def bind_canvas_mousewheel(canvas: tk.Canvas) -> None:
    """Bind scoped ``<MouseWheel>`` on the canvas's toplevel without global ``bind_all``."""
    toplevel = canvas.winfo_toplevel()

    def _on_wheel(event: tk.Event) -> None:
        try:
            if not canvas.winfo_exists() or not canvas.winfo_ismapped():
                return
            cx, cy = int(canvas.winfo_rootx()), int(canvas.winfo_rooty())
            cw, ch = int(canvas.winfo_width()), int(canvas.winfo_height())
            if not (cx <= int(event.x_root) <= cx + cw and cy <= int(event.y_root) <= cy + ch):
                return
            delta = int(getattr(event, "delta", 0))
            if delta == 0:
                return
            step = (-1 if delta > 0 else 1) * max(1, abs(delta) // 120)
            canvas.yview_scroll(step, "units")
        except tk.TclError:
            return

    toplevel.bind("<MouseWheel>", _on_wheel, add="+")


def safe_int_var(var: tk.IntVar, default: int, min_val: int, max_val: int) -> int:
    """Safely read and clamp a ``tk.IntVar`` even if its Spinbox is temporarily empty."""
    try:
        val = int(var.get())
    except (tk.TclError, ValueError):
        val = int(default)
    return max(int(min_val), min(int(max_val), val))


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
