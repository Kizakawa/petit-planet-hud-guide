# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tab 3: Special Crops / King Fruits, Forest Trees & Luca Fruits, and N-P-K Compost (9–11pt)."""

from __future__ import annotations

import tkinter as tk
from typing import Any, Callable

from ..crop_tree_engine import CropTreeGuideEngine
from .window import (
    GuidePalette,
    IconLoader,
    bind_canvas_mousewheel,
    cancel_debounced,
    safe_int_var,
    schedule_debounced,
    style_option_menu,
)


class CropTreeGuideView(tk.Frame):
    """Progressive-disclosure guide for King Fruits, Trees/Luca, and N-P-K compost."""

    def __init__(
        self,
        parent: tk.Misc,
        engine: CropTreeGuideEngine,
        icon_loader: IconLoader,
        palette: GuidePalette,
        *,
        on_pin_payload: Callable[[dict[str, Any]], None],
    ) -> None:
        super().__init__(parent, bg=palette.window_bg, bd=0, highlightthickness=0)
        self.engine = engine
        self.icons = icon_loader
        self.palette = palette
        self._on_pin = on_pin_payload

        self._subtab = "crops"  # "crops" | "trees" | "npk"
        self._families = engine.list_crop_families()
        self._fam_name_to_key = {f.name_vi: f.family_key for f in self._families}
        self._selected_fam_key = self._families[0].family_key if self._families else "ca-chua"
        self._fam_var = tk.StringVar(value=self._families[0].name_vi if self._families else "")
        self._level_var = tk.IntVar(value=6)
        self._pity_var = tk.IntVar(value=0)
        self._speed_fert_var = tk.BooleanVar(value=False)
        self._show_variants = False
        self._tree_search_var = tk.StringVar(value="")
        self._tree_search_job: str | None = None

        formations = engine.list_formations()
        self._active_formation_id = formations[3]["id"] if len(formations) > 3 else (formations[0]["id"] if formations else "")

        self._build_shell()
        self._tree_search_var.trace_add("write", self._on_tree_search_changed)
        self.bind("<Destroy>", lambda e: cancel_debounced(self, "_tree_search_job") if e.widget is self else None, add="+")
        self._render_subtab()

    def _on_tree_search_changed(self, *_args: Any) -> None:
        if self._subtab == "trees":
            schedule_debounced(self, "_tree_search_job", 150, self._render_subtab)

    def _build_shell(self) -> None:
        p = self.palette
        self._nav_bar = tk.Frame(self, bg=p.window_bg, padx=8, pady=5)
        self._nav_bar.pack(fill="x")
        self._nav_btns: dict[str, tk.Button] = {}
        for key, label in (("crops", "🌾 Quả Vương"), ("trees", "🌳 Cây & Luca"), ("npk", "🧪 Phân N-P-K")):
            b = tk.Button(
                self._nav_bar,
                text=label,
                command=lambda k=key: self._switch_subtab(k),
                bd=0,
                padx=10,
                pady=4,
                font=(p.font_family, 9, "bold"),
                cursor="hand2",
            )
            b.pack(side="left", padx=(0, 4))
            self._nav_btns[key] = b

        self._wrap = tk.Frame(self, bg=p.window_bg)
        self._wrap.pack(fill="both", expand=True, padx=8, pady=(2, 6))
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

    def _switch_subtab(self, key: str) -> None:
        self._subtab = key
        self._render_subtab()

    def select_crop_from_external(self, family_key: str) -> None:
        fam = self.engine.get_crop_family(family_key)
        if fam is None:
            return
        self._selected_fam_key = fam.family_key
        self._fam_var.set(fam.name_vi)
        self._subtab = "crops"
        self._render_subtab()

    def _get_active_formation(self) -> dict[str, Any]:
        formations = self.engine.list_formations()
        for fm in formations:
            if fm.get("id") == self._active_formation_id:
                return fm
        if formations:
            return formations[0]
        return {"id": "empty", "name_vi": "Chưa có đội hình", "grid": [[".", ".", "."], [".", ".", "."], [".", ".", "."]], "tip_vi": ""}

    def get_pin_payload(self) -> dict[str, Any]:
        p = self.palette
        fm = self._get_active_formation()
        fam = self.engine.get_crop_family(self._selected_fam_key)
        grid_data = []
        for row in fm["grid"]:
            out_row = []
            for tok in row:
                if tok == ".":
                    out_row.append(("·", p.empty_tile, p.muted))
                else:
                    leg = self.engine.formation_legend.get(tok, {"color": p.empty_tile})
                    out_row.append((tok, leg.get("color", p.empty_tile), "#1e1712"))
            grid_data.append(out_row)
        return {
            "title": f"🌾 {fam.name_vi if fam else 'Cây đặc biệt'}",
            "subtitle": str(fm.get("name_vi") or ""),
            "grid": grid_data,
            "lines": (
                str(fm.get("tip_vi") or "")[:90],
                "⚠ KHÔNG bón phân tăng tốc lên cây mẹ!",
            ),
        }

    def _render_subtab(self) -> None:
        p = self.palette
        for k, btn in self._nav_btns.items():
            btn.configure(
                bg=p.accent if k == self._subtab else p.surface_alt,
                fg=p.accent_fg if k == self._subtab else p.fg,
            )
        for ch in self._body.winfo_children():
            ch.destroy()
        if self._subtab == "crops":
            self._render_crops_tab()
        elif self._subtab == "trees":
            self._render_trees_tab()
        else:
            self._render_npk_tab()

    def _render_crops_tab(self) -> None:
        p = self.palette
        ctrl = tk.Frame(self._body, bg=p.surface, padx=10, pady=8, highlightbackground=p.border, highlightthickness=1)
        ctrl.pack(fill="x", pady=(0, 6))

        if self._families:
            opt = tk.OptionMenu(
                ctrl, self._fam_var, *(f.name_vi for f in self._families), command=self._on_fam_change
            )
            style_option_menu(opt, p, font_size=9, bold=True)
            opt.pack(side="left", padx=(0, 8))

        tk.Label(ctrl, text="Lv:", bg=p.surface, fg=p.muted, font=(p.font_family, 9)).pack(side="left")
        tk.Spinbox(
            ctrl, from_=1, to=12, width=3, textvariable=self._level_var, command=self._render_subtab,
            bg=p.surface_alt, fg=p.fg, buttonbackground=p.surface_alt, relief="flat", font=(p.font_family, 9),
        ).pack(side="left", padx=2)
        tk.Label(ctrl, text=" Bảo hiểm:", bg=p.surface, fg=p.muted, font=(p.font_family, 9)).pack(side="left")
        tk.Spinbox(
            ctrl, from_=0, to=4, width=3, textvariable=self._pity_var, command=self._render_subtab,
            bg=p.surface_alt, fg=p.fg, buttonbackground=p.surface_alt, relief="flat", font=(p.font_family, 9),
        ).pack(side="left", padx=2)

        # Formation selector + visual 3x3 diagram
        fcard = tk.Frame(self._body, bg=p.surface, padx=10, pady=8, highlightbackground=p.border, highlightthickness=1)
        fcard.pack(fill="x", pady=(0, 6))
        tk.Label(
            fcard, text="Đội hình tạo cây đặc biệt:", bg=p.surface, fg=p.accent,
            font=(p.font_family, 10, "bold"), anchor="w",
        ).pack(fill="x", pady=(0, 4))
        fbtns = tk.Frame(fcard, bg=p.surface)
        fbtns.pack(fill="x", pady=(0, 5))
        for idx, fm in enumerate(self.engine.list_formations()):
            active = fm["id"] == self._active_formation_id
            tk.Button(
                fbtns,
                text=fm["name_vi"][:18],
                command=lambda fid=fm["id"]: self._pick_formation(fid),
                bg=p.accent if active else p.surface_alt,
                fg=p.accent_fg if active else p.fg,
                bd=0, padx=6, pady=4, font=(p.font_family, 9, "bold" if active else "normal"), cursor="hand2",
            ).grid(row=idx // 2, column=idx % 2, sticky="ew", padx=2, pady=2)
            fbtns.grid_columnconfigure(idx % 2, weight=1)

        fm = self._get_active_formation()
        sim = self.engine.simulate_crop_plot(
            self._selected_fam_key,
            fm["grid"],
            farming_level=safe_int_var(self._level_var, 6, 1, 12),
            pity_count=safe_int_var(self._pity_var, 0, 0, 4),
            speed_fertilizer_on_mother=bool(self._speed_fert_var.get()),
        )

        grid_row = tk.Frame(fcard, bg=p.surface)
        grid_row.pack(fill="x", pady=5)
        cell_px = 42
        cv = tk.Canvas(grid_row, width=3 * cell_px + 4, height=3 * cell_px + 4, bg=p.surface, highlightthickness=0, bd=0)
        cv.pack(side="left", padx=(0, 12))
        for r in range(3):
            for c in range(3):
                tok = fm["grid"][r][c]
                fill_color = p.empty_tile if tok == "." else self.engine.formation_legend.get(tok, {"color": p.empty_tile})["color"]
                x0, y0 = c * cell_px + 2, r * cell_px + 2
                cv.create_rectangle(x0, y0, x0 + cell_px - 2, y0 + cell_px - 2, fill=fill_color, outline=p.border, width=1)
                cv.create_text(
                    x0 + (cell_px - 2) / 2, y0 + (cell_px - 2) / 2,
                    text=tok if tok != "." else "·", fill="#1f1914" if tok != "." else p.muted,
                    font=(p.font_family, 10, "bold"),
                )

        info = tk.Frame(grid_row, bg=p.surface)
        info.pack(side="left", fill="both", expand=True)
        tk.Label(
            info, text=sim.recommended_next_vi, bg=p.surface, fg=p.fg,
            font=(p.font_family, 9, "bold"), wraplength=230, justify="left", anchor="w",
        ).pack(fill="x", pady=(0, 4))
        tk.Label(
            info, text="Có thể đạt: " + " · ".join(sim.achievable_tiers),
            bg=p.surface, fg=p.ok_fg, font=(p.font_family, 9), wraplength=230, justify="left", anchor="w",
        ).pack(fill="x")
        tk.Checkbutton(
            info, text="Bón phân tăng tốc cây mẹ", variable=self._speed_fert_var,
            command=self._render_subtab, bg=p.surface, fg=p.muted, selectcolor=p.surface_alt,
            activebackground=p.surface, font=(p.font_family, 9),
        ).pack(anchor="w", pady=(4, 0))

        leg_line = "  ".join(f"[{k}] {v['label_vi']}" for k, v in self.engine.formation_legend.items() if k != ".")
        tk.Label(
            fcard, text=leg_line, bg=p.surface, fg=p.muted,
            font=(p.font_family, 9), wraplength=390, justify="left", anchor="w",
        ).pack(fill="x", pady=(4, 0))

        for w in sim.warnings:
            tk.Label(
                self._body, text=w, bg=p.warn_bg, fg=p.warn_fg,
                font=(p.font_family, 9), padx=8, pady=5, anchor="w", wraplength=395, justify="left",
            ).pack(fill="x", pady=(0, 5))

        # Collapsible 9-variant breakdown
        fam = self.engine.get_crop_family(self._selected_fam_key)
        if fam is not None:
            tgl_txt = (
                f"▾ Ẩn 9 hình thái của {fam.name_vi}"
                if self._show_variants
                else f"▸ Xem 9 hình thái của {fam.name_vi}"
            )
            tk.Button(
                self._body, text=tgl_txt, command=self._toggle_variants,
                bg=p.surface_alt, fg=p.accent, bd=0, padx=10, pady=5,
                font=(p.font_family, 9, "bold"), anchor="w", cursor="hand2",
            ).pack(fill="x", pady=(0, 4))
            if self._show_variants:
                vcard = tk.Frame(self._body, bg=p.surface, padx=8, pady=6, highlightbackground=p.border, highlightthickness=1)
                vcard.pack(fill="x", pady=(0, 6))
                for idx, v in enumerate(fam.variants[:9]):
                    cell = tk.Frame(vcard, bg=p.surface_alt, padx=4, pady=3)
                    cell.grid(row=idx // 3, column=idx % 3, sticky="ew", padx=2, pady=2)
                    vcard.grid_columnconfigure(idx % 3, weight=1)
                    photo = self.icons.get(v.icon_path, 24)
                    if photo is not None:
                        tk.Label(cell, image=photo, bg=p.surface_alt, bd=0).pack(side="left", padx=(0, 4))
                    tk.Label(
                        cell, text=v.name_vi.replace(fam.name_vi, "").strip() or "Thường",
                        bg=p.surface_alt, fg=p.fg, font=(p.font_family, 9), anchor="w", wraplength=88, justify="left",
                    ).pack(side="left", fill="x", expand=True)

        tk.Button(
            self._body,
            text="📌 Ghim đội hình lên game (F9)",
            command=lambda: self._on_pin(self.get_pin_payload()),
            bg=p.accent, fg=p.accent_fg, bd=0, padx=10, pady=7,
            font=(p.font_family, 10, "bold"), cursor="hand2",
        ).pack(fill="x", pady=(2, 4))

    def _toggle_variants(self) -> None:
        self._show_variants = not self._show_variants
        self._render_subtab()

    def _on_fam_change(self, name: str) -> None:
        key = self._fam_name_to_key.get(name)
        if key:
            self._selected_fam_key = key
            self._render_subtab()

    def _pick_formation(self, fid: str) -> None:
        self._active_formation_id = fid
        self._render_subtab()

    def _render_trees_tab(self) -> None:
        p = self.palette
        srow = tk.Frame(self._body, bg=p.window_bg, pady=2)
        srow.pack(fill="x", pady=(0, 6))
        e = tk.Entry(
            srow, textvariable=self._tree_search_var, bg=p.surface, fg=p.fg,
            insertbackground=p.fg, relief="flat", highlightbackground=p.border, highlightthickness=1,
            font=(p.font_family, 10),
        )
        e.pack(fill="x", ipady=4)
        e.bind("<Return>", lambda _e: self._render_subtab())

        if self.engine.special_tree_tips:
            tk.Label(
                self._body, text=f"💡 {self.engine.special_tree_tips[0]}",
                bg=p.ok_bg, fg=p.ok_fg, font=(p.font_family, 9),
                padx=8, pady=5, wraplength=395, justify="left", anchor="w",
            ).pack(fill="x", pady=(0, 6))

        query = self._tree_search_var.get().strip()
        trees = self.engine.search_trees(query)
        tree_cap = 15 if query else 4
        tbox = tk.Frame(self._body, bg=p.surface, padx=10, pady=8, highlightbackground=p.border, highlightthickness=1)
        tbox.pack(fill="x", pady=(0, 6))
        tk.Label(
            tbox,
            text=f"Cây rừng & Cây ăn quả ({len(trees)})" + ("" if query else " · gõ tên cây để tìm thêm"),
            bg=p.surface, fg=p.accent, font=(p.font_family, 9, "bold"), anchor="w",
        ).pack(fill="x", pady=(0, 4))
        for tree in trees[:tree_cap]:
            row = tk.Frame(tbox, bg=p.surface_alt, padx=6, pady=4)
            row.pack(fill="x", pady=2)
            photo = self.icons.get(tree.icon_path, 26)
            if photo is not None:
                tk.Label(row, image=photo, bg=p.surface_alt, bd=0).pack(side="left", padx=(0, 6))
            drop_txt = ", ".join(dn for _dk, dn in tree.drops)
            meta = f"{tree.region}" + (f" · Rơi: {drop_txt}" if drop_txt else "")
            tk.Label(
                row, text=f"{tree.name_vi} — {meta}", bg=p.surface_alt, fg=p.fg,
                font=(p.font_family, 9), anchor="w", wraplength=340, justify="left",
            ).pack(side="left", fill="x", expand=True)

        luca = self.engine.list_luca_fruits(query)
        luca_cap = 12 if query else 3
        lbox = tk.Frame(self._body, bg=p.surface, padx=10, pady=8, highlightbackground=p.border, highlightthickness=1)
        lbox.pack(fill="x")
        tk.Label(
            lbox, text=f"Quả Luca đặc biệt ({len(luca)}):", bg=p.surface, fg=p.accent,
            font=(p.font_family, 9, "bold"), anchor="w",
        ).pack(fill="x", pady=(0, 4))
        for item in luca[:luca_cap]:
            tk.Label(
                lbox, text=f"✨ {item.name_vi}" + (f" ({item.name_en})" if item.name_en else ""),
                bg=p.surface, fg=p.fg, font=(p.font_family, 9), anchor="w",
            ).pack(fill="x", pady=2)

    def _render_npk_tab(self) -> None:
        p = self.palette
        tk.Label(
            self._body,
            text="Công thức ủ phân N-P-K (tối đa 50 nguyên liệu / mẻ):",
            bg=p.window_bg, fg=p.accent, font=(p.font_family, 9, "bold"), anchor="w",
        ).pack(fill="x", pady=(0, 5))
        for rec in self.engine.list_npk_presets(safe_int_var(self._level_var, 6, 1, 12)):
            card = tk.Frame(self._body, bg=p.surface, padx=10, pady=8, highlightbackground=p.border, highlightthickness=1)
            card.pack(fill="x", pady=(0, 6))
            tk.Label(
                card, text=f"🧪 {rec['name_vi']} (Lv.{rec['min_level']}+)",
                bg=p.surface, fg=p.fg, font=(p.font_family, 10, "bold"), anchor="w",
            ).pack(fill="x")
            tk.Label(
                card, text=f"Mục tiêu: {rec['goal_vi']}",
                bg=p.surface, fg=p.accent, font=(p.font_family, 9), anchor="w", wraplength=390, justify="left",
            ).pack(fill="x", pady=(2, 0))
            tk.Label(
                card, text=f"Nguyên liệu: {rec['materials_vi']}",
                bg=p.surface, fg=p.fg, font=(p.font_family, 9), anchor="w", wraplength=390, justify="left",
            ).pack(fill="x", pady=(2, 0))
            tk.Label(
                card, text=rec["tip_vi"],
                bg=p.warn_bg, fg=p.warn_fg, font=(p.font_family, 9), padx=6, pady=4,
                anchor="w", wraplength=385, justify="left",
            ).pack(fill="x", pady=(5, 0))

    def apply_theme(self, palette: GuidePalette) -> None:
        self.palette = palette
        self.configure(bg=palette.window_bg)
        self._nav_bar.configure(bg=palette.window_bg)
        self._wrap.configure(bg=palette.window_bg)
        self._canvas.configure(bg=palette.window_bg)
        self._body.configure(bg=palette.window_bg)
        self._render_subtab()
