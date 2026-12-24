# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tab 5: Gameta Neighbors (gifts/birthdays), Live/Offline Gift Codes, and Starsea Map & Star Drops."""

from __future__ import annotations

from pathlib import Path
import queue
import threading
import tkinter as tk
from typing import Any, Callable

from ...app_paths import resolve_data_dir
from ..community_engine import CommunityGuideEngine
from ..gameta_sync import fetch_live_gameta_codes, load_cached_gameta_codes
from ..models import NeighborProfile
from .window import GuidePalette, IconLoader, bind_canvas_mousewheel, style_option_menu


class CommunityGuideView(tk.Frame):
    """Neighbors gift lookup, one-click Gift Code copy + sync, and Starsea Map."""

    def __init__(
        self,
        parent: tk.Misc,
        engine: CommunityGuideEngine,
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

        self._subtab = "neighbors"  # "neighbors" | "codes" | "starsea"
        self._region_var = tk.StringVar(value="Tất cả")
        self._search_var = tk.StringVar(value="")
        self._selected_zone = engine.list_starsea_zones()[0].zone_code if engine.list_starsea_zones() else "H83"
        self._selected_neighbor: NeighborProfile | None = engine.repo.neighbors[0] if engine.repo.neighbors else None
        self._sync_status_var = tk.StringVar(value="Dữ liệu ngoại tuyến (cập nhật 25/12/2026)")
        self._sync_queue: queue.Queue[tuple[list[Any], str]] = queue.Queue()
        self._syncing = False
        self._poll_job: str | None = None
        self._cache_path: Path | None = None
        try:
            self._cache_path = resolve_data_dir(create=False, migrate=False) / "gameta-codes-cache.json"
            cached = load_cached_gameta_codes(self._cache_path)
            if cached:
                self.engine.set_live_codes(cached)
        except Exception:
            pass

        self._build_shell()
        self.bind("<Destroy>", self._on_destroy, add="+")
        self._render_subtab()

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        if self._poll_job is not None:
            try:
                self.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None

    def _build_shell(self) -> None:
        p = self.palette
        self._nav_bar = tk.Frame(self, bg=p.window_bg, padx=8, pady=4)
        self._nav_bar.pack(fill="x")
        self._nav_btns: dict[str, tk.Button] = {}
        for key, label in (("neighbors", "👥 Hàng Xóm"), ("codes", "🎁 Mã Quà"), ("starsea", "🌌 Biển Sao")):
            b = tk.Button(
                self._nav_bar,
                text=label,
                command=lambda k=key: self._switch_subtab(k),
                bd=0,
                padx=10,
                pady=4,
                font=(p.font_family, 8, "bold"),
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

    def get_pin_payload(self) -> dict[str, Any]:
        if self._subtab == "codes":
            codes = self.engine.list_codes()[:5]
            return {
                "title": "🎁 Mã quà Petit Planet",
                "subtitle": "Cài Đặt → Tài Khoản → Mã Đổi",
                "lines": tuple(f"• {c.code}" + (" [MỚI]" if c.is_new else "") for c in codes),
            }
        if self._subtab == "starsea":
            zone = next((z for z in self.engine.list_starsea_zones() if z.zone_code == self._selected_zone), None)
            if zone is None:
                return {"title": "🌌 Biển Sao", "subtitle": "", "lines": ()}
            return {
                "title": f"🌌 {zone.name_vi}",
                "subtitle": f"{len(zone.islands)} đảo · {zone.exclusive_creature_count} sinh vật",
                "lines": tuple(f"• {e}" for e in zone.encounters),
            }
        nb = self._selected_neighbor
        if nb is None:
            return {"title": "👥 Hàng Xóm", "subtitle": "Chưa chọn.", "lines": ()}
        lines = [f"🎂 Sinh nhật: {nb.birthday}"]
        if nb.signature_dish:
            lines.append(f"🍳 Món chủ đạo: {nb.signature_dish}")
        if nb.preferred_tag:
            lines.append(f"💖 Thích: {nb.preferred_tag[:42]}")
        for fav in nb.favorite_items[:3]:
            lines.append(f" • {fav}")
        return {
            "title": f"👥 {nb.name}" + (f" ({nb.nickname})" if nb.nickname else ""),
            "subtitle": f"{nb.region} · {nb.planet}",
            "lines": tuple(lines),
        }

    def _render_subtab(self) -> None:
        p = self.palette
        for k, b in self._nav_btns.items():
            b.configure(
                bg=p.accent if k == self._subtab else p.surface_alt,
                fg=p.accent_fg if k == self._subtab else p.fg,
            )
        for ch in self._body.winfo_children():
            ch.destroy()
        if self._subtab == "neighbors":
            self._render_neighbors()
        elif self._subtab == "codes":
            self._render_codes()
        else:
            self._render_starsea()

    def _render_neighbors(self) -> None:
        p = self.palette
        bar = tk.Frame(self._body, bg=p.window_bg, pady=2)
        bar.pack(fill="x", pady=(0, 4))
        ropt = tk.OptionMenu(bar, self._region_var, *self.engine.list_regions(), command=lambda _v: self._render_subtab())
        style_option_menu(ropt, p, font_size=8)
        ropt.pack(side="left", padx=(0, 6))

        entry = tk.Entry(
            bar, textvariable=self._search_var, bg=p.surface, fg=p.fg,
            insertbackground=p.fg, relief="flat", highlightbackground=p.border, highlightthickness=1,
            font=(p.font_family, 8),
        )
        entry.pack(side="left", fill="x", expand=True, ipady=2)
        entry.bind("<Return>", lambda _e: self._render_subtab())
        tk.Button(
            bar, text="Tìm", command=self._render_subtab, bg=p.accent, fg=p.accent_fg,
            bd=0, padx=8, pady=2, font=(p.font_family, 8, "bold"), cursor="hand2",
        ).pack(side="left", padx=(4, 0))

        neighbors = self.engine.search_neighbors(self._search_var.get(), region=self._region_var.get())
        tk.Label(
            self._body,
            text=f"Tìm thấy {len(neighbors)}/16 hàng xóm (tìm được cả theo tên quà như \"Táo\", \"Bọ Kabuto\"):",
            bg=p.window_bg, fg=p.muted, font=(p.font_family, 7), anchor="w", wraplength=395,
        ).pack(fill="x", pady=(0, 4))

        for nb in neighbors:
            card = tk.Frame(
                self._body, bg=p.surface, padx=8, pady=6,
                highlightbackground=p.accent if (self._selected_neighbor and self._selected_neighbor.slug == nb.slug) else p.border,
                highlightthickness=1,
            )
            card.pack(fill="x", pady=(0, 4))
            hdr = tk.Frame(card, bg=p.surface)
            hdr.pack(fill="x")
            photo = self.icons.get(nb.icon_path, 34)
            if photo is not None:
                tk.Label(hdr, image=photo, bg=p.surface, bd=0).pack(side="left", padx=(0, 8))
            tb = tk.Frame(hdr, bg=p.surface)
            tb.pack(side="left", fill="x", expand=True)
            title = nb.name + (f" “{nb.nickname}”" if nb.nickname else "")
            tk.Label(tb, text=title, bg=p.surface, fg=p.fg, font=(p.font_family, 9, "bold"), anchor="w").pack(fill="x")
            tk.Label(
                tb, text=f"{nb.region} · 🎂 {nb.birthday}",
                bg=p.surface, fg=p.accent, font=(p.font_family, 7), anchor="w",
            ).pack(fill="x")
            tk.Button(
                hdr, text="📌", command=lambda n=nb: self._pin_neighbor(n),
                bg=p.surface_alt, fg=p.fg, bd=0, padx=5, pady=2, font=(p.font_family, 8), cursor="hand2",
            ).pack(side="right")

            if nb.role_vi and not nb.favorite_items:
                tk.Label(card, text=f"Vai trò: {nb.role_vi}", bg=p.surface, fg=p.muted, font=(p.font_family, 8), anchor="w").pack(fill="x", pady=(3, 0))
            if nb.signature_dish:
                tk.Label(card, text=f"🍳 Món chủ đạo: {nb.signature_dish}", bg=p.surface, fg=p.ok_fg, font=(p.font_family, 8, "bold"), anchor="w").pack(fill="x", pady=(2, 0))
            if nb.preferred_tag:
                tk.Label(card, text=f"💖 Quà thích: {nb.preferred_tag}", bg=p.surface, fg=p.fg, font=(p.font_family, 7), anchor="w", wraplength=375, justify="left").pack(fill="x", pady=(1, 0))
            if nb.favorite_items:
                tk.Label(card, text="⭐ Vật phẩm yêu thích: " + ", ".join(nb.favorite_items), bg=p.surface, fg=p.muted, font=(p.font_family, 7), anchor="w", wraplength=375, justify="left").pack(fill="x", pady=(1, 0))
            if nb.lv4_unlock:
                tk.Label(card, text=f"🔓 Lv.4: {nb.lv4_unlock}", bg=p.warn_bg, fg=p.warn_fg, font=(p.font_family, 7), padx=4, pady=2, anchor="w", wraplength=375, justify="left").pack(fill="x", pady=(3, 0))

    def _pin_neighbor(self, nb: NeighborProfile) -> None:
        self._selected_neighbor = nb
        self._on_pin(self.get_pin_payload())

    def _render_codes(self) -> None:
        p = self.palette
        top = tk.Frame(self._body, bg=p.window_bg, pady=2)
        top.pack(fill="x", pady=(0, 4))
        tk.Button(
            top,
            text="🔄 Làm mới từ Gameta",
            command=self._start_live_code_sync,
            bg=p.accent, fg=p.accent_fg, bd=0, padx=8, pady=4,
            font=(p.font_family, 8, "bold"), cursor="hand2",
        ).pack(side="left", padx=(0, 6))
        tk.Button(
            top,
            text="📌 Ghim",
            command=lambda: self._on_pin(self.get_pin_payload()),
            bg=p.surface_alt, fg=p.fg, bd=0, padx=8, pady=4,
            font=(p.font_family, 8), cursor="hand2",
        ).pack(side="left")

        tk.Label(
            self._body, textvariable=self._sync_status_var, bg=p.window_bg, fg=p.muted,
            font=(p.font_family, 7), anchor="w",
        ).pack(fill="x", pady=(0, 4))

        for c in self.engine.list_codes(include_expired=False):
            row = tk.Frame(self._body, bg=p.surface, padx=8, pady=5, highlightbackground=p.accent if c.is_new else p.border, highlightthickness=1)
            row.pack(fill="x", pady=(0, 3))
            left = tk.Frame(row, bg=p.surface)
            left.pack(side="left", fill="x", expand=True)
            tag = "  [MỚI]" if c.is_new else ""
            tk.Label(
                left, text=f"{c.code}{tag}", bg=p.surface,
                fg=p.accent if c.is_new else p.fg, font=(p.font_family, 9, "bold"), anchor="w",
            ).pack(fill="x")
            tk.Label(
                left, text=f"{c.rewards_vi}  ·  Hạn: {c.expires_vi}",
                bg=p.surface, fg=p.muted, font=(p.font_family, 7), anchor="w", wraplength=290, justify="left",
            ).pack(fill="x")
            tk.Button(
                row, text="📋 Copy", command=lambda code=c.code: self._copy_code(code),
                bg=p.surface_alt, fg=p.fg, bd=0, padx=8, pady=3, font=(p.font_family, 7, "bold"), cursor="hand2",
            ).pack(side="right", padx=(4, 0))

        steps_box = tk.Frame(self._body, bg=p.ok_bg, padx=8, pady=6)
        steps_box.pack(fill="x", pady=(6, 0))
        tk.Label(steps_box, text="Cách nhập mã:", bg=p.ok_bg, fg=p.ok_fg, font=(p.font_family, 8, "bold"), anchor="w").pack(fill="x")
        for st in self.engine.redeem_steps():
            tk.Label(steps_box, text=f"• {st}", bg=p.ok_bg, fg=p.ok_fg, font=(p.font_family, 7), anchor="w", wraplength=375, justify="left").pack(fill="x")

    def _copy_code(self, code: str) -> None:
        try:
            self.clipboard_clear()
            self.clipboard_append(code)
            self._sync_status_var.set(f"✓ Đã sao chép mã: {code}")
        except tk.TclError:
            self._sync_status_var.set(f"Mã: {code}")

    def _start_live_code_sync(self) -> None:
        if self._syncing:
            return
        self._syncing = True
        self._sync_status_var.set("⏳ Đang kiểm tra mã mới từ gameta.gg...")

        def _worker() -> None:
            try:
                codes, msg = fetch_live_gameta_codes(cache_path=self._cache_path)
            except Exception as exc:
                codes, msg = [], f"⚠ Không kết nối được Gameta ({exc})."
            self._sync_queue.put((codes, msg))

        threading.Thread(target=_worker, name="gameta-codes-sync", daemon=True).start()
        try:
            self._poll_job = self.after(200, self._poll_sync_queue)
        except tk.TclError:
            self._poll_job = None
            self._syncing = False

    def _poll_sync_queue(self) -> None:
        self._poll_job = None
        if not self.winfo_exists():
            self._syncing = False
            return
        try:
            codes, msg = self._sync_queue.get_nowait()
        except queue.Empty:
            try:
                self._poll_job = self.after(250, self._poll_sync_queue)
            except tk.TclError:
                self._poll_job = None
                self._syncing = False
            return
        self._syncing = False
        if codes:
            self.engine.set_live_codes(codes)
        self._sync_status_var.set(msg)
        if self._subtab == "codes":
            self._render_subtab()

    def _render_starsea(self) -> None:
        p = self.palette
        zones = self.engine.list_starsea_zones()
        zrow = tk.Frame(self._body, bg=p.window_bg, pady=2)
        zrow.pack(fill="x", pady=(0, 4))
        for z in zones:
            active = z.zone_code == self._selected_zone
            tk.Button(
                zrow, text=z.zone_code, command=lambda code=z.zone_code: self._pick_zone(code),
                bg=p.accent if active else p.surface_alt, fg=p.accent_fg if active else p.fg,
                bd=0, padx=12, pady=4, font=(p.font_family, 8, "bold"), cursor="hand2",
            ).pack(side="left", padx=(0, 4))

        zone = next((z for z in zones if z.zone_code == self._selected_zone), None)
        if zone is not None:
            card = tk.Frame(self._body, bg=p.surface, padx=8, pady=6, highlightbackground=p.border, highlightthickness=1)
            card.pack(fill="x", pady=(0, 6))
            tk.Label(card, text=f"🌌 {zone.name_vi} ({len(zone.islands)} đảo)", bg=p.surface, fg=p.accent, font=(p.font_family, 9, "bold"), anchor="w").pack(fill="x")
            tk.Label(card, text="Gặp gỡ lần đầu:", bg=p.surface, fg=p.muted, font=(p.font_family, 7, "bold"), anchor="w").pack(fill="x", pady=(3, 1))
            for enc in zone.encounters:
                tk.Label(card, text=f"• {enc}", bg=p.surface, fg=p.fg, font=(p.font_family, 8), anchor="w", wraplength=375, justify="left").pack(fill="x")
            tk.Label(card, text="12 đảo trong khu:", bg=p.surface, fg=p.muted, font=(p.font_family, 7, "bold"), anchor="w").pack(fill="x", pady=(4, 1))
            grid_txt = " · ".join(zone.islands)
            tk.Label(card, text=grid_txt, bg=p.surface, fg=p.fg, font=(p.font_family, 8), anchor="w", wraplength=375, justify="left").pack(fill="x")

            excl = self.engine.creatures_in_zone(zone.zone_code)
            if excl:
                names = ", ".join(c.name_vi for c in excl[:10])
                tk.Label(card, text=f"Sinh vật độc quyền ({len(excl)}): {names}...", bg=p.ok_bg, fg=p.ok_fg, font=(p.font_family, 7), padx=4, pady=2, anchor="w", wraplength=375, justify="left").pack(fill="x", pady=(5, 0))

        # Shooting Star & Drifting Star drop tables
        for tbl in self.engine.get_star_drop_tables():
            sc = tk.Frame(self._body, bg=p.surface, padx=8, pady=6, highlightbackground=p.border, highlightthickness=1)
            sc.pack(fill="x", pady=(0, 5))
            tk.Label(sc, text=f"🌠 {tbl['name_vi']} — {tbl['summary_vi']}", bg=p.surface, fg=p.accent, font=(p.font_family, 8, "bold"), anchor="w", wraplength=375, justify="left").pack(fill="x")
            tk.Label(sc, text=tbl["method_vi"], bg=p.surface, fg=p.muted, font=(p.font_family, 7), anchor="w").pack(fill="x")
            for dl in tbl.get("drops_vi") or ():
                tk.Label(sc, text=f"• {dl}", bg=p.surface, fg=p.fg, font=(p.font_family, 7), anchor="w", wraplength=375, justify="left").pack(fill="x")

    def _pick_zone(self, code: str) -> None:
        self._selected_zone = code
        self._render_subtab()

    def apply_theme(self, palette: GuidePalette) -> None:
        self.palette = palette
        self.configure(bg=palette.window_bg)
        self._nav_bar.configure(bg=palette.window_bg)
        self._wrap.configure(bg=palette.window_bg)
        self._canvas.configure(bg=palette.window_bg)
        self._body.configure(bg=palette.window_bg)
        self._render_subtab()
