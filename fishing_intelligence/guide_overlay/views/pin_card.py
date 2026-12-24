# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Compact translucent click-through Pin Card (Alt+P) floating over the game."""

from __future__ import annotations

import tkinter as tk
from typing import Any

from .window import (
    GuidePalette,
    apply_overlay_window_styles,
    get_work_area,
    resolve_guide_palette,
)


class PinCardWindow:
    """Read-only 224×236 px click-through mini-overlay showing pinned guide data."""

    def __init__(self, master: tk.Misc, *, theme: str = "dark") -> None:
        self.master = master
        self.palette: GuidePalette = resolve_guide_palette(theme)
        self.window = tk.Toplevel(master)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        try:
            self.window.attributes("-alpha", 0.86)
        except tk.TclError:
            pass

        self._container = tk.Frame(
            self.window,
            bg=self.palette.window_bg,
            highlightbackground=self.palette.accent,
            highlightthickness=1,
            bd=0,
        )
        self._container.pack(fill="both", expand=True)

        self._title_lbl = tk.Label(
            self._container,
            text="📌 Đang ghim",
            bg=self.palette.header_bg,
            fg=self.palette.accent,
            font=(self.palette.font_family, 9, "bold"),
            anchor="w",
            padx=8,
            pady=4,
        )
        self._title_lbl.pack(fill="x")

        self._body = tk.Frame(self._container, bg=self.palette.window_bg, padx=8, pady=6)
        self._body.pack(fill="both", expand=True)

        self._footer = tk.Label(
            self._container,
            text="Alt+P mở khóa · Alt+G ẩn",
            bg=self.palette.header_bg,
            fg=self.palette.muted,
            font=(self.palette.font_family, 7),
            pady=3,
        )
        self._footer.pack(fill="x", side="bottom")

        self._visible = False
        self._last_payload: dict[str, Any] = {
            "title": "📌 Chưa ghim nội dung",
            "subtitle": "Mở Sổ Tay (Alt+G) rồi bấm nút Ghim.",
            "lines": (),
        }

    @property
    def visible(self) -> bool:
        return self._visible

    def set_theme(self, theme: str) -> None:
        self.palette = resolve_guide_palette(theme)
        self._container.configure(
            bg=self.palette.window_bg,
            highlightbackground=self.palette.accent,
        )
        self._title_lbl.configure(bg=self.palette.header_bg, fg=self.palette.accent)
        self._body.configure(bg=self.palette.window_bg)
        self._footer.configure(bg=self.palette.header_bg, fg=self.palette.muted)
        if self._visible:
            self.render(self._last_payload)

    def render(self, payload: dict[str, Any]) -> None:
        self._last_payload = dict(payload)
        p = self.palette
        self._title_lbl.configure(text=str(payload.get("title") or "📌 Đang ghim")[:32])
        for child in self._body.winfo_children():
            child.destroy()

        subtitle = str(payload.get("subtitle") or "").strip()
        if subtitle:
            tk.Label(
                self._body,
                text=subtitle,
                bg=p.window_bg,
                fg=p.muted,
                font=(p.font_family, 8),
                wraplength=204,
                justify="left",
                anchor="w",
            ).pack(fill="x", pady=(0, 4))

        grid = payload.get("grid")
        if grid:
            rows = len(grid)
            cols = len(grid[0]) if rows else 0
            cell = min(34, 152 // max(rows, cols, 1))
            canvas = tk.Canvas(
                self._body,
                width=cols * cell + 2,
                height=rows * cell + 2,
                bg=p.window_bg,
                highlightthickness=0,
                bd=0,
            )
            canvas.pack(pady=(2, 4))
            for r in range(rows):
                for c in range(cols):
                    token, fill, fg = grid[r][c]
                    x0, y0 = c * cell + 1, r * cell + 1
                    canvas.create_rectangle(
                        x0, y0, x0 + cell - 2, y0 + cell - 2,
                        fill=fill, outline=p.border, width=1,
                    )
                    if token:
                        canvas.create_text(
                            x0 + (cell - 2) / 2,
                            y0 + (cell - 2) / 2,
                            text=str(token)[:2],
                            fill=fg,
                            font=(p.font_family, 8, "bold"),
                        )

        lines = payload.get("lines") or ()
        for line in lines[:7]:
            tk.Label(
                self._body,
                text=str(line),
                bg=p.window_bg,
                fg=p.fg,
                font=(p.font_family, 8),
                wraplength=204,
                justify="left",
                anchor="w",
            ).pack(fill="x", pady=1)

    def show(self, payload: dict[str, Any] | None = None) -> None:
        if payload is not None:
            self.render(payload)
        wa_l, wa_t, wa_r, _wa_b = get_work_area()
        w, h = 224, 236
        x = wa_r - w - 16
        y = wa_t + 64
        self.window.geometry(f"{w}x{h}+{x}+{y}")
        self.window.deiconify()
        self.window.lift()
        apply_overlay_window_styles(self.window, click_through=True, no_activate=True, tool_window=True)
        self._visible = True

    def hide(self) -> None:
        self.window.withdraw()
        self._visible = False

    def destroy(self) -> None:
        try:
            self.window.destroy()
        except tk.TclError:
            pass
