# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tab 1: Flower Breeding Planner (Reverse Lookup + Forward Sandbox & Screen Scan)."""

from __future__ import annotations

import tkinter as tk
from typing import Any, Callable

from ..flower_engine import FlowerBreedingEngine
from ..models import BreedingPathNode, FlowerLayoutPlan, FlowerVariant, GridScanResult
from .window import (
    GuidePalette,
    IconLoader,
    bind_canvas_mousewheel,
    cancel_debounced,
    color_badge_hex,
    rarity_color,
    readable_fg,
    safe_int_var,
    schedule_debounced,
    style_option_menu,
)


class FlowerGuideView(tk.Frame):
    """Interactive flower breeding guide and 3×3 / 4×4 prediction sandbox."""

    def __init__(
        self,
        parent: tk.Misc,
        engine: FlowerBreedingEngine,
        icon_loader: IconLoader,
        palette: GuidePalette,
        *,
        on_pin_payload: Callable[[dict[str, Any]], None],
        on_request_grid_scan: Callable[[str, int, int], None],
        on_request_ocr_scan: Callable[[], None],
    ) -> None:
        super().__init__(parent, bg=palette.window_bg, bd=0, highlightthickness=0)
        self.engine = engine
        self.icons = icon_loader
        self.palette = palette
        self._on_pin = on_pin_payload
        self._on_grid_scan = on_request_grid_scan
        self._on_ocr_scan = on_request_ocr_scan

        self._species_list = engine.list_species()
        self._species_name_to_key = {name: key for key, name in self._species_list}
        default_sp = self._species_list[0][0] if self._species_list else "mooncycle-rose"
        for k, _n in self._species_list:
            if k == "mooncycle-rose":
                default_sp = k
                break

        self._mode = "reverse"  # "reverse" | "sandbox" | "dye"
        self._species_key = default_sp
        self._species_var = tk.StringVar(value=engine.repo.species_names_vi.get(default_sp, ""))
        self._search_var = tk.StringVar(value="")
        self._selected_flower_id: int | None = None
        self._current_plan: FlowerLayoutPlan | None = None
        self._detail_open = False
        self._show_all_flowers = False
        self._show_advanced = False
        self._search_job: str | None = None

        # Hair dye mixer state
        dye_colors = engine.list_hair_dye_colors()
        fl_colors = engine.list_hair_dye_flower_colors()
        self._target_dye_var = tk.StringVar(value=dye_colors[0][0] if dye_colors else "Trắng")
        self._dye_fl_a_var = tk.StringVar(value=fl_colors[0] if fl_colors else "Đỏ")
        self._dye_fl_b_var = tk.StringVar(value=fl_colors[1] if len(fl_colors) > 1 else "Xanh Cổ Vịt")

        # Sandbox state
        self._grid_size = 3
        self._grid_state: list[list[int | None]] = [[None] * 3 for _ in range(3)]
        self._uncertain_cells: set[tuple[int, int]] = set()
        self._brush_flower_id: int | None = None
        self._waters_var = tk.IntVar(value=4)
        self._last_scan_notes: tuple[str, ...] = ()

        self._build_shell()
        self.bind("<Destroy>", lambda e: cancel_debounced(self, "_search_job") if e.widget is self else None, add="+")
        self._select_default_target()
        self._render_mode()

    def _build_shell(self) -> None:
        p = self.palette
        # Mode switcher row
        self._top_bar = tk.Frame(self, bg=p.window_bg, pady=4, padx=8)
        self._top_bar.pack(fill="x")

        self._btn_rev = tk.Button(
            self._top_bar,
            text="🎯 Cách trồng",
            command=lambda: self._switch_mode("reverse"),
            bd=0,
            padx=9,
            pady=4,
            font=(p.font_family, 9, "bold"),
            cursor="hand2",
        )
        self._btn_rev.pack(side="left", padx=(0, 4))

        self._btn_sbx = tk.Button(
            self._top_bar,
            text="🧪 Sa bàn",
            command=lambda: self._switch_mode("sandbox"),
            bd=0,
            padx=9,
            pady=4,
            font=(p.font_family, 9, "bold"),
            cursor="hand2",
        )
        self._btn_sbx.pack(side="left", padx=(0, 4))

        self._btn_dye = tk.Button(
            self._top_bar,
            text="🎨 Nhuộm Tóc",
            command=lambda: self._switch_mode("dye"),
            bd=0,
            padx=9,
            pady=4,
            font=(p.font_family, 9, "bold"),
            cursor="hand2",
        )
        self._btn_dye.pack(side="left")

        self._btn_ocr = tk.Button(
            self._top_bar,
            text="📷 Quét",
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

        # Species & quick search bar
        self._filter_row = tk.Frame(self, bg=p.window_bg, padx=8, pady=3)
        self._filter_row.pack(fill="x")
        self._sp_opt: tk.OptionMenu | None = None
        if self._species_list:
            self._sp_opt = tk.OptionMenu(
                self._filter_row,
                self._species_var,
                *(name for _k, name in self._species_list),
                command=self._on_species_change,
            )
            style_option_menu(self._sp_opt, p, font_size=9, bold=True, width=14)
            self._sp_opt.pack(side="left", padx=(0, 6))

        self._search_entry = tk.Entry(
            self._filter_row,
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
        self._search_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self._search_var.trace_add("write", self._on_search_changed)

        # Scrollable content area
        self._wrap = tk.Frame(self, bg=p.window_bg)
        self._wrap.pack(fill="both", expand=True, padx=8, pady=(4, 6))
        self._canvas = tk.Canvas(self._wrap, bg=p.window_bg, highlightthickness=0, bd=0)
        sb = tk.Scrollbar(self._wrap, orient="vertical", command=self._canvas.yview)
        self._body = tk.Frame(self._canvas, bg=p.window_bg)
        self._body.bind(
            "<Configure>",
            lambda _e: self._canvas.configure(scrollregion=self._canvas.bbox("all")),
        )
        self._body_win = self._canvas.create_window((0, 0), window=self._body, anchor="nw")
        self._canvas.bind(
            "<Configure>",
            lambda e: self._canvas.itemconfigure(self._body_win, width=e.width),
        )
        self._canvas.configure(yscrollcommand=sb.set)
        self._canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        bind_canvas_mousewheel(self._canvas)

    def _on_search_changed(self, *_args: Any) -> None:
        self._detail_open = False
        self._show_all_flowers = False
        schedule_debounced(self, "_search_job", 150, self._render_mode)

    def _select_default_target(self) -> None:
        flowers = self.engine.list_species_flowers(self._species_key)
        if not flowers:
            self._selected_flower_id = None
            self._current_plan = None
            return
        # Prefer a bred flower so Pin works immediately even before opening detail.
        bred = [f for f in flowers if f.rarity_code != "base"]
        self._selected_flower_id = (bred[0] if bred else flowers[0]).entity_id
        self._current_plan = self.engine.build_breeding_plan(self._selected_flower_id)
        self._brush_flower_id = flowers[0].entity_id

    def _on_species_change(self, display_name: str) -> None:
        key = self._species_name_to_key.get(display_name)
        if not key:
            return
        self._species_key = key
        self._grid_state = [[None] * self._grid_size for _ in range(self._grid_size)]
        self._uncertain_cells.clear()
        self._last_scan_notes = ()
        self._detail_open = False
        self._show_all_flowers = False
        self._show_advanced = False
        self._select_default_target()
        self._render_mode()

    def _switch_mode(self, mode: str) -> None:
        self._mode = mode
        self._render_mode()

    def select_flower_from_external(self, flower_id: int) -> None:
        fl = self.engine.get_flower(flower_id)
        if fl is None:
            return
        self._species_key = fl.species_key
        self._species_var.set(fl.species_name_vi)
        self._selected_flower_id = fl.entity_id
        self._brush_flower_id = fl.entity_id
        self._current_plan = self.engine.build_breeding_plan(fl.entity_id)
        self._detail_open = True
        self._show_advanced = False
        self._mode = "reverse"
        self._render_mode()

    def apply_scan_result(self, result: GridScanResult) -> None:
        """Load scanned flower matrix onto the interactive sandbox and predict offspring."""
        self._species_key = result.species_key
        sp_name = self.engine.repo.species_names_vi.get(result.species_key, "")
        if sp_name:
            self._species_var.set(sp_name)
        self._grid_size = 4 if result.rows == 4 else 3
        self._grid_state = [[None] * self._grid_size for _ in range(self._grid_size)]
        self._uncertain_cells.clear()
        for r in range(min(self._grid_size, result.rows)):
            for c in range(min(self._grid_size, result.cols)):
                cell = result.cells[r][c]
                self._grid_state[r][c] = cell.flower_id
                if cell.uncertain:
                    self._uncertain_cells.add((r, c))
        self._last_scan_notes = result.warnings
        self._mode = "sandbox"
        self._render_mode()

    def get_pin_payload(self) -> dict[str, Any]:
        p = self.palette
        if self._mode == "dye":
            mix = self.engine.mix_flower_colors_for_dye(self._dye_fl_a_var.get(), self._dye_fl_b_var.get())
            if mix is not None:
                return {
                    "title": f"🎨 Nhuộm tóc: {mix.dye_color_vi}",
                    "subtitle": "Tiệm Tóc Ma Thuật (Nimue)",
                    "lines": (f"• {mix.flower_color_a_vi} + {mix.flower_color_b_vi}", f"• 6 sắc độ: {', '.join(mix.shades[:3])}..."),
                }
        if self._mode == "reverse" and self._current_plan is not None:
            plan = self._current_plan
            grid_data = []
            for row in plan.grid:
                out_row = []
                for tok in row:
                    if tok and tok in plan.legend:
                        fl = plan.legend[tok]
                        out_row.append((tok, color_badge_hex(fl.color_label_vi), "#1f1914"))
                    else:
                        out_row.append(("·", p.empty_tile, p.muted))
                grid_data.append(out_row)
            lines = [f"{k} = {v.name_vi}" for k, v in plan.legend.items()]
            lines.append("💧 Tưới đủ mỗi ngày lúc 06:00")
            if plan.warnings:
                lines.append(plan.warnings[0][:56])
            return {
                "title": f"🌸 {plan.target.name_vi}",
                "subtitle": plan.layout_title_vi,
                "grid": grid_data,
                "lines": tuple(lines),
            }
        # Sandbox pin payload
        sim = self.engine.simulate_grid(
            self._species_key, self._grid_state, friend_waters=safe_int_var(self._waters_var, 4, 0, 4)
        )
        grid_data = []
        for r in range(self._grid_size):
            out_row = []
            for c in range(self._grid_size):
                fid = self._grid_state[r][c]
                if fid is not None and (fl := self.engine.get_flower(fid)):
                    lbl = fl.color_label_vi[:2].upper()
                    out_row.append((lbl, color_badge_hex(fl.color_label_vi), "#1f1914"))
                else:
                    pred = next((ep for ep in sim.empty_predictions if ep.row == r and ep.col == c), None)
                    tok = "★" if (pred and any(not ch.is_clone for ch in pred.chances)) else "·"
                    out_row.append((tok, p.empty_tile, p.accent if tok == "★" else p.muted))
            grid_data.append(out_row)
        new_lines = [
            f"★ {ch.flower_name_vi}: ~{ch.probability*100:.1f}%"
            for ch in sim.aggregate_chances
            if not ch.is_clone
        ][:4]
        if not new_lines:
            new_lines = ["Chưa có cặp tạo màu mới."]
        return {
            "title": f"🧪 Sa bàn {self.engine.repo.species_names_vi.get(self._species_key, '')}",
            "subtitle": f"{sim.active_pair_count} cặp · {sim.friend_waters}/4 bạn tưới",
            "grid": grid_data,
            "lines": tuple(new_lines),
        }

    def _clear_body(self) -> None:
        for child in self._body.winfo_children():
            child.destroy()

    def _render_mode(self) -> None:
        p = self.palette
        self._btn_rev.configure(
            bg=p.accent if self._mode == "reverse" else p.surface_alt,
            fg=p.accent_fg if self._mode == "reverse" else p.fg,
        )
        self._btn_sbx.configure(
            bg=p.accent if self._mode == "sandbox" else p.surface_alt,
            fg=p.accent_fg if self._mode == "sandbox" else p.fg,
        )
        self._btn_dye.configure(
            bg=p.accent if self._mode == "dye" else p.surface_alt,
            fg=p.accent_fg if self._mode == "dye" else p.fg,
        )
        self._clear_body()
        if self._mode == "reverse":
            self._render_reverse_mode()
        elif self._mode == "dye":
            self._render_hair_dye_mode()
        else:
            self._render_sandbox_mode()

    def _render_hair_dye_mode(self) -> None:
        p = self.palette
        dye_colors = self.engine.list_hair_dye_colors()
        fl_colors = self.engine.list_hair_dye_flower_colors()

        # Forward mixer: pick 2 flower colors -> hair dye + 6 shades
        mcard = tk.Frame(self._body, bg=p.surface, padx=10, pady=8, highlightbackground=p.border, highlightthickness=1)
        mcard.pack(fill="x", pady=(0, 6))
        tk.Label(
            mcard, text="Phối 2 màu hoa → Màu tóc (45 công thức Gameta)",
            bg=p.surface, fg=p.accent, font=(p.font_family, 8, "bold"), anchor="w",
        ).pack(fill="x", pady=(0, 4))

        mrow = tk.Frame(mcard, bg=p.surface)
        mrow.pack(fill="x", pady=(0, 6))
        ma = tk.OptionMenu(mrow, self._dye_fl_a_var, *fl_colors, command=lambda _v: self._render_mode())
        style_option_menu(ma, p, font_size=8)
        ma.pack(side="left")
        tk.Label(mrow, text="  +  ", bg=p.surface, fg=p.accent, font=(p.font_family, 9, "bold")).pack(side="left")
        mb = tk.OptionMenu(mrow, self._dye_fl_b_var, *fl_colors, command=lambda _v: self._render_mode())
        style_option_menu(mb, p, font_size=8)
        mb.pack(side="left")

        mix = self.engine.mix_flower_colors_for_dye(self._dye_fl_a_var.get(), self._dye_fl_b_var.get())
        if mix is not None:
            tk.Label(
                mcard, text=f"= Tóc {mix.dye_color_vi} (chọn 1 trong 6 sắc độ ở Tiệm Tóc Ma Thuật)",
                bg=p.surface, fg=p.fg, font=(p.font_family, 9, "bold"), anchor="w", wraplength=375, justify="left",
            ).pack(fill="x", pady=(0, 4))
            sw = tk.Frame(mcard, bg=p.surface)
            sw.pack(fill="x", pady=(0, 4))
            for sh in mix.shades:
                box = tk.Frame(sw, bg=sh, width=42, height=24, highlightbackground=p.border, highlightthickness=1)
                box.pack(side="left", padx=2)
                box.pack_propagate(False)
        else:
            tk.Label(
                mcard, text="Hãy chọn 2 màu hoa khác nhau (chỉ tổ hợp 2 màu khác nhau mới hiện bảng chuẩn).",
                bg=p.warn_bg, fg=p.warn_fg, font=(p.font_family, 8), padx=5, pady=3, anchor="w", wraplength=375,
            ).pack(fill="x")

        # Reverse lookup: target hair color -> all flower combos
        rcard = tk.Frame(self._body, bg=p.surface, padx=10, pady=8, highlightbackground=p.border, highlightthickness=1)
        rcard.pack(fill="x", pady=(0, 6))
        tk.Label(
            rcard, text="Chọn màu tóc đích → Mọi cặp hoa phối ra:",
            bg=p.surface, fg=p.accent, font=(p.font_family, 8, "bold"), anchor="w",
        ).pack(fill="x", pady=(0, 4))
        cgrid = tk.Frame(rcard, bg=p.surface)
        cgrid.pack(fill="x", pady=(0, 6))
        for idx, (dname, dhex, _shades) in enumerate(dye_colors):
            active = dname == self._target_dye_var.get()
            btn_bg = p.surface_alt if active else p.surface
            tk.Button(
                cgrid, text=f"● {dname}",
                command=lambda n=dname: (self._target_dye_var.set(n), self._render_mode()),
                bg=btn_bg,
                fg=readable_fg(dhex, btn_bg, p.fg),
                highlightbackground=p.accent if active else p.border,
                highlightthickness=2 if active else 1,
                bd=0, padx=6, pady=3, font=(p.font_family, 9, "bold" if active else "normal"), cursor="hand2",
            ).grid(row=idx // 4, column=idx % 4, sticky="ew", padx=2, pady=2)
            cgrid.grid_columnconfigure(idx % 4, weight=1)

        recipes = self.engine.find_dyes_by_target(self._target_dye_var.get())
        if recipes and recipes[0].shades:
            sw2 = tk.Frame(rcard, bg=p.surface)
            sw2.pack(fill="x", pady=(0, 4))
            for sh in recipes[0].shades:
                box = tk.Frame(sw2, bg=sh, width=38, height=18, highlightbackground=p.border, highlightthickness=1)
                box.pack(side="left", padx=2)
                box.pack_propagate(False)
        for rec in recipes:
            tk.Label(
                rcard, text=f"• Hoa {rec.flower_color_a_vi}  +  Hoa {rec.flower_color_b_vi}  →  {rec.dye_color_vi}",
                bg=p.surface, fg=p.fg, font=(p.font_family, 8), anchor="w",
            ).pack(fill="x", pady=1)

        tk.Button(
            self._body,
            text="📌 Ghim công thức nhuộm lên game (F9)",
            command=lambda: self._on_pin(self.get_pin_payload()),
            bg=p.accent, fg=p.accent_fg, bd=0, padx=10, pady=5,
            font=(p.font_family, 8, "bold"), cursor="hand2",
        ).pack(fill="x", pady=(2, 0))

    def _render_reverse_mode(self) -> None:
        p = self.palette
        query = self._search_var.get().strip()
        flowers = self.engine.list_species_flowers(self._species_key, query)
        if not flowers:
            tk.Label(
                self._body,
                text="Không tìm thấy hoa khớp từ khóa.",
                bg=p.window_bg,
                fg=p.muted,
                font=(p.font_family, 10),
                pady=12,
            ).pack(anchor="w")
            return
        if self._selected_flower_id not in {f.entity_id for f in flowers}:
            self._selected_flower_id = flowers[0].entity_id
            self._current_plan = self.engine.build_breeding_plan(self._selected_flower_id)

        # Progressive Disclosure: compact top 5 cards when search is empty & no detail open
        if not self._detail_open:
            ranked = list(flowers)
            if not query:
                ranked.sort(key=lambda f: (0 if f.rarity_code != "base" else 1, f.name_vi))
            cap = len(ranked) if self._show_all_flowers else (10 if query else 5)
            shown = ranked[:cap]
            hint = (
                f"Tìm thấy {len(ranked)} màu hoa:"
                if query
                else f"Màu tiêu biểu ({len(shown)}/{len(ranked)}) · bấm chọn hoặc gõ tìm để xem sơ đồ"
            )
            tk.Label(
                self._body, text=hint, bg=p.window_bg, fg=p.muted,
                font=(p.font_family, 9), anchor="w", wraplength=410,
            ).pack(fill="x", pady=(0, 5))

            for fl in shown:
                rar_c = rarity_color(fl.rarity_code, is_dark=p.is_dark)
                row = tk.Frame(
                    self._body, bg=p.surface, padx=10, pady=7,
                    highlightbackground=rar_c if fl.rarity_code != "base" else p.border,
                    highlightthickness=1, cursor="hand2",
                )
                row.pack(fill="x", pady=(0, 5))
                photo = self.icons.get(fl.icon_path, 34)
                if photo is not None:
                    ic = tk.Label(row, image=photo, bg=p.surface, bd=0, cursor="hand2")
                    ic.pack(side="left", padx=(0, 10))
                    ic.bind("<Button-1>", lambda _e, fid=fl.entity_id: self._pick_flower(fid))
                info = tk.Frame(row, bg=p.surface, cursor="hand2")
                info.pack(side="left", fill="x", expand=True)
                nm = tk.Label(
                    info, text=fl.name_vi, bg=p.surface, fg=p.fg,
                    font=(p.font_family, 10, "bold"), anchor="w", cursor="hand2",
                )
                nm.pack(fill="x")
                sub = tk.Label(
                    info, text=f"{fl.color_label_vi or 'Hoa'} · {fl.quality_label}",
                    bg=p.surface, fg=rar_c, font=(p.font_family, 9), anchor="w", cursor="hand2",
                )
                sub.pack(fill="x")
                arr = tk.Label(row, text="Sơ đồ →", bg=p.surface, fg=p.accent, font=(p.font_family, 9, "bold"), cursor="hand2")
                arr.pack(side="right", padx=(4, 0))
                for w in (row, info, nm, sub, arr):
                    w.bind("<Button-1>", lambda _e, fid=fl.entity_id: self._pick_flower(fid))

            if len(ranked) > len(shown):
                tk.Button(
                    self._body,
                    text=f"▾ Xem tất cả ({len(ranked)} màu hoa)",
                    command=self._expand_all_flowers,
                    bg=p.surface_alt, fg=p.fg, bd=0, padx=10, pady=6,
                    font=(p.font_family, 9, "bold"), cursor="hand2",
                ).pack(fill="x", pady=(2, 4))
            return

        plan = self.engine.build_breeding_plan(self._selected_flower_id)
        self._current_plan = plan
        if plan is None:
            return

        tk.Button(
            self._body, text="← Danh sách gọn", command=self._back_to_flower_list,
            bg=p.surface_alt, fg=p.fg, bd=0, padx=10, pady=5,
            font=(p.font_family, 9, "bold"), anchor="w", cursor="hand2",
        ).pack(fill="x", pady=(0, 6))

        # Recipe & breeding layout card
        card = tk.Frame(self._body, bg=p.surface, padx=12, pady=10, highlightbackground=p.border, highlightthickness=1)
        card.pack(fill="x", pady=(0, 6))

        hdr = tk.Frame(card, bg=p.surface)
        hdr.pack(fill="x")
        big_icon = self.icons.get(plan.target.icon_path, 44)
        if big_icon is not None:
            tk.Label(hdr, image=big_icon, bg=p.surface, bd=0).pack(side="left", padx=(0, 10))
        hinfo = tk.Frame(hdr, bg=p.surface)
        hinfo.pack(side="left", fill="x", expand=True)
        tk.Label(
            hinfo,
            text=plan.target.name_vi,
            bg=p.surface,
            fg=p.fg,
            font=(p.font_family, 11, "bold"),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            hinfo,
            text=f"{plan.target.quality_label}  ·  {plan.layout_title_vi}",
            bg=p.surface,
            fg=rarity_color(plan.target.rarity_code, is_dark=p.is_dark),
            font=(p.font_family, 9),
            anchor="w",
            wraplength=310,
            justify="left",
        ).pack(fill="x")

        # Direct recipe headline (concise)
        tk.Frame(card, bg=p.border, height=1).pack(fill="x", pady=8)
        if plan.primary_rule is not None:
            r_txt = (
                f"Công thức: {plan.primary_rule.parent_a_name_vi} + {plan.primary_rule.parent_b_name_vi}"
            )
        else:
            r_txt = "Hoa cơ bản — trồng trực tiếp hoặc mua hạt giống."
        tk.Label(
            card, text=r_txt, bg=p.surface, fg=p.fg,
            font=(p.font_family, 10, "bold"), anchor="w", wraplength=390, justify="left",
        ).pack(fill="x", pady=(0, 6))

        # Visual 4×4 planting diagram
        grid_row = tk.Frame(card, bg=p.surface)
        grid_row.pack(fill="x")

        cell = 36
        cv = tk.Canvas(
            grid_row, width=4 * cell + 4, height=4 * cell + 4, bg=p.surface, highlightthickness=0, bd=0
        )
        cv.pack(side="left", padx=(0, 12))
        for r in range(4):
            for c in range(4):
                tok = plan.grid[r][c]
                x0, y0 = c * cell + 2, r * cell + 2
                if tok and tok in plan.legend:
                    fl = plan.legend[tok]
                    fill = color_badge_hex(fl.color_label_vi)
                    cv.create_rectangle(x0, y0, x0 + cell - 2, y0 + cell - 2, fill=fill, outline=p.accent, width=1)
                    cv.create_text(
                        x0 + (cell - 2) / 2, y0 + (cell - 2) / 2,
                        text=tok, fill="#1f1914", font=(p.font_family, 10, "bold"),
                    )
                else:
                    cv.create_rectangle(
                        x0, y0, x0 + cell - 2, y0 + cell - 2, fill=p.empty_tile, outline=p.border, width=1
                    )
                    cv.create_text(
                        x0 + (cell - 2) / 2, y0 + (cell - 2) / 2,
                        text="·", fill=p.muted, font=(p.font_family, 10),
                    )

        leg_box = tk.Frame(grid_row, bg=p.surface)
        leg_box.pack(side="left", fill="both", expand=True)
        for tok, fl in plan.legend.items():
            tk.Label(
                leg_box,
                text=f"[{tok}] {fl.name_vi}",
                bg=p.surface,
                fg=p.fg,
                font=(p.font_family, 9, "bold"),
                anchor="w",
                wraplength=200,
                justify="left",
            ).pack(fill="x", pady=2)
        tk.Label(
            leg_box,
            text="[·] Ô trống chờ hoa con\n💧 Tưới mỗi ngày lúc 06:00",
            bg=p.surface,
            fg=p.muted,
            font=(p.font_family, 9),
            anchor="w",
            justify="left",
        ).pack(fill="x", pady=(6, 0))

        # Collapsible advanced details (ancestry tree, warnings, downstream, hair dyes)
        adv_label = "▾ Ẩn chi tiết nâng cao" if self._show_advanced else "▸ Xem chi tiết nâng cao (gia phả / lai tiếp / nhuộm tóc)"
        tk.Button(
            card, text=adv_label, command=self._toggle_advanced,
            bg=p.surface_alt, fg=p.accent, bd=0, padx=8, pady=5,
            font=(p.font_family, 9, "bold"), anchor="w", cursor="hand2",
        ).pack(fill="x", pady=(10, 0))

        if self._show_advanced:
            lines: list[str] = []
            self._flatten_tree(plan.ancestry_tree, 0, lines)
            for line in lines[:7]:
                tk.Label(
                    card, text=line, bg=p.surface, fg=p.fg,
                    font=(p.font_family, 9), anchor="w", wraplength=390, justify="left",
                ).pack(fill="x", pady=1)
            for warn in plan.warnings:
                tk.Label(
                    card, text=warn, bg=p.warn_bg, fg=p.warn_fg,
                    font=(p.font_family, 9), padx=6, pady=4,
                    anchor="w", wraplength=385, justify="left",
                ).pack(fill="x", pady=(5, 0))
            if plan.downstream_rules:
                ds_text = "Lai tiếp ra: " + ", ".join(r.child_name_vi for r in plan.downstream_rules[:4])
                tk.Label(
                    card, text=ds_text, bg=p.ok_bg, fg=p.ok_fg,
                    font=(p.font_family, 9), padx=6, pady=4,
                    anchor="w", wraplength=385, justify="left",
                ).pack(fill="x", pady=(5, 0))
            if plan.hair_dyes:
                tk.Label(
                    card, text="Thuốc nhuộm tóc: " + ", ".join(plan.hair_dyes),
                    bg=p.surface, fg=p.muted, font=(p.font_family, 9),
                    anchor="w", wraplength=385,
                ).pack(fill="x", pady=(4, 0))

        # Action bar
        act = tk.Frame(self._body, bg=p.window_bg, pady=2)
        act.pack(fill="x")
        tk.Button(
            act,
            text="📌 Ghim sơ đồ (F9)",
            command=lambda: self._on_pin(self.get_pin_payload()),
            bg=p.accent, fg=p.accent_fg, bd=0, padx=12, pady=7,
            font=(p.font_family, 10, "bold"), cursor="hand2",
        ).pack(side="left", padx=(0, 6))
        tk.Button(
            act,
            text="📷 Quét luống hoa",
            command=lambda: self._on_grid_scan(self._species_key, self._grid_size, self._grid_size),
            bg=p.surface_alt, fg=p.fg, bd=0, padx=10, pady=7,
            font=(p.font_family, 9, "bold"), cursor="hand2",
        ).pack(side="left")

    def _expand_all_flowers(self) -> None:
        self._show_all_flowers = True
        self._render_mode()

    def _back_to_flower_list(self) -> None:
        self._detail_open = False
        self._render_mode()

    def _toggle_advanced(self) -> None:
        self._show_advanced = not self._show_advanced
        self._render_mode()

    def _flatten_tree(self, node: BreedingPathNode, depth: int, out: list[str]) -> None:
        indent = "  " * depth
        if node.rule is not None:
            if node.rule.is_self_cross:
                out.append(f"{indent}• {node.flower_name_vi} = {node.rule.parent_a_name_vi} + {node.rule.parent_a_name_vi}")
            else:
                out.append(f"{indent}• {node.flower_name_vi} = {node.rule.parent_a_name_vi} + {node.rule.parent_b_name_vi}")
            for pnode in node.parents:
                if not pnode.is_base:
                    self._flatten_tree(pnode, depth + 1, out)
        elif depth == 0:
            out.append(f"• {node.flower_name_vi} là hoa cơ bản (có thể trồng trực tiếp hoặc mua giống).")

    def _pick_flower(self, flower_id: int) -> None:
        self._selected_flower_id = flower_id
        self._detail_open = True
        self._show_advanced = False
        self._render_mode()

    def _render_sandbox_mode(self) -> None:
        p = self.palette
        flowers = self.engine.list_species_flowers(self._species_key)

        # Controls row
        ctrl = tk.Frame(self._body, bg=p.surface, padx=8, pady=6, highlightbackground=p.border, highlightthickness=1)
        ctrl.pack(fill="x", pady=(0, 6))
        tk.Label(ctrl, text="Kích thước:", bg=p.surface, fg=p.muted, font=(p.font_family, 8)).pack(side="left")
        for sz in (3, 4):
            tk.Button(
                ctrl,
                text=f"{sz}×{sz}",
                command=lambda s=sz: self._resize_grid(s),
                bg=p.accent if self._grid_size == sz else p.surface_alt,
                fg=p.accent_fg if self._grid_size == sz else p.fg,
                bd=0,
                padx=7,
                pady=2,
                font=(p.font_family, 8, "bold"),
                cursor="hand2",
            ).pack(side="left", padx=2)

        tk.Label(ctrl, text="  Bạn tưới:", bg=p.surface, fg=p.muted, font=(p.font_family, 8)).pack(side="left")
        tk.Spinbox(
            ctrl,
            from_=0,
            to=4,
            width=3,
            textvariable=self._waters_var,
            command=self._render_mode,
            bg=p.surface_alt,
            fg=p.fg,
            buttonbackground=p.surface_alt,
            relief="flat",
            font=(p.font_family, 8),
        ).pack(side="left", padx=2)

        tk.Button(
            ctrl,
            text="🧹 Xóa",
            command=self._clear_grid,
            bg=p.surface_alt,
            fg=p.fg,
            bd=0,
            padx=6,
            pady=2,
            font=(p.font_family, 8),
            cursor="hand2",
        ).pack(side="right")

        # Brush palette
        brush_box = tk.Frame(self._body, bg=p.surface, padx=6, pady=5)
        brush_box.pack(fill="x", pady=(0, 6))
        tk.Label(
            brush_box,
            text="Chọn cọ màu rồi bấm ô đất để xếp (hoặc bấm Quét màn hình):",
            bg=p.surface,
            fg=p.muted,
            font=(p.font_family, 8),
            anchor="w",
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 3))

        brushes: list[tuple[int | None, str, str]] = [(None, "Đất trống", p.empty_tile)]
        for fl in flowers:
            brushes.append((fl.entity_id, fl.color_label_vi or fl.name_vi, color_badge_hex(fl.color_label_vi)))
        for idx, (fid, label, hx) in enumerate(brushes):
            active = fid == self._brush_flower_id
            btn_bg = p.surface_alt if active else p.surface
            r_idx = 1 + idx // 3
            c_idx = idx % 3
            b = tk.Button(
                brush_box,
                text=f"● {label[:12]}",
                command=lambda x=fid: self._set_brush(x),
                bg=btn_bg,
                fg=readable_fg(hx, btn_bg, p.fg) if fid is not None else p.muted,
                activebackground=p.accent,
                highlightbackground=p.accent if active else p.border,
                highlightthickness=2 if active else 1,
                bd=0,
                padx=4,
                pady=2,
                font=(p.font_family, 8, "bold" if active else "normal"),
                cursor="hand2",
            )
            b.grid(row=r_idx, column=c_idx, sticky="ew", padx=2, pady=2)
            brush_box.grid_columnconfigure(c_idx, weight=1)

        # Interactive grid + prediction summary
        sim = self.engine.simulate_grid(
            self._species_key, self._grid_state, friend_waters=safe_int_var(self._waters_var, 4, 0, 4)
        )
        pred_map = {(ep.row, ep.col): ep for ep in sim.empty_predictions}

        grid_card = tk.Frame(self._body, bg=p.surface, padx=8, pady=8, highlightbackground=p.border, highlightthickness=1)
        grid_card.pack(fill="x", pady=(0, 6))

        cell_px = 42 if self._grid_size == 3 else 36
        g_frame = tk.Frame(grid_card, bg=p.surface)
        g_frame.pack(side="left", padx=(0, 10))
        for r in range(self._grid_size):
            for c in range(self._grid_size):
                fid = self._grid_state[r][c]
                uncertain = (r, c) in self._uncertain_cells
                if fid is not None and (fl := self.engine.get_flower(fid)):
                    bg_c = color_badge_hex(fl.color_label_vi)
                    txt = fl.color_label_vi[:3]
                    fg_c = "#1f1914"
                else:
                    pred = pred_map.get((r, c))
                    has_new = bool(pred and any(not ch.is_clone for ch in pred.chances))
                    bg_c = p.empty_tile
                    txt = "★" if has_new else "·"
                    fg_c = p.accent if has_new else p.muted
                tile = tk.Button(
                    g_frame,
                    text=txt,
                    command=lambda rr=r, cc=c: self._paint_cell(rr, cc),
                    bg=bg_c,
                    fg=fg_c,
                    bd=0,
                    width=4,
                    height=2,
                    highlightbackground="#f5c542" if uncertain else p.border,
                    highlightthickness=2 if uncertain else 1,
                    font=(p.font_family, 8, "bold"),
                    cursor="hand2",
                )
                tile.grid(row=r, column=c, padx=2, pady=2)

        res_box = tk.Frame(grid_card, bg=p.surface)
        res_box.pack(side="left", fill="both", expand=True)
        tk.Label(
            res_box,
            text=f"Dự báo hoa mọc ({sim.active_pair_count} cặp)",
            bg=p.surface,
            fg=p.accent,
            font=(p.font_family, 8, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 2))
        if not sim.aggregate_chances:
            tk.Label(
                res_box,
                text="Đặt ≥ 2 hoa cùng loài cạnh nhau để xem loại hoa có thể mọc.",
                bg=p.surface,
                fg=p.muted,
                font=(p.font_family, 8),
                wraplength=200,
                justify="left",
                anchor="w",
            ).pack(fill="x")
        else:
            for ch in sim.aggregate_chances[:6]:
                tag = "★" if not ch.is_clone else "↻"
                kind = "Mới" if not ch.is_clone else "Nhân bản"
                tk.Label(
                    res_box,
                    text=f"{tag} {ch.flower_name_vi} ({kind}): ~{ch.probability*100:.1f}%",
                    bg=p.surface,
                    fg=rarity_color(ch.rarity_code, is_dark=p.is_dark) if not ch.is_clone else p.muted,
                    font=(p.font_family, 8, "bold" if not ch.is_clone else "normal"),
                    wraplength=215,
                    justify="left",
                    anchor="w",
                ).pack(fill="x", pady=1)

        for note in (*self._last_scan_notes, *sim.warnings):
            tk.Label(
                self._body,
                text=note,
                bg=p.warn_bg,
                fg=p.warn_fg,
                font=(p.font_family, 8),
                padx=6,
                pady=3,
                anchor="w",
                wraplength=375,
                justify="left",
            ).pack(fill="x", pady=(0, 4))

        act = tk.Frame(self._body, bg=p.window_bg, pady=2)
        act.pack(fill="x")
        tk.Button(
            act,
            text="📷 Quét luống hoa trên màn hình (Ctrl+F8)",
            command=lambda: self._on_grid_scan(self._species_key, self._grid_size, self._grid_size),
            bg=p.accent,
            fg=p.accent_fg,
            bd=0,
            padx=10,
            pady=5,
            font=(p.font_family, 8, "bold"),
            cursor="hand2",
        ).pack(side="left", padx=(0, 6))
        tk.Button(
            act,
            text="📌 Ghim",
            command=lambda: self._on_pin(self.get_pin_payload()),
            bg=p.surface_alt,
            fg=p.fg,
            bd=0,
            padx=8,
            pady=5,
            font=(p.font_family, 8),
            cursor="hand2",
        ).pack(side="left")

    def _resize_grid(self, size: int) -> None:
        if size == self._grid_size:
            return
        self._grid_size = size
        self._grid_state = [[None] * size for _ in range(size)]
        self._uncertain_cells.clear()
        self._render_mode()

    def _clear_grid(self) -> None:
        self._grid_state = [[None] * self._grid_size for _ in range(self._grid_size)]
        self._uncertain_cells.clear()
        self._last_scan_notes = ()
        self._render_mode()

    def _set_brush(self, flower_id: int | None) -> None:
        self._brush_flower_id = flower_id
        self._render_mode()

    def _paint_cell(self, row: int, col: int) -> None:
        self._grid_state[row][col] = self._brush_flower_id
        self._uncertain_cells.discard((row, col))
        self._render_mode()

    def apply_theme(self, palette: GuidePalette) -> None:
        self.palette = palette
        self.configure(bg=palette.window_bg)
        self._top_bar.configure(bg=palette.window_bg)
        self._btn_ocr.configure(
            bg=palette.surface_alt,
            fg=palette.fg,
            activebackground=palette.accent,
            activeforeground=palette.accent_fg,
        )
        self._filter_row.configure(bg=palette.window_bg)
        if self._sp_opt is not None:
            style_option_menu(self._sp_opt, palette, font_size=9, bold=True, width=14)
        self._search_entry.configure(
            bg=palette.surface,
            fg=palette.fg,
            insertbackground=palette.fg,
            highlightbackground=palette.border,
            highlightcolor=palette.accent,
        )
        self._wrap.configure(bg=palette.window_bg)
        self._canvas.configure(bg=palette.window_bg)
        self._body.configure(bg=palette.window_bg)
        self._render_mode()
