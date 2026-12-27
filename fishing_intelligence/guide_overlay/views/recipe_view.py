# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tab 2: Recipe Lookup View — single-column progressive disclosure (9.5–11pt fonts)."""

from __future__ import annotations

import tkinter as tk
from typing import Any, Callable

from ..models import RecipeDetail
from ..recipe_engine import RecipeLookupEngine
from .window import (
    GuidePalette,
    IconLoader,
    bind_canvas_mousewheel,
    cancel_debounced,
    schedule_debounced,
    style_option_menu,
)


class RecipeGuideView(tk.Frame):
    """Search-first single-column recipe guide with readable fonts and pantry filter."""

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
        self._detail_open = False
        self._show_all = False
        self._search_job: str | None = None
        self._visible_recipes: list[RecipeDetail] = []

        self._build_ui()
        self.bind("<Destroy>", lambda e: cancel_debounced(self, "_search_job") if e.widget is self else None, add="+")
        self._refresh_list()

    def _build_ui(self) -> None:
        p = self.palette
        self._top_bar = tk.Frame(self, bg=p.window_bg, padx=8, pady=5)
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
            font=(p.font_family, 10),
        )
        self._search_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))
        self._search_var.trace_add("write", self._on_search_changed)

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
            pady=5,
            font=(p.font_family, 9, "bold"),
            cursor="hand2",
        )
        self._btn_ocr.pack(side="right")

        self._filter_row = tk.Frame(self, bg=p.window_bg, padx=8, pady=2)
        self._filter_row.pack(fill="x")
        cws = self.engine.list_cookware()
        self._cw_menu = tk.OptionMenu(
            self._filter_row, self._cookware_var, *cws, command=lambda _v: self._refresh_list()
        )
        style_option_menu(self._cw_menu, p, font_size=9, width=11)
        self._cw_menu.pack(side="left", padx=(0, 6))

        self._buff_chk = tk.Checkbutton(
            self._filter_row,
            text="Buff",
            variable=self._buff_only_var,
            command=self._refresh_list,
            bg=p.window_bg,
            fg=p.muted,
            selectcolor=p.surface,
            activebackground=p.window_bg,
            activeforeground=p.fg,
            font=(p.font_family, 9),
        )
        self._buff_chk.pack(side="left")

        self._pantry_btn = tk.Button(
            self._filter_row,
            text="🧺 Theo nguyên liệu",
            command=self._toggle_pantry_mode,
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
        self._pantry_btn.pack(side="right")

        self._pantry_panel = tk.Frame(self, bg=p.surface, padx=8, pady=6)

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

    def _toggle_pantry_mode(self) -> None:
        self._pantry_mode = not self._pantry_mode
        self._detail_open = False
        p = self.palette
        self._pantry_btn.configure(
            bg=p.accent if self._pantry_mode else p.surface_alt,
            fg=p.accent_fg if self._pantry_mode else p.fg,
        )
        if self._pantry_mode:
            self._render_pantry_chips()
            self._pantry_panel.pack(fill="x", padx=8, pady=(0, 4), before=self._wrap)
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
            bg=p.surface, fg=p.muted, font=(p.font_family, 9),
        ).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 3))
        for idx, ing in enumerate(quick):
            on = ing in self._owned_ingredients
            tk.Button(
                self._pantry_panel,
                text=ing,
                command=lambda x=ing: self._toggle_owned(x),
                bg=p.accent if on else p.surface_alt,
                fg=p.accent_fg if on else p.fg,
                bd=0,
                padx=5,
                pady=3,
                font=(p.font_family, 9, "bold" if on else "normal"),
                cursor="hand2",
            ).grid(row=1 + idx // 4, column=idx % 4, sticky="ew", padx=2, pady=2)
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
        self._detail_open = True
        self._render_detail()

    def _open_recipe(self, recipe_id: int) -> None:
        self._selected_recipe_id = recipe_id
        self._detail_open = True
        self._render_detail()

    def _back_to_list(self) -> None:
        self._detail_open = False
        self._refresh_list()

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

        if self._detail_open and self._selected_recipe_id is not None:
            self._render_detail()
            return

        if self._visible_recipes and self._selected_recipe_id not in {r.recipe_id for r in self._visible_recipes}:
            self._selected_recipe_id = self._visible_recipes[0].recipe_id

        p = self.palette
        for ch in self._body.winfo_children():
            ch.destroy()

        query = self._search_var.get().strip()
        if not self._visible_recipes:
            tk.Label(
                self._body,
                text="Không tìm thấy món ăn khớp từ khóa.",
                bg=p.window_bg, fg=p.muted, font=(p.font_family, 10), pady=12,
            ).pack(anchor="w")
            return

        # Default progressive cap: show 5 featured/buff dishes when search is empty
        items = list(self._visible_recipes)
        if not query and not self._pantry_mode:
            items.sort(key=lambda r: (0 if r.buff else 1, -(r.sell_value or 0), r.name_vi))
        cap = len(items) if self._show_all else (10 if query else 5)
        shown = items[:cap]

        hint = (
            f"Kết quả tìm kiếm ({len(items)} món):"
            if query
            else f"Gợi ý nổi bật ({len(shown)}/{len(items)} món) · gõ tên món để tìm nhanh"
        )
        tk.Label(
            self._body, text=hint, bg=p.window_bg, fg=p.muted,
            font=(p.font_family, 9), anchor="w", wraplength=410,
        ).pack(fill="x", pady=(0, 5))

        for rec in shown:
            card = tk.Frame(
                self._body, bg=p.surface, padx=10, pady=7,
                highlightbackground=p.border, highlightthickness=1, cursor="hand2",
            )
            card.pack(fill="x", pady=(0, 5))
            photo = self.icons.get(rec.icon_path, 34)
            if photo is not None:
                ic = tk.Label(card, image=photo, bg=p.surface, bd=0, cursor="hand2")
                ic.pack(side="left", padx=(0, 10))
                ic.bind("<Button-1>", lambda _e, rid=rec.recipe_id: self._open_recipe(rid))
            info = tk.Frame(card, bg=p.surface, cursor="hand2")
            info.pack(side="left", fill="x", expand=True)
            prefix = "✓ " if rec.recipe_id in ready_ids else ("★ " if rec.buff else "")
            name_lbl = tk.Label(
                info, text=f"{prefix}{rec.name_vi}", bg=p.surface, fg=p.fg,
                font=(p.font_family, 10, "bold"), anchor="w", wraplength=280, justify="left", cursor="hand2",
            )
            name_lbl.pack(fill="x")
            sub_parts = [rec.cookware]
            if rec.buff:
                sub_parts.append(rec.buff)
            elif rec.sell_value is not None:
                sub_parts.append(f"{int(rec.sell_value)} Xu")
            sub_lbl = tk.Label(
                info, text=" · ".join(sub_parts), bg=p.surface, fg=p.accent if rec.buff else p.muted,
                font=(p.font_family, 9), anchor="w", wraplength=280, justify="left", cursor="hand2",
            )
            sub_lbl.pack(fill="x")
            arrow = tk.Label(card, text="Xem →", bg=p.surface, fg=p.accent, font=(p.font_family, 9, "bold"), cursor="hand2")
            arrow.pack(side="right", padx=(4, 0))
            for w in (card, info, name_lbl, sub_lbl, arrow):
                w.bind("<Button-1>", lambda _e, rid=rec.recipe_id: self._open_recipe(rid))

        if len(items) > len(shown):
            tk.Button(
                self._body,
                text=f"▾ Xem thêm ({len(items) - len(shown)} món nữa)",
                command=self._expand_all,
                bg=p.surface_alt, fg=p.fg, bd=0, padx=10, pady=6,
                font=(p.font_family, 9, "bold"), cursor="hand2",
            ).pack(fill="x", pady=(2, 4))

    def _expand_all(self) -> None:
        self._show_all = True
        self._refresh_list()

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
        for ch in self._body.winfo_children():
            ch.destroy()
        rec = self.engine.get_recipe(self._selected_recipe_id) if self._selected_recipe_id is not None else None
        if rec is None:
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
        photo = self.icons.get(rec.icon_path, 48)
        if photo is not None:
            tk.Label(hdr, image=photo, bg=p.surface, bd=0).pack(side="left", padx=(0, 10))
        title_box = tk.Frame(hdr, bg=p.surface)
        title_box.pack(side="left", fill="x", expand=True)
        tk.Label(
            title_box, text=rec.name_vi, bg=p.surface, fg=p.fg,
            font=(p.font_family, 11, "bold"), anchor="w", wraplength=320, justify="left",
        ).pack(fill="x")
        if rec.name_en:
            tk.Label(
                title_box, text=rec.name_en, bg=p.surface, fg=p.muted,
                font=(p.font_family, 9), anchor="w", wraplength=320, justify="left",
            ).pack(fill="x")

        tk.Frame(box, bg=p.border, height=1).pack(fill="x", pady=8)
        meta_parts = [f"🔥 {rec.cookware}", f"📂 {rec.category}"]
        if rec.sell_value is not None:
            meta_parts.append(f"💰 {int(rec.sell_value)} Xu")
        tk.Label(
            box, text="  |  ".join(meta_parts),
            bg=p.surface, fg=p.accent, font=(p.font_family, 9, "bold"),
            anchor="w", wraplength=390, justify="left",
        ).pack(fill="x")

        if rec.buff:
            tk.Label(
                box, text=f"✨ Buff: {rec.buff}",
                bg=p.ok_bg, fg=p.ok_fg, font=(p.font_family, 9, "bold"),
                padx=8, pady=5, anchor="w", wraplength=385, justify="left",
            ).pack(fill="x", pady=(8, 0))

        tk.Label(
            box, text="Nguyên liệu cần dùng:",
            bg=p.surface, fg=p.muted, font=(p.font_family, 9, "bold"), anchor="w",
        ).pack(fill="x", pady=(10, 3))
        if not rec.ingredients:
            tk.Label(
                box, text="• Công thức đặc biệt / chưa liệt kê nguyên liệu.",
                bg=p.surface, fg=p.muted, font=(p.font_family, 10), wraplength=390, justify="left", anchor="w",
            ).pack(fill="x")
        for ing in rec.ingredients:
            qty = int(ing.quantity) if ing.quantity.is_integer() else ing.quantity
            note = " (cùng nhóm)" if ing.is_wildcard else ""
            tk.Label(
                box, text=f"• {qty}× {ing.name_vi}{note}",
                bg=p.surface, fg=p.fg, font=(p.font_family, 10),
                wraplength=390, justify="left", anchor="w",
            ).pack(fill="x", pady=2)

        related = self.engine.related_recipes(rec.recipe_id, limit=3)
        if related:
            tk.Label(
                box, text="Món cùng nguyên liệu:",
                bg=p.surface, fg=p.muted, font=(p.font_family, 9, "bold"), anchor="w",
            ).pack(fill="x", pady=(10, 3))
            for rel in related:
                tk.Button(
                    box, text=f"→ {rel.name_vi}",
                    command=lambda rid=rel.recipe_id: self._open_recipe(rid),
                    bg=p.surface_alt, fg=p.fg, bd=0, anchor="w", padx=8, pady=4,
                    font=(p.font_family, 9), cursor="hand2",
                ).pack(fill="x", pady=2)

        tk.Button(
            self._body,
            text="📌 Ghim công thức lên game (F9)",
            command=lambda: self._on_pin(self.get_pin_payload()),
            bg=p.accent, fg=p.accent_fg, bd=0, padx=10, pady=7,
            font=(p.font_family, 10, "bold"), cursor="hand2",
        ).pack(fill="x", pady=(2, 4))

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
        style_option_menu(self._cw_menu, palette, font_size=9, width=11)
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
        self._wrap.configure(bg=palette.window_bg)
        self._canvas.configure(bg=palette.window_bg)
        self._body.configure(bg=palette.window_bg)
        self._refresh_list()
