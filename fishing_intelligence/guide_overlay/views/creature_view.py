# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tab 4: Fish / Insects / Shore Creatures — single-column progressive disclosure (9.5–11pt)."""

from __future__ import annotations

import tkinter as tk
from typing import Any, Callable

from ..creature_engine import CreatureGuideEngine, current_time_bucket
from ..models import CreatureGuideItem
from .window import (
    GuidePalette,
    IconLoader,
    bind_canvas_mousewheel,
    cancel_debounced,
    rarity_color,
    schedule_debounced,
    style_option_menu,
)


_CAT_LABELS = {
    "Tất cả": "Tất cả",
    "fish": "🐟 Cá",
    "insects": "🦋 Bọ",
    "shore_creatures": "🦀 Biển",
}


class CreatureGuideView(tk.Frame):
    """Search-first single-column creature lookup sorted by sell value with Active Now filter."""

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
        self._detail_open = False
        self._show_all = False
        self._search_job: str | None = None

        self._build_ui()
        self.bind("<Destroy>", lambda e: cancel_debounced(self, "_search_job") if e.widget is self else None, add="+")
        self._refresh_list()

    def _build_ui(self) -> None:
        p = self.palette
        self._cat_row = tk.Frame(self, bg=p.window_bg, padx=8, pady=5)
        self._cat_row.pack(fill="x")
        self._cat_btns: dict[str, tk.Button] = {}
        for key, label in _CAT_LABELS.items():
            b = tk.Button(
                self._cat_row,
                text=label,
                command=lambda k=key: self._set_cat(k),
                bd=0,
                padx=9,
                pady=4,
                font=(p.font_family, 9, "bold"),
                cursor="hand2",
            )
            b.pack(side="left", padx=(0, 4))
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
            padx=8,
            pady=4,
            font=(p.font_family, 9, "bold"),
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
            font=(p.font_family, 10),
        )
        self._search_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))
        self._search_var.trace_add("write", self._on_search_changed)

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
            font=(p.font_family, 9, "bold"),
        )
        self._active_chk.pack(side="right")

        self._filter_row = tk.Frame(self, bg=p.window_bg, padx=8, pady=2)
        self._filter_row.pack(fill="x")
        self._lbl_weather = tk.Label(self._filter_row, text="Thời tiết:", bg=p.window_bg, fg=p.muted, font=(p.font_family, 9))
        self._lbl_weather.pack(side="left")
        weas = self.engine.list_weathers()
        self._weather_menu = tk.OptionMenu(
            self._filter_row, self._weather_var, *weas, command=lambda _v: self._refresh_list()
        )
        style_option_menu(self._weather_menu, p, font_size=9, width=12)
        self._weather_menu.pack(side="left", padx=(3, 10))

        self._lbl_zone = tk.Label(self._filter_row, text="Khu:", bg=p.window_bg, fg=p.muted, font=(p.font_family, 9))
        self._lbl_zone.pack(side="left")
        zones = self.engine.list_zones()
        self._zone_menu = tk.OptionMenu(
            self._filter_row, self._zone_var, *zones, command=lambda _v: self._refresh_list()
        )
        style_option_menu(self._zone_menu, p, font_size=9, width=7)
        self._zone_menu.pack(side="left", padx=3)

        self._wrap = tk.Frame(self, bg=p.window_bg)
        self._wrap.pack(fill="both", expand=True, padx=8, pady=(4, 6))
        self._canvas = tk.Canvas(self._wrap, bg=p.window_bg, highlightthickness=0, bd=0)
        sb = tk.Scrollbar(self._wrap, orient="vertical", command=self._canvas.yview)
        self._body = tk.Frame(self._canvas, bg=p.window_bg)
        self._body.bind("<Configure>", lambda _e: self._canvas.configure(scrollregion=self._canvas.bbox("all")))
        self._body_win = self._canvas.create_window((0, 0), window=self._body, anchor="nw")
        self._canvas.bind("<Configure>", lambda e: self._canvas.itemconfigure(self._body_win, width=e.width))
        self._canvas.configure(yscrollcommand=sb.set)
        self._canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        bind_canvas_mousewheel(self._canvas)

    def _on_search_changed(self, *_args: Any) -> None:
        self._detail_open = False
        self._show_all = False
        schedule_debounced(self, "_search_job", 150, self._refresh_list)

    def _set_cat(self, cat: str) -> None:
        self._cat = cat
        self._detail_open = False
        self._show_all = False
        self._refresh_list()

    def select_creature_from_external(self, entity_id: int) -> None:
        if self.engine.get_creature(entity_id) is None:
            return
        self._selected_id = entity_id
        self._detail_open = True
        self._render_detail()

    def _open_creature(self, entity_id: int) -> None:
        self._selected_id = entity_id
        self._detail_open = True
        self._render_detail()

    def _back_to_list(self) -> None:
        self._detail_open = False
        self._refresh_list()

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
        if self._detail_open and self._selected_id is not None:
            self._render_detail()
            return

        if self._visible and self._selected_id not in {c.entity_id for c in self._visible}:
            self._selected_id = self._visible[0].entity_id
        elif not self._visible:
            self._selected_id = None

        for ch in self._body.winfo_children():
            ch.destroy()

        if not self._visible:
            tk.Label(
                self._body,
                text="Không có sinh vật khớp bộ lọc hiện tại.",
                bg=p.window_bg, fg=p.muted, font=(p.font_family, 10), pady=12,
            ).pack(anchor="w")
            return

        query = self._search_var.get().strip()
        cap = len(self._visible) if self._show_all else (10 if query else 5)
        shown = self._visible[:cap]
        hint = (
            f"Tìm thấy {len(self._visible)} sinh vật:"
            if query
            else f"Top giá cao đang ra ({len(shown)}/{len(self._visible)}) · gõ tên để tìm trong 317 loài"
        )
        tk.Label(
            self._body, text=hint, bg=p.window_bg, fg=p.muted,
            font=(p.font_family, 9), anchor="w", wraplength=410,
        ).pack(fill="x", pady=(0, 5))

        for cr in shown:
            card = tk.Frame(
                self._body, bg=p.surface, padx=10, pady=7,
                highlightbackground=rarity_color(cr.rarity, is_dark=p.is_dark) if cr.rarity in ("q-gold", "q-purple") else p.border,
                highlightthickness=1, cursor="hand2",
            )
            card.pack(fill="x", pady=(0, 5))
            photo = self.icons.get(cr.icon_path, 34)
            if photo is not None:
                ic = tk.Label(card, image=photo, bg=p.surface, bd=0, cursor="hand2")
                ic.pack(side="left", padx=(0, 10))
                ic.bind("<Button-1>", lambda _e, cid=cr.entity_id: self._open_creature(cid))
            info = tk.Frame(card, bg=p.surface, cursor="hand2")
            info.pack(side="left", fill="x", expand=True)
            name_fg = rarity_color(cr.rarity, is_dark=p.is_dark) if cr.rarity in ("q-gold", "q-purple") else p.fg
            name_lbl = tk.Label(
                info, text=cr.name_vi, bg=p.surface, fg=name_fg,
                font=(p.font_family, 10, "bold"), anchor="w", wraplength=275, justify="left", cursor="hand2",
            )
            name_lbl.pack(fill="x")
            price = f"{int(cr.sell_value)} Xu" if cr.sell_value is not None else "—"
            sub_lbl = tk.Label(
                info, text=f"💰 {price} · {cr.habitat}", bg=p.surface, fg=p.muted,
                font=(p.font_family, 9), anchor="w", wraplength=275, justify="left", cursor="hand2",
            )
            sub_lbl.pack(fill="x")
            arrow = tk.Label(card, text="Xem →", bg=p.surface, fg=p.accent, font=(p.font_family, 9, "bold"), cursor="hand2")
            arrow.pack(side="right", padx=(4, 0))
            for w in (card, info, name_lbl, sub_lbl, arrow):
                w.bind("<Button-1>", lambda _e, cid=cr.entity_id: self._open_creature(cid))

        if len(self._visible) > len(shown):
            tk.Button(
                self._body,
                text=f"▾ Xem thêm ({len(self._visible) - len(shown)} sinh vật)",
                command=self._expand_all,
                bg=p.surface_alt, fg=p.fg, bd=0, padx=10, pady=6,
                font=(p.font_family, 9, "bold"), cursor="hand2",
            ).pack(fill="x", pady=(2, 4))

    def _expand_all(self) -> None:
        self._show_all = True
        self._refresh_list()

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
        for ch in self._body.winfo_children():
            ch.destroy()
        cr = self.engine.get_creature(self._selected_id) if self._selected_id is not None else None
        if cr is None:
            self._detail_open = False
            self._refresh_list()
            return

        tk.Button(
            self._body, text="← Quay lại danh sách", command=self._back_to_list,
            bg=p.surface_alt, fg=p.fg, bd=0, padx=10, pady=5,
            font=(p.font_family, 9, "bold"), anchor="w", cursor="hand2",
        ).pack(fill="x", pady=(0, 6))

        box = tk.Frame(self._body, bg=p.surface, padx=12, pady=10, highlightbackground=p.border, highlightthickness=1)
        box.pack(fill="x", pady=(0, 6))

        hdr = tk.Frame(box, bg=p.surface)
        hdr.pack(fill="x")
        photo = self.icons.get(cr.icon_path, 48)
        if photo is not None:
            tk.Label(hdr, image=photo, bg=p.surface, bd=0).pack(side="left", padx=(0, 10))
        tb = tk.Frame(hdr, bg=p.surface)
        tb.pack(side="left", fill="x", expand=True)
        name_fg = rarity_color(cr.rarity, is_dark=p.is_dark) if cr.rarity in ("q-gold", "q-purple") else p.fg
        tk.Label(
            tb, text=cr.name_vi, bg=p.surface, fg=name_fg,
            font=(p.font_family, 11, "bold"), anchor="w", wraplength=320, justify="left",
        ).pack(fill="x")
        if cr.name_en:
            tk.Label(
                tb, text=cr.name_en, bg=p.surface, fg=p.muted,
                font=(p.font_family, 9), anchor="w", wraplength=320, justify="left",
            ).pack(fill="x")

        tk.Frame(box, bg=p.border, height=1).pack(fill="x", pady=8)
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
                box, text=line, bg=p.surface, fg=p.fg,
                font=(p.font_family, 10), anchor="w", wraplength=390, justify="left",
            ).pack(fill="x", pady=3)

        tk.Button(
            self._body,
            text="📌 Ghim mục tiêu lên game (F9)",
            command=lambda: self._on_pin(self.get_pin_payload()),
            bg=p.accent, fg=p.accent_fg, bd=0, padx=10, pady=7,
            font=(p.font_family, 10, "bold"), cursor="hand2",
        ).pack(fill="x", pady=(2, 4))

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
        style_option_menu(self._weather_menu, palette, font_size=9, width=12)
        self._lbl_zone.configure(bg=palette.window_bg, fg=palette.muted)
        style_option_menu(self._zone_menu, palette, font_size=9, width=7)
        self._wrap.configure(bg=palette.window_bg)
        self._canvas.configure(bg=palette.window_bg)
        self._body.configure(bg=palette.window_bg)
        self._refresh_list()
