# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tab 4: Fish / Insects / Shore Creatures Guide with Live "Active Now" Filter."""

from __future__ import annotations

import tkinter as tk
from typing import Any, Callable

from ..creature_engine import CreatureGuideEngine, current_time_bucket
from ..models import CreatureGuideItem
from .window import GuidePalette, IconLoader, rarity_color, style_option_menu


_CAT_LABELS = {
    "Tất cả": "Tất cả",
    "fish": "🐟 Cá",
    "insects": "🦋 Côn Trùng",
    "shore_creatures": "🦀 Bờ Biển",
}


class CreatureGuideView(tk.Frame):
    """Browse 317 Gameta creatures sorted by sell value with Day/Night Active Now filter."""

    def __init__(
        self,
        parent: tk.Misc,
        engine: CreatureGuideEngine,
        icon_loader: IconLoader,
        palette: GuidePalette,
        *,
        on_pin_payload: Callable[[dict[str, Any]], None],
        on_request_ocr_scan: Callable[[], None],
    ) -> None:
        super().__init__(parent, bg=palette.window_bg, bd=0, highlightthickness=0)
        self.engine = engine
        self.icons = icon_loader
        self.palette = palette
        self._on_pin = on_pin_payload
        self._on_ocr_scan = on_request_ocr_scan

        self._cat = "Tất cả"
        self._search_var = tk.StringVar(value="")
        self._active_now_var = tk.BooleanVar(value=True)
        self._weather_var = tk.StringVar(value="Tất cả")
        self._zone_var = tk.StringVar(value="Tất cả")
        self._visible: list[CreatureGuideItem] = []
        self._selected_id: int | None = None

        self._build_ui()
        self._refresh_list()

    def _build_ui(self) -> None:
        p = self.palette
        self._cat_row = tk.Frame(self, bg=p.window_bg, padx=8, pady=4)
        self._cat_row.pack(fill="x")
        self._cat_btns: dict[str, tk.Button] = {}
        for key, label in _CAT_LABELS.items():
            b = tk.Button(
                self._cat_row,
                text=label,
                command=lambda k=key: self._set_cat(k),
                bd=0,
                padx=7,
                pady=3,
                font=(p.font_family, 8, "bold"),
                cursor="hand2",
            )
            b.pack(side="left", padx=(0, 3))
            self._cat_btns[key] = b

        self._btn_ocr = tk.Button(
            self._cat_row,
            text="📷 OCR",
            command=self._on_ocr_scan,
            bg=p.surface_alt,
            fg=p.fg,
            activebackground=p.accent,
            activeforeground=p.accent_fg,
            bd=0,
            padx=6,
            pady=3,
            font=(p.font_family, 7),
            cursor="hand2",
        )
        self._btn_ocr.pack(side="right")

        self._search_row = tk.Frame(self, bg=p.window_bg, padx=8, pady=2)
        self._search_row.pack(fill="x")
        self._search_entry = tk.Entry(
            self._search_row,
            textvariable=self._search_var,
            bg=p.surface,
            fg=p.fg,
            insertbackground=p.fg,
            relief="flat",
            highlightbackground=p.border,
            highlightcolor=p.accent,
            highlightthickness=1,
            font=(p.font_family, 8),
        )
        self._search_entry.pack(side="left", fill="x", expand=True, ipady=2, padx=(0, 6))
        self._search_var.trace_add("write", lambda *_: self._refresh_list())

        bucket = current_time_bucket()
        self._active_chk = tk.Checkbutton(
            self._search_row,
            text=f"🕒 Đang ra ({bucket})",
            variable=self._active_now_var,
            command=self._refresh_list,
            bg=p.window_bg,
            fg=p.accent,
            selectcolor=p.surface,
            activebackground=p.window_bg,
            activeforeground=p.accent,
            font=(p.font_family, 7, "bold"),
        )
        self._active_chk.pack(side="right")

        self._filter_row = tk.Frame(self, bg=p.window_bg, padx=8, pady=2)
        self._filter_row.pack(fill="x")
        self._lbl_weather = tk.Label(self._filter_row, text="Thời tiết:", bg=p.window_bg, fg=p.muted, font=(p.font_family, 7))
        self._lbl_weather.pack(side="left")
        weas = self.engine.list_weathers()
        self._weather_menu = tk.OptionMenu(self._filter_row, self._weather_var, *weas, command=lambda _v: self._refresh_list())
        style_option_menu(self._weather_menu, p, font_size=7, width=13)
        self._weather_menu.pack(side="left", padx=(2, 8))

        self._lbl_zone = tk.Label(self._filter_row, text="Khu:", bg=p.window_bg, fg=p.muted, font=(p.font_family, 7))
        self._lbl_zone.pack(side="left")
        zones = self.engine.list_zones()
        self._zone_menu = tk.OptionMenu(self._filter_row, self._zone_var, *zones, command=lambda _v: self._refresh_list())
        style_option_menu(self._zone_menu, p, font_size=7, width=7)
        self._zone_menu.pack(side="left", padx=2)

        self._split = tk.Frame(self, bg=p.window_bg, padx=8, pady=4)
        self._split.pack(fill="both", expand=True)

        self._list_wrap = tk.Frame(self._split, bg=p.surface, width=182, highlightbackground=p.border, highlightthickness=1)
        self._list_wrap.pack(side="left", fill="y", padx=(0, 6))
        self._list_wrap.pack_propagate(False)
        self._listbox = tk.Listbox(
            self._list_wrap,
            bg=p.surface,
            fg=p.fg,
            selectbackground=p.accent,
            selectforeground=p.accent_fg,
            borderwidth=0,
            highlightthickness=0,
            activestyle="none",
            font=(p.font_family, 8),
        )
        sb = tk.Scrollbar(self._list_wrap, orient="vertical", command=self._listbox.yview)
        self._listbox.configure(yscrollcommand=sb.set)
        self._listbox.pack(side="left", fill="both", expand=True, padx=2, pady=2)
        sb.pack(side="right", fill="y")
        self._listbox.bind("<<ListboxSelect>>", self._on_select)

        self._detail_box = tk.Frame(self._split, bg=p.surface, padx=10, pady=8, highlightbackground=p.border, highlightthickness=1)
        self._detail_box.pack(side="left", fill="both", expand=True)

    def _set_cat(self, cat: str) -> None:
        self._cat = cat
        self._refresh_list()

    def select_creature_from_external(self, entity_id: int) -> None:
        if self.engine.get_creature(entity_id) is None:
            return
        self._selected_id = entity_id
        self._render_detail()

    def _refresh_list(self) -> None:
        p = self.palette
        for k, b in self._cat_btns.items():
            b.configure(
                bg=p.accent if k == self._cat else p.surface_alt,
                fg=p.accent_fg if k == self._cat else p.fg,
            )
        self._visible = self.engine.search_creatures(
            self._search_var.get(),
            category=self._cat,
            active_now=bool(self._active_now_var.get()),
            weather=self._weather_var.get(),
            zone=self._zone_var.get(),
            sort_by="value_desc",
        )
        self._listbox.delete(0, "end")
        for cr in self._visible:
            badge = "★" if cr.rarity == "q-gold" else ("◆" if cr.rarity == "q-purple" else "·")
            price = f" ({int(cr.sell_value)})" if cr.sell_value else ""
            self._listbox.insert("end", f"{badge} {cr.name_vi}{price}")
        if self._visible and self._selected_id not in {c.entity_id for c in self._visible}:
            self._selected_id = self._visible[0].entity_id
        elif not self._visible:
            self._selected_id = None
        self._render_detail()

    def _on_select(self, _event: tk.Event) -> None:
        sel = self._listbox.curselection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self._visible):
            self._selected_id = self._visible[idx].entity_id
            self._render_detail()

    def get_pin_payload(self) -> dict[str, Any]:
        cr = self.engine.get_creature(self._selected_id) if self._selected_id is not None else None
        if cr is None:
            return {"title": "🐟 Sinh vật", "subtitle": "Chưa chọn sinh vật.", "lines": ()}
        lines = [
            f"📍 Nơi sống: {cr.habitat}",
            f"🕒 Thời gian: {cr.time_reference}",
            f"🌦 Thời tiết: {cr.weather}",
            f"🍂 Mùa: {cr.season}",
        ]
        if cr.shadow_size:
            lines.append(f"🐟 Cỡ bóng: {cr.shadow_size}")
        if cr.zones:
            lines.append(f"🌌 Khu: {', '.join(cr.zones)}")
        return {
            "title": f"{cr.name_vi}",
            "subtitle": f"Giá bán: {int(cr.sell_value or 0)} Xu",
            "lines": tuple(lines),
        }

    def _render_detail(self) -> None:
        p = self.palette
        for ch in self._detail_box.winfo_children():
            ch.destroy()
        cr = self.engine.get_creature(self._selected_id) if self._selected_id is not None else None
        if cr is None:
            tk.Label(
                self._detail_box,
                text="Không có sinh vật khớp bộ lọc hiện tại.",
                bg=p.surface, fg=p.muted, font=(p.font_family, 8), wraplength=190, justify="left",
            ).pack(anchor="w", pady=8)
            return

        hdr = tk.Frame(self._detail_box, bg=p.surface)
        hdr.pack(fill="x")
        photo = self.icons.get(cr.icon_path, 44)
        if photo is not None:
            tk.Label(hdr, image=photo, bg=p.surface, bd=0).pack(side="left", padx=(0, 8))
        tb = tk.Frame(hdr, bg=p.surface)
        tb.pack(side="left", fill="x", expand=True)
        tk.Label(
            tb, text=cr.name_vi, bg=p.surface, fg=rarity_color(cr.rarity, is_dark=p.is_dark) if cr.rarity in ("q-gold", "q-purple") else p.fg,
            font=(p.font_family, 10, "bold"), anchor="w", wraplength=145, justify="left",
        ).pack(fill="x")
        if cr.name_en:
            tk.Label(
                tb, text=cr.name_en, bg=p.surface, fg=p.muted,
                font=(p.font_family, 7), anchor="w", wraplength=145, justify="left",
            ).pack(fill="x")

        tk.Frame(self._detail_box, bg=p.border, height=1).pack(fill="x", pady=6)
        rows = [
            f"💰 Giá bán: {int(cr.sell_value)} Xu" if cr.sell_value is not None else "💰 Giá bán: —",
            f"📍 Nơi sống: {cr.habitat}",
            f"🕒 Khung giờ: {cr.time_reference}",
            f"🌦 Thời tiết: {cr.weather}",
            f"🍂 Mùa: {cr.season}",
        ]
        if cr.shadow_size:
            rows.append(f"🎯 Cỡ bóng: {cr.shadow_size}")
        if cr.zones:
            rows.append(f"🌌 Độc quyền khu: {', '.join(cr.zones)}")
        for line in rows:
            tk.Label(
                self._detail_box, text=line, bg=p.surface, fg=p.fg,
                font=(p.font_family, 8), anchor="w", wraplength=205, justify="left",
            ).pack(fill="x", pady=2)

        tk.Button(
            self._detail_box,
            text="📌 Ghim mục tiêu (Alt+P)",
            command=lambda: self._on_pin(self.get_pin_payload()),
            bg=p.accent, fg=p.accent_fg, bd=0, padx=8, pady=5,
            font=(p.font_family, 8, "bold"), cursor="hand2",
        ).pack(fill="x", side="bottom", pady=(6, 0))

    def apply_theme(self, palette: GuidePalette) -> None:
        self.palette = palette
        self.configure(bg=palette.window_bg)
        self._cat_row.configure(bg=palette.window_bg)
        self._btn_ocr.configure(
            bg=palette.surface_alt,
            fg=palette.fg,
            activebackground=palette.accent,
            activeforeground=palette.accent_fg,
        )
        self._search_row.configure(bg=palette.window_bg)
        self._search_entry.configure(
            bg=palette.surface,
            fg=palette.fg,
            insertbackground=palette.fg,
            highlightbackground=palette.border,
            highlightcolor=palette.accent,
        )
        self._active_chk.configure(
            bg=palette.window_bg,
            fg=palette.accent,
            selectcolor=palette.surface,
            activebackground=palette.window_bg,
            activeforeground=palette.accent,
        )
        self._filter_row.configure(bg=palette.window_bg)
        self._lbl_weather.configure(bg=palette.window_bg, fg=palette.muted)
        style_option_menu(self._weather_menu, palette, font_size=7, width=13)
        self._lbl_zone.configure(bg=palette.window_bg, fg=palette.muted)
        style_option_menu(self._zone_menu, palette, font_size=7, width=7)
        self._split.configure(bg=palette.window_bg)
        self._list_wrap.configure(bg=palette.surface, highlightbackground=palette.border)
        self._listbox.configure(
            bg=palette.surface,
            fg=palette.fg,
            selectbackground=palette.accent,
            selectforeground=palette.accent_fg,
        )
        self._detail_box.configure(bg=palette.surface, highlightbackground=palette.border)
        self._refresh_list()
