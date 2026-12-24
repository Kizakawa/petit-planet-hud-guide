# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tab 2: Recipe Lookup View (click dish -> ingredients/cookware/buff + pantry filter)."""

from __future__ import annotations

import tkinter as tk
from typing import Any, Callable

from ..models import RecipeDetail
from ..recipe_engine import RecipeLookupEngine
from .window import GuidePalette, IconLoader, style_option_menu


class RecipeGuideView(tk.Frame):
    """Compact two-column recipe explorer with instant ingredient lookup and OCR hook."""

    def __init__(
        self,
        parent: tk.Misc,
        engine: RecipeLookupEngine,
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

        self._search_var = tk.StringVar(value="")
        self._cookware_var = tk.StringVar(value="Tất cả")
        self._buff_only_var = tk.BooleanVar(value=False)
        self._pantry_mode = False
        self._owned_ingredients: set[str] = set()
        self._selected_recipe_id: int | None = engine.repo.recipes[0].recipe_id if engine.repo.recipes else None
        self._visible_recipes: list[RecipeDetail] = []

        self._build_ui()
        self._refresh_list()
        self._render_detail()

    def _build_ui(self) -> None:
        p = self.palette
        self._top_bar = tk.Frame(self, bg=p.window_bg, padx=8, pady=4)
        self._top_bar.pack(fill="x")

        self._search_entry = tk.Entry(
            self._top_bar,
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
        self._search_entry.pack(side="left", fill="x", expand=True, ipady=3, padx=(0, 6))
        self._search_var.trace_add("write", lambda *_: self._refresh_list())

        self._btn_ocr = tk.Button(
            self._top_bar,
            text="📷 Quét món",
            command=self._on_ocr_scan,
            bg=p.surface_alt,
            fg=p.fg,
            activebackground=p.accent,
            activeforeground=p.accent_fg,
            bd=0,
            padx=7,
            pady=4,
            font=(p.font_family, 8),
            cursor="hand2",
        )
        self._btn_ocr.pack(side="right")

        self._filter_row = tk.Frame(self, bg=p.window_bg, padx=8, pady=2)
        self._filter_row.pack(fill="x")
        cws = self.engine.list_cookware()
        self._cw_menu = tk.OptionMenu(self._filter_row, self._cookware_var, *cws, command=lambda _v: self._refresh_list())
        style_option_menu(self._cw_menu, p, font_size=8, width=12)
        self._cw_menu.pack(side="left", padx=(0, 6))

        self._buff_chk = tk.Checkbutton(
            self._filter_row,
            text="Chỉ món Buff",
            variable=self._buff_only_var,
            command=self._refresh_list,
            bg=p.window_bg,
            fg=p.muted,
            selectcolor=p.surface,
            activebackground=p.window_bg,
            activeforeground=p.fg,
            font=(p.font_family, 8),
        )
        self._buff_chk.pack(side="left")

        self._pantry_btn = tk.Button(
            self._filter_row,
            text="🧺 Lọc theo nguyên liệu",
            command=self._toggle_pantry_mode,
            bg=p.surface_alt,
            fg=p.fg,
            activebackground=p.accent,
            activeforeground=p.accent_fg,
            bd=0,
            padx=7,
            pady=3,
            font=(p.font_family, 8),
            cursor="hand2",
        )
        self._pantry_btn.pack(side="right")

        self._pantry_panel = tk.Frame(self, bg=p.surface, padx=6, pady=4)
        self._split = tk.Frame(self, bg=p.window_bg, padx=8, pady=4)
        self._split.pack(fill="both", expand=True)

        # Left list
        self._list_wrap = tk.Frame(self._split, bg=p.surface, width=168, highlightbackground=p.border, highlightthickness=1)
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

        # Right detail pane
        self._detail_box = tk.Frame(self._split, bg=p.surface, padx=10, pady=8, highlightbackground=p.border, highlightthickness=1)
        self._detail_box.pack(side="left", fill="both", expand=True)

    def _toggle_pantry_mode(self) -> None:
        self._pantry_mode = not self._pantry_mode
        p = self.palette
        self._pantry_btn.configure(
            bg=p.accent if self._pantry_mode else p.surface_alt,
            fg=p.accent_fg if self._pantry_mode else p.fg,
        )
        if self._pantry_mode:
            self._render_pantry_chips()
            self._pantry_panel.pack(fill="x", padx=8, pady=(0, 4), before=self._split)
        else:
            self._pantry_panel.pack_forget()
        self._refresh_list()

    def _render_pantry_chips(self) -> None:
        p = self.palette
        for ch in self._pantry_panel.winfo_children():
            ch.destroy()
        quick = ("Hoa", "Trái Cây", "Cá", "Hải Sản", "Rau", "Cà Chua", "Dâu Tây", "Dưa Lưới", "Táo", "Măng Tre", "Gạo", "Trứng")
        tk.Label(
            self._pantry_panel,
            text="Chọn nguyên liệu đang có:",
            bg=p.surface, fg=p.muted, font=(p.font_family, 7),
        ).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 2))
        for idx, ing in enumerate(quick):
            on = ing in self._owned_ingredients
            tk.Button(
                self._pantry_panel,
                text=ing,
                command=lambda x=ing: self._toggle_owned(x),
                bg=p.accent if on else p.surface_alt,
                fg=p.accent_fg if on else p.fg,
                bd=0,
                padx=4,
                pady=2,
                font=(p.font_family, 7, "bold" if on else "normal"),
                cursor="hand2",
            ).grid(row=1 + idx // 4, column=idx % 4, sticky="ew", padx=2, pady=1)
            self._pantry_panel.grid_columnconfigure(idx % 4, weight=1)

    def _toggle_owned(self, name: str) -> None:
        if name in self._owned_ingredients:
            self._owned_ingredients.discard(name)
        else:
            self._owned_ingredients.add(name)
        self._render_pantry_chips()
        self._refresh_list()

    def select_recipe_from_external(self, recipe_id: int) -> None:
        if self.engine.get_recipe(recipe_id) is None:
            return
        self._selected_recipe_id = recipe_id
        self._render_detail()

    def _refresh_list(self) -> None:
        if self._pantry_mode and self._owned_ingredients:
            res = self.engine.filter_by_pantry(self._owned_ingredients)
            self._visible_recipes = list(res.ready) + [r for r, _m in res.missing_one]
            ready_ids = {r.recipe_id for r in res.ready}
        else:
            self._visible_recipes = self.engine.search_recipes(
                self._search_var.get(),
                cookware=self._cookware_var.get(),
                buff_only=bool(self._buff_only_var.get()),
            )
            ready_ids = set()

        self._listbox.delete(0, "end")
        for rec in self._visible_recipes:
            prefix = "✓ " if rec.recipe_id in ready_ids else ("★ " if rec.buff else "")
            self._listbox.insert("end", f"{prefix}{rec.name_vi}")
        if self._visible_recipes and self._selected_recipe_id not in {r.recipe_id for r in self._visible_recipes}:
            self._selected_recipe_id = self._visible_recipes[0].recipe_id
        self._render_detail()

    def _on_select(self, _event: tk.Event) -> None:
        sel = self._listbox.curselection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self._visible_recipes):
            self._selected_recipe_id = self._visible_recipes[idx].recipe_id
            self._render_detail()

    def get_pin_payload(self) -> dict[str, Any]:
        rec = self.engine.get_recipe(self._selected_recipe_id) if self._selected_recipe_id is not None else None
        if rec is None:
            return {"title": "🍳 Công thức nấu", "subtitle": "Chưa chọn món.", "lines": ()}
        lines = [f"🔥 Dụng cụ: {rec.cookware}"]
        if rec.buff:
            lines.append(f"✨ {rec.buff}")
        lines.append("Nguyên liệu:")
        for ing in rec.ingredients[:5]:
            qty = int(ing.quantity) if ing.quantity.is_integer() else ing.quantity
            lines.append(f" • {qty}× {ing.name_vi}")
        return {
            "title": f"🍳 {rec.name_vi}",
            "subtitle": f"{rec.category}" + (f" · Bán {int(rec.sell_value)}" if rec.sell_value else ""),
            "lines": tuple(lines),
        }

    def _render_detail(self) -> None:
        p = self.palette
        for ch in self._detail_box.winfo_children():
            ch.destroy()
        rec = self.engine.get_recipe(self._selected_recipe_id) if self._selected_recipe_id is not None else None
        if rec is None:
            tk.Label(
                self._detail_box,
                text="Bấm chọn 1 món ăn bên trái để xem cách nấu.",
                bg=p.surface, fg=p.muted, font=(p.font_family, 9), wraplength=190, justify="left",
            ).pack(anchor="w", pady=8)
            return

        hdr = tk.Frame(self._detail_box, bg=p.surface)
        hdr.pack(fill="x")
        photo = self.icons.get(rec.icon_path, 44)
        if photo is not None:
            tk.Label(hdr, image=photo, bg=p.surface, bd=0).pack(side="left", padx=(0, 8))
        title_box = tk.Frame(hdr, bg=p.surface)
        title_box.pack(side="left", fill="x", expand=True)
        tk.Label(
            title_box, text=rec.name_vi, bg=p.surface, fg=p.fg,
            font=(p.font_family, 10, "bold"), anchor="w", wraplength=150, justify="left",
        ).pack(fill="x")
        if rec.name_en:
            tk.Label(
                title_box, text=rec.name_en, bg=p.surface, fg=p.muted,
                font=(p.font_family, 7), anchor="w", wraplength=150, justify="left",
            ).pack(fill="x")

        tk.Frame(self._detail_box, bg=p.border, height=1).pack(fill="x", pady=6)
        meta_parts = [f"🔥 {rec.cookware}", f"📂 {rec.category}"]
        if rec.sell_value is not None:
            meta_parts.append(f"💰 {int(rec.sell_value)}")
        tk.Label(
            self._detail_box, text="  |  ".join(meta_parts),
            bg=p.surface, fg=p.accent, font=(p.font_family, 8, "bold"),
            anchor="w", wraplength=210, justify="left",
        ).pack(fill="x")

        if rec.buff:
            tk.Label(
                self._detail_box, text=f"✨ Buff: {rec.buff}",
                bg=p.ok_bg, fg=p.ok_fg, font=(p.font_family, 8, "bold"),
                padx=6, pady=3, anchor="w", wraplength=210, justify="left",
            ).pack(fill="x", pady=(6, 0))

        tk.Label(
            self._detail_box, text="Nguyên liệu cần dùng:",
            bg=p.surface, fg=p.muted, font=(p.font_family, 8, "bold"), anchor="w",
        ).pack(fill="x", pady=(8, 2))
        if not rec.ingredients:
            tk.Label(
                self._detail_box, text="• Công thức đặc biệt / chưa liệt kê nguyên liệu.",
                bg=p.surface, fg=p.muted, font=(p.font_family, 8), wraplength=210, justify="left", anchor="w",
            ).pack(fill="x")
        for ing in rec.ingredients:
            qty = int(ing.quantity) if ing.quantity.is_integer() else ing.quantity
            note = " (tùy chọn cùng nhóm)" if ing.is_wildcard else ""
            tk.Label(
                self._detail_box,
                text=f"• {qty}× {ing.name_vi}{note}",
                bg=p.surface, fg=p.fg, font=(p.font_family, 8),
                wraplength=210, justify="left", anchor="w",
            ).pack(fill="x", pady=1)

        related = self.engine.related_recipes(rec.recipe_id, limit=3)
        if related:
            tk.Label(
                self._detail_box, text="Món cùng nguyên liệu:",
                bg=p.surface, fg=p.muted, font=(p.font_family, 7, "bold"), anchor="w",
            ).pack(fill="x", pady=(8, 1))
            for rel in related:
                tk.Button(
                    self._detail_box,
                    text=f"→ {rel.name_vi}",
                    command=lambda rid=rel.recipe_id: self.select_recipe_from_external(rid),
                    bg=p.surface_alt, fg=p.fg, bd=0, anchor="w", padx=6, pady=2,
                    font=(p.font_family, 7), cursor="hand2",
                ).pack(fill="x", pady=1)

        tk.Button(
            self._detail_box,
            text="📌 Ghim công thức (Alt+P)",
            command=lambda: self._on_pin(self.get_pin_payload()),
            bg=p.accent, fg=p.accent_fg, bd=0, padx=8, pady=5,
            font=(p.font_family, 8, "bold"), cursor="hand2",
        ).pack(fill="x", side="bottom", pady=(6, 0))

    def apply_theme(self, palette: GuidePalette) -> None:
        self.palette = palette
        self.configure(bg=palette.window_bg)
        self._top_bar.configure(bg=palette.window_bg)
        self._search_entry.configure(
            bg=palette.surface,
            fg=palette.fg,
            insertbackground=palette.fg,
            highlightbackground=palette.border,
            highlightcolor=palette.accent,
        )
        self._btn_ocr.configure(
            bg=palette.surface_alt,
            fg=palette.fg,
            activebackground=palette.accent,
            activeforeground=palette.accent_fg,
        )
        self._filter_row.configure(bg=palette.window_bg)
        style_option_menu(self._cw_menu, palette, font_size=8, width=12)
        self._buff_chk.configure(
            bg=palette.window_bg,
            fg=palette.muted,
            selectcolor=palette.surface,
            activebackground=palette.window_bg,
            activeforeground=palette.fg,
        )
        self._pantry_btn.configure(
            bg=palette.accent if self._pantry_mode else palette.surface_alt,
            fg=palette.accent_fg if self._pantry_mode else palette.fg,
            activebackground=palette.accent,
            activeforeground=palette.accent_fg,
        )
        self._pantry_panel.configure(bg=palette.surface)
        if self._pantry_mode:
            self._render_pantry_chips()
        self._split.configure(bg=palette.window_bg)
        self._list_wrap.configure(bg=palette.surface, highlightbackground=palette.border)
        self._listbox.configure(
            bg=palette.surface,
            fg=palette.fg,
            selectbackground=palette.accent,
            selectforeground=palette.accent_fg,
        )
        self._detail_box.configure(bg=palette.surface, highlightbackground=palette.border)
        self._render_detail()
