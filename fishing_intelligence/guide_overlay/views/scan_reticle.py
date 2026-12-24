# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Translucent alignable grid reticle for single-shot flower bed scanning."""

from __future__ import annotations

import tkinter as tk
from typing import Callable

from .window import (
    GuidePalette,
    apply_overlay_window_styles,
    get_work_area,
    make_draggable,
    resolve_guide_palette,
    style_option_menu,
)


class ScanReticleWindow:
    """User-aligned 3×3 or 4×4 reticle frame captured once on explicit click."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        on_capture: Callable[[tuple[int, int, int, int], str, int, int], None],
        on_cancel: Callable[[], None],
        species_options: list[tuple[str, str]],
        theme: str = "dark",
    ) -> None:
        self.master = master
        self._on_capture = on_capture
        self._on_cancel = on_cancel
        self._species_options = species_options
        self._species_name_to_key = {name: key for key, name in species_options}
        self._palette: GuidePalette = resolve_guide_palette(theme)
        self._destroyed = False

        self.window = tk.Toplevel(master)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        # Use transparentkey on Windows so the interior sees straight through to the game.
        self._chroma = "#010203"
        try:
            self.window.wm_attributes("-transparentcolor", self._chroma)
        except tk.TclError:
            self.window.attributes("-alpha", 0.72)

        self._rows = 3
        self._cols = 3
        self._species_var = tk.StringVar(value=species_options[0][1] if species_options else "")
        self._size_var = tk.StringVar(value="3×3")

        self._bar = tk.Frame(self.window, bg=self._palette.header_bg, padx=6, pady=4)
        self._bar.pack(fill="x", side="top")
        make_draggable(self._bar, self.window)

        self._title_lbl = tk.Label(
            self._bar,
            text="📷 Căn khung lên luống hoa",
            bg=self._palette.header_bg,
            fg=self._palette.accent,
            font=(self._palette.font_family, 8, "bold"),
        )
        self._title_lbl.pack(side="left", padx=(0, 6))

        self._sp_menu: tk.OptionMenu | None = None
        if species_options:
            self._sp_menu = tk.OptionMenu(self._bar, self._species_var, *(name for _k, name in species_options))
            style_option_menu(self._sp_menu, self._palette, font_size=8)
            self._sp_menu.pack(side="left", padx=2)

        self._size_menu = tk.OptionMenu(self._bar, self._size_var, "3×3", "4×4", command=self._on_size_change)
        style_option_menu(self._size_menu, self._palette, font_size=8)
        self._size_menu.pack(side="left", padx=2)

        self._btn_capture = tk.Button(
            self._bar,
            text="Chụp",
            command=self._confirm,
            bg=self._palette.accent,
            fg=self._palette.accent_fg,
            activebackground=self._palette.accent,
            activeforeground=self._palette.accent_fg,
            bd=0,
            padx=8,
            pady=2,
            font=(self._palette.font_family, 8, "bold"),
            cursor="hand2",
        )
        self._btn_capture.pack(side="right", padx=(4, 0))

        self._btn_cancel = tk.Button(
            self._bar,
            text="Hủy",
            command=self._cancel,
            bg=self._palette.surface_alt,
            fg=self._palette.fg,
            activebackground=self._palette.surface,
            activeforeground=self._palette.fg,
            bd=0,
            padx=6,
            pady=2,
            font=(self._palette.font_family, 8),
            cursor="hand2",
        )
        self._btn_cancel.pack(side="right")

        self._canvas = tk.Canvas(
            self.window,
            bg=self._chroma,
            highlightthickness=2,
            highlightbackground=self._palette.accent,
            bd=0,
        )
        self._canvas.pack(fill="both", expand=True)
        self._canvas.bind("<Configure>", lambda _e: self._draw_grid())

        self._grip = tk.Label(
            self._canvas,
            text="◢",
            bg=self._palette.header_bg,
            fg=self._palette.accent,
            cursor="size_nw_se",
            font=(self._palette.font_family, 9, "bold"),
        )
        self._grip.place(relx=1.0, rely=1.0, anchor="se")
        self._grip_state: dict[str, int] = {"sx": 0, "sy": 0, "sw": 320, "sh": 320}
        self._grip.bind("<ButtonPress-1>", self._start_resize)
        self._grip.bind("<B1-Motion>", self._do_resize)

        self.window.bind("<Return>", lambda _e: self._confirm())
        self.window.bind("<Escape>", lambda _e: self._cancel())
        self._visible = False

    def set_theme(self, theme: str) -> None:
        if self._destroyed:
            return
        p = resolve_guide_palette(theme)
        self._palette = p
        self._bar.configure(bg=p.header_bg)
        self._title_lbl.configure(bg=p.header_bg, fg=p.accent)
        if self._sp_menu is not None:
            style_option_menu(self._sp_menu, p, font_size=8)
        style_option_menu(self._size_menu, p, font_size=8)
        self._btn_capture.configure(
            bg=p.accent,
            fg=p.accent_fg,
            activebackground=p.accent,
            activeforeground=p.accent_fg,
        )
        self._btn_cancel.configure(
            bg=p.surface_alt,
            fg=p.fg,
            activebackground=p.surface,
            activeforeground=p.fg,
        )
        self._canvas.configure(highlightbackground=p.accent)
        self._grip.configure(bg=p.header_bg, fg=p.accent)
        self._draw_grid()

    def _on_size_change(self, val: str) -> None:
        if val == "4×4":
            self._rows, self._cols = 4, 4
        else:
            self._rows, self._cols = 3, 3
        self._draw_grid()

    def _start_resize(self, event: tk.Event) -> None:
        self._grip_state["sx"] = int(event.x_root)
        self._grip_state["sy"] = int(event.y_root)
        self._grip_state["sw"] = int(self.window.winfo_width())
        self._grip_state["sh"] = int(self.window.winfo_height())

    def _do_resize(self, event: tk.Event) -> None:
        nw = max(210, self._grip_state["sw"] + (int(event.x_root) - self._grip_state["sx"]))
        nh = max(210, self._grip_state["sh"] + (int(event.y_root) - self._grip_state["sy"]))
        self.window.geometry(f"{nw}x{nh}")

    def _draw_grid(self) -> None:
        c = self._canvas
        c.delete("grid_line")
        w = max(1, int(c.winfo_width()))
        h = max(1, int(c.winfo_height()))
        for r in range(1, self._rows):
            y = int(round(h * r / self._rows))
            c.create_line(0, y, w, y, fill=self._palette.accent, width=1, dash=(4, 3), tags="grid_line")
        for col in range(1, self._cols):
            x = int(round(w * col / self._cols))
            c.create_line(x, 0, x, h, fill=self._palette.accent, width=1, dash=(4, 3), tags="grid_line")

    def show(self, *, species_key: str | None = None, rows: int = 3, cols: int = 3) -> None:
        if species_key:
            for k, name in self._species_options:
                if k == species_key:
                    self._species_var.set(name)
                    break
        self._rows, self._cols = rows, cols
        self._size_var.set("4×4" if rows == 4 else "3×3")
        wa_l, wa_t, wa_r, wa_b = get_work_area()
        w, h = 340, 320
        x = wa_l + max(20, (wa_r - wa_l - w) // 2)
        y = wa_t + max(20, (wa_b - wa_t - h) // 2)
        self.window.geometry(f"{w}x{h}+{x}+{y}")
        self.window.deiconify()
        self.window.lift()
        apply_overlay_window_styles(self.window, click_through=False, no_activate=False, tool_window=True)
        self._draw_grid()
        self._visible = True

    def hide(self) -> None:
        self.window.withdraw()
        self._visible = False

    def _confirm(self) -> None:
        self.window.update_idletasks()
        cx = int(self._canvas.winfo_rootx())
        cy = int(self._canvas.winfo_rooty())
        cw = max(60, int(self._canvas.winfo_width()))
        ch = max(60, int(self._canvas.winfo_height()))
        bbox = (cx, cy, cx + cw, cy + ch)
        sp_key = self._species_name_to_key.get(self._species_var.get(), "")
        self.hide()
        self.window.update()
        self.window.after(60, lambda: None if self._destroyed else self._on_capture(bbox, sp_key, self._rows, self._cols))

    def _cancel(self) -> None:
        self.hide()
        self._on_cancel()

    def destroy(self) -> None:
        self._destroyed = True
        try:
            self.window.destroy()
        except tk.TclError:
            pass
