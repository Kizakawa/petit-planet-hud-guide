# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Controller coordinating the floating Guide Overlay state machine and hotkeys."""

from __future__ import annotations

import argparse
import queue
import sys
import threading
import tkinter as tk
from typing import Any, Callable, Sequence

from ..app_paths import resolve_data_dir
from .community_engine import CommunityGuideEngine
from .creature_engine import CreatureGuideEngine
from .crop_tree_engine import CropTreeGuideEngine
from .flower_engine import FlowerBreedingEngine
from .hotkeys import (
    GlobalHotkeyManager,
    HOTKEY_DRAWER_LABEL,
    HOTKEY_PIN_LABEL,
    HOTKEY_SCAN_LABEL,
    HOTKEY_TRANSLATE_LABEL,
)
from .models import GridScanResult, OcrMatchResult, TranslatedBubble
from .recipe_engine import RecipeLookupEngine
from .repository import GuideRepository, get_default_repository
from .scanner import FlowerGridVisionScanner, TooltipOcrScanner, capture_screen_region
from .screen_text_scanner import ScreenTextScanner
from .translator_engine import AsiaTranslationEngine
from .views.community_view import CommunityGuideView
from .views.creature_view import CreatureGuideView
from .views.crop_tree_view import CropTreeGuideView
from .views.flower_view import FlowerGuideView
from .views.pin_card import PinCardWindow
from .views.recipe_view import RecipeGuideView
from .views.scan_reticle import ScanReticleWindow
from .views.spatial_bubbles import SpatialBubbleOverlay
from .views.translator_view import TranslatorGuideView
from .views.window import (
    GuidePalette,
    IconLoader,
    apply_overlay_window_styles,
    compute_drawer_geometry,
    detect_exclusive_fullscreen_hint,
    get_zorder_coordinator,
    make_draggable,
    resolve_guide_palette,
)


class GuideOverlayController:
    """Manages Hidden ↔ InteractiveDrawer ↔ ClickThroughPin ↔ ScanReticle transitions."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        theme: str = "dark",
        enable_hotkeys: bool = True,
        repo: GuideRepository | None = None,
        on_exit: Callable[[], None] | None = None,
    ) -> None:
        self.master = master
        self.theme = str(theme or "dark")
        self.palette: GuidePalette = resolve_guide_palette(self.theme)
        self.repo = repo or get_default_repository()
        self._on_exit = on_exit

        self.flower_engine = FlowerBreedingEngine(self.repo)
        self.recipe_engine = RecipeLookupEngine(self.repo)
        self.crop_engine = CropTreeGuideEngine(self.repo)
        self.creature_engine = CreatureGuideEngine(self.repo)
        self.community_engine = CommunityGuideEngine(self.repo)
        self.ocr_scanner = TooltipOcrScanner(self.repo, self.recipe_engine, self.flower_engine, self.crop_engine)
        self.grid_scanner = FlowerGridVisionScanner(self.repo)
        self.screen_text_scanner = ScreenTextScanner()
        try:
            _data_dir = resolve_data_dir(create=False, migrate=False)
            _tr_settings = _data_dir / "translator-settings.json"
            _tr_cache = _data_dir / "asia-translate-cache.json"
            _tr_rag_mem = _data_dir / "asia-rag-memory.json"
        except Exception:
            _tr_settings = None
            _tr_cache = None
            _tr_rag_mem = None
        self.translator_engine = AsiaTranslationEngine(
            self.repo,
            settings_path=_tr_settings,
            cache_path=_tr_cache,
            rag_memory_path=_tr_rag_mem,
        )
        self._translate_busy = False
        self._prewarmed_presets: set[str] = set()
        self._zorder = get_zorder_coordinator()

        self._state = "hidden"  # "hidden" | "drawer" | "pin" | "reticle"
        self._active_tab = "flowers"
        self._last_pin_payload: dict[str, Any] | None = None
        self._ui_queue: queue.Queue[Any] = queue.Queue()
        self._pump_job: str | None = None
        self._topmost_job: str | None = None
        self._destroyed = False

        # Drawer window
        self.window = tk.Toplevel(master)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.icons = IconLoader(self.window, max_entries=240)
        self._build_drawer()

        # Auxiliary windows
        self.pin_card = PinCardWindow(master, theme=self.theme)
        self.spatial_bubbles = SpatialBubbleOverlay(master, theme=self.theme)
        self.reticle = ScanReticleWindow(
            master,
            on_capture=self._on_grid_capture_done,
            on_cancel=self.show_drawer,
            species_options=self.flower_engine.list_species(),
            theme=self.theme,
        )

        # Global hotkeys
        self.hotkeys: GlobalHotkeyManager | None = None
        if enable_hotkeys:
            self.hotkeys = GlobalHotkeyManager(
                on_toggle_drawer=self.toggle_drawer,
                on_toggle_pin=self.toggle_pin,
                on_trigger_scan=self.trigger_quick_scan,
                on_trigger_translate=self.trigger_screen_translate,
                dispatch=lambda fn: self._ui_queue.put(fn),
            )
            self.hotkeys.start()
        self._schedule_pump()

    @property
    def state(self) -> str:
        return self._state

    @property
    def visible(self) -> bool:
        return self._state in ("drawer", "pin", "reticle")

    def _build_drawer(self) -> None:
        p = self.palette
        self._outer = tk.Frame(
            self.window, bg=p.window_bg, highlightbackground=p.accent, highlightthickness=1, bd=0
        )
        self._outer.pack(fill="both", expand=True)

        # Titlebar
        self._titlebar = tk.Frame(self._outer, bg=p.header_bg, padx=10, pady=6)
        self._titlebar.pack(fill="x")
        make_draggable(self._titlebar, self.window)

        self._title_lbl = tk.Label(
            self._titlebar,
            text="🌸 PEP-HUD Sổ Tay",
            bg=p.header_bg,
            fg=p.accent,
            font=(p.font_family, 9, "bold"),
        )
        self._title_lbl.pack(side="left")
        make_draggable(self._title_lbl, self.window)

        self._btn_quit = tk.Button(
            self._titlebar, text="✕", command=self.quit_app, bg=p.header_bg, fg=p.danger,
            activebackground=p.danger, activeforeground="#ffffff",
            bd=0, padx=6, font=(p.font_family, 9, "bold"), cursor="hand2",
        )
        self._btn_quit.pack(side="right")
        self._btn_hide = tk.Button(
            self._titlebar, text="—", command=self.hide, bg=p.header_bg, fg=p.muted,
            activebackground=p.surface_alt, activeforeground=p.fg,
            bd=0, padx=5, font=(p.font_family, 9, "bold"), cursor="hand2",
        )
        self._btn_hide.pack(side="right")
        self._btn_pin = tk.Button(
            self._titlebar, text="📌", command=self.toggle_pin, bg=p.header_bg, fg=p.fg,
            activebackground=p.surface_alt, activeforeground=p.fg,
            bd=0, padx=5, font=(p.font_family, 9), cursor="hand2",
        )
        self._btn_pin.pack(side="right")
        self._btn_scan = tk.Button(
            self._titlebar, text="📷", command=self.trigger_quick_scan, bg=p.header_bg, fg=p.fg,
            activebackground=p.surface_alt, activeforeground=p.fg,
            bd=0, padx=5, font=(p.font_family, 9), cursor="hand2",
        )
        self._btn_scan.pack(side="right")

        # Tabs (compact labels so all 6 fit cleanly inside 464px drawer width)
        self._tab_bar = tk.Frame(self._outer, bg=p.header_bg, padx=5, pady=4)
        self._tab_bar.pack(fill="x")
        self._tab_btns: dict[str, tk.Button] = {}
        for key, label in (
            ("flowers", "🌸Hoa"),
            ("recipes", "🍳Món"),
            ("crops", "🌱Cây"),
            ("creatures", "🐟Vật"),
            ("community", "🤝Bạn"),
            ("translate", "🌐Dịch"),
        ):
            b = tk.Button(
                self._tab_bar,
                text=label,
                command=lambda k=key: self.switch_tab(k),
                bd=0,
                padx=6,
                pady=4,
                font=(p.font_family, 9, "bold"),
                cursor="hand2",
            )
            b.pack(side="left", padx=(0, 2))
            self._tab_btns[key] = b

        # Conditional 1-line warning banner when Exclusive Fullscreen is detected
        self._fullscreen_hint_var = tk.StringVar(value="")
        self._fullscreen_hint_lbl = tk.Label(
            self._outer,
            textvariable=self._fullscreen_hint_var,
            bg=p.warn_bg,
            fg=p.warn_fg,
            font=(p.font_family, 9),
            anchor="w",
            justify="left",
            wraplength=442,
            padx=8,
            pady=4,
        )

        self._tab_host = tk.Frame(self._outer, bg=p.window_bg)
        self._tab_host.pack(fill="both", expand=True)

        self.flower_view = FlowerGuideView(
            self._tab_host,
            self.flower_engine,
            self.icons,
            p,
            on_pin_payload=self.pin_payload,
            on_request_grid_scan=self.start_grid_scan,
            on_request_ocr_scan=self.run_ocr_scan,
        )
        self.recipe_view = RecipeGuideView(
            self._tab_host,
            self.recipe_engine,
            self.icons,
            p,
            on_pin_payload=self.pin_payload,
            on_request_ocr_scan=self.run_ocr_scan,
        )
        self.crop_view = CropTreeGuideView(
            self._tab_host,
            self.crop_engine,
            self.icons,
            p,
            on_pin_payload=self.pin_payload,
        )
        self.creature_view = CreatureGuideView(
            self._tab_host,
            self.creature_engine,
            self.icons,
            p,
            on_pin_payload=self.pin_payload,
            on_request_ocr_scan=self.run_ocr_scan,
        )
        self.community_view = CommunityGuideView(
            self._tab_host,
            self.community_engine,
            self.icons,
            p,
            on_pin_payload=self.pin_payload,
        )
        self.translator_view = TranslatorGuideView(
            self._tab_host,
            self.translator_engine,
            p,
            on_pin_payload=self.pin_payload,
            on_request_screen_translate=self.trigger_screen_translate,
            on_clear_bubbles=self.clear_translation_bubbles,
        )
        self._views = {
            "flowers": self.flower_view,
            "recipes": self.recipe_view,
            "crops": self.crop_view,
            "creatures": self.creature_view,
            "community": self.community_view,
            "translate": self.translator_view,
        }

        self._status_var = tk.StringVar(
            value=f"100% chỉ đọc · {HOTKEY_DRAWER_LABEL} ẩn/hiện · {HOTKEY_PIN_LABEL} ghim · {HOTKEY_SCAN_LABEL} quét · {HOTKEY_TRANSLATE_LABEL} dịch"
        )
        self._status_lbl = tk.Label(
            self._outer,
            textvariable=self._status_var,
            bg=p.header_bg,
            fg=p.muted,
            font=(p.font_family, 8),
            anchor="w",
            padx=8,
            pady=4,
        )
        self._status_lbl.pack(fill="x", side="bottom")

        self.window.bind("<Escape>", lambda _e: self.hide())
        self.window.bind("<Control-q>", lambda _e: self.quit_app())
        self.window.bind("<Control-Q>", lambda _e: self.quit_app())
        self.switch_tab("flowers")

    def _schedule_pump(self) -> None:
        if self._destroyed:
            return
        try:
            while True:
                fn = self._ui_queue.get_nowait()
                try:
                    fn()
                except Exception:
                    pass
        except queue.Empty:
            pass
        try:
            self._pump_job = self.master.after(120, self._schedule_pump)
        except tk.TclError:
            self._pump_job = None

    def switch_tab(self, key: str) -> None:
        if key not in self._views:
            return
        self._active_tab = key
        p = self.palette
        for k, view in self._views.items():
            if k == key:
                view.pack(fill="both", expand=True)
            else:
                view.pack_forget()
            self._tab_btns[k].configure(
                bg=p.accent if k == key else p.surface_alt,
                fg=p.accent_fg if k == key else p.fg,
            )
        # Pre-warm the single active OCR recognizer once user opens Translate tab in live mode
        if key == "translate" and self.hotkeys is not None:
            preset = self.translator_view.ocr_preset
            if preset not in self._prewarmed_presets:
                self._prewarmed_presets.add(preset)
                threading.Thread(
                    target=self.screen_text_scanner.prewarm,
                    args=(preset,),
                    name="asia-ocr-prewarm",
                    daemon=True,
                ).start()

    def _sync_zorder_registrations(self) -> None:
        # Strict single hierarchy: reticle (10) > drawer (20) > spatial_bubbles (30) > pin_card (40) > manager (50)
        if self._state == "reticle":
            self._zorder.register("reticle", self.reticle.window, 10)
        else:
            self._zorder.unregister("reticle")
        if self._state == "drawer":
            self._zorder.register("drawer", self.window, 20)
        else:
            self._zorder.unregister("drawer")
        if self.spatial_bubbles.visible:
            self._zorder.register("spatial_bubbles", self.spatial_bubbles.window, 30)
        else:
            self._zorder.unregister("spatial_bubbles")
        if self._state == "pin":
            self._zorder.register("pin_card", self.pin_card.window, 40)
        else:
            self._zorder.unregister("pin_card")

    def _update_fullscreen_banner(self) -> None:
        if self._destroyed or self._state != "drawer":
            return
        hint = detect_exclusive_fullscreen_hint(self._zorder.own_hwnds())
        if hint != self._fullscreen_hint_var.get():
            self._fullscreen_hint_var.set(hint)
            if hint:
                self._fullscreen_hint_lbl.pack(fill="x", before=self._tab_host)
            else:
                self._fullscreen_hint_lbl.pack_forget()

    def _start_topmost_guard(self) -> None:
        self._sync_zorder_registrations()
        if self._destroyed or self._topmost_job is not None:
            return
        self._zorder.sync_now(force=True)
        self._pulse_topmost()

    def _stop_topmost_guard(self) -> None:
        self._sync_zorder_registrations()
        if self._topmost_job is not None:
            try:
                self.master.after_cancel(self._topmost_job)
            except tk.TclError:
                pass
            self._topmost_job = None

    def _pulse_topmost(self) -> None:
        self._topmost_job = None
        if self._destroyed:
            return
        has_active = self._state in ("drawer", "pin", "reticle") or self.spatial_bubbles.visible
        if not has_active:
            return
        self._sync_zorder_registrations()
        # Zero-flicker check: only raises surfaces when an external app steals foreground
        self._zorder.check_foreground_change()
        if self._state == "drawer":
            self._update_fullscreen_banner()
        try:
            self._topmost_job = self.master.after(750, self._pulse_topmost)
        except tk.TclError:
            self._topmost_job = None

    def show_drawer(self) -> None:
        if self._destroyed:
            return
        self.pin_card.hide()
        self.reticle.hide()
        w, h, x, y = compute_drawer_geometry(target_w=464, target_h=600)
        self.window.geometry(f"{w}x{h}+{x}+{y}")
        self.window.deiconify()
        self.window.lift()
        apply_overlay_window_styles(self.window, click_through=False, no_activate=False, tool_window=True)
        self._state = "drawer"
        self._update_fullscreen_banner()
        self._start_topmost_guard()

    def hide(self) -> None:
        if self._destroyed:
            return
        self._state = "hidden"
        self.window.withdraw()
        self.pin_card.hide()
        self.reticle.hide()
        self._stop_topmost_guard()

    def toggle_drawer(self) -> None:
        if self._state == "drawer":
            self.hide()
        else:
            self.show_drawer()

    def _current_pin_payload(self) -> dict[str, Any]:
        if self._active_tab == "recipes":
            return self.recipe_view.get_pin_payload()
        if self._active_tab == "crops":
            return self.crop_view.get_pin_payload()
        if self._active_tab == "creatures":
            return self.creature_view.get_pin_payload()
        if self._active_tab == "community":
            return self.community_view.get_pin_payload()
        if self._active_tab == "translate":
            return self.translator_view.get_pin_payload()
        return self.flower_view.get_pin_payload()

    def pin_payload(self, payload: dict[str, Any]) -> None:
        if self._destroyed:
            return
        self._last_pin_payload = payload
        self.window.withdraw()
        self.reticle.hide()
        self.pin_card.show(payload)
        self._state = "pin"
        self._start_topmost_guard()

    def toggle_pin(self) -> None:
        if self._state == "pin":
            self.show_drawer()
        else:
            payload = self._current_pin_payload()
            self.pin_payload(payload)

    def start_grid_scan(self, species_key: str | None = None, rows: int = 3, cols: int = 3) -> None:
        if self._destroyed:
            return
        self.window.withdraw()
        self.pin_card.hide()
        self.reticle.show(species_key=species_key or self.flower_view._species_key, rows=rows, cols=cols)
        self._state = "reticle"
        self._start_topmost_guard()

    def _on_grid_capture_done(self, bbox: tuple[int, int, int, int], species_key: str, rows: int, cols: int) -> None:
        if self._destroyed:
            return
        try:
            result: GridScanResult = self.grid_scanner.scan_grid_bbox(bbox, species_key, rows=rows, cols=cols)
            self.flower_view.apply_scan_result(result)
            self.switch_tab("flowers")
            self._status_var.set("✓ Đã quét luống hoa & dự báo hoa mọc (bấm ô viền vàng nếu cần chỉnh).")
        except Exception as exc:
            self._status_var.set(f"⚠ Không thể quét màn hình: {exc}")
        self.show_drawer()

    def run_ocr_scan(self) -> None:
        """One-shot OCR scan of the active game screen to jump to matching recipe/flower/crop."""
        if self._destroyed:
            return
        if self._state in ("drawer", "pin", "reticle"):
            self.window.withdraw()
            self.pin_card.hide()
            self.reticle.hide()
            self.window.update()
        try:
            match: OcrMatchResult | None = self.ocr_scanner.scan_screen(bbox=None)
            if match is None:
                self._status_var.set("ℹ Chưa nhận diện được tên món/hoa/cây rõ ràng trên màn hình.")
            elif match.domain == "recipe":
                self.recipe_view.select_recipe_from_external(int(match.item_id))
                self.switch_tab("recipes")
                self._status_var.set(f"✓ OCR khớp món: {match.name_vi} ({int(match.confidence*100)}%)")
            elif match.domain == "flower":
                self.flower_view.select_flower_from_external(int(match.item_id))
                self.switch_tab("flowers")
                self._status_var.set(f"✓ OCR khớp hoa: {match.name_vi} ({int(match.confidence*100)}%)")
            elif match.domain == "crop":
                self.crop_view.select_crop_from_external(str(match.item_id))
                self.switch_tab("crops")
                self._status_var.set(f"✓ OCR khớp cây: {match.name_vi} ({int(match.confidence*100)}%)")
            elif match.domain == "creature":
                self.creature_view.select_creature_from_external(int(match.item_id))
                self.switch_tab("creatures")
                self._status_var.set(f"✓ OCR khớp sinh vật: {match.name_vi} ({int(match.confidence*100)}%)")
        except Exception as exc:
            self._status_var.set(f"⚠ Lỗi quét OCR: {exc}")
        self.show_drawer()

    def clear_translation_bubbles(self) -> None:
        self.spatial_bubbles.clear()
        self._sync_zorder_registrations()
        self._status_var.set("✓ Đã xóa các ô dịch nổi trên màn hình.")

    def _set_translate_progress(self, msg: str) -> None:
        if self._destroyed:
            return
        self._status_var.set(msg)
        if hasattr(self.translator_view, "set_scan_status"):
            self.translator_view.set_scan_status(msg)

    def trigger_screen_translate(self, target_lang: str | None = None, ocr_preset: str | None = None) -> None:
        """Blink-free side-by-side spatial translation (Ctrl+F9).

        Captures the frame in ~50ms and restores the drawer IMMEDIATELY before
        running OCR + RAG/AI translation in a background thread.
        """
        if self._destroyed or self._translate_busy:
            return
        if self.spatial_bubbles.visible and target_lang is None:
            self.clear_translation_bubbles()
            return
        use_target = target_lang or self.translator_view.target_lang
        use_preset = ocr_preset or self.translator_view.ocr_preset
        was_drawer = self._state == "drawer"
        self.spatial_bubbles.clear()
        self._sync_zorder_registrations()

        # Brief ~50ms capture-only blink so the drawer stays visible during OCR & network calls
        captured_img = None
        capture_err: str | None = None
        try:
            if was_drawer:
                self.window.withdraw()
                self.window.update_idletasks()
            captured_img = capture_screen_region(bbox=None, prefer_game_wgc=False)
        except Exception as exc:
            capture_err = str(exc)
        finally:
            if was_drawer and not self._destroyed:
                self.window.deiconify()
                self.window.lift()
                self._state = "drawer"
                self._sync_zorder_registrations()
                self._zorder.sync_now(force=True)

        if capture_err is not None or captured_img is None:
            self._set_translate_progress(f"⚠ Không chụp được màn hình: {capture_err or 'lỗi không xác định'}")
            return

        self._translate_busy = True
        self._set_translate_progress("🔎 Đang đọc chữ trên màn hình (OCR)...")

        def _worker() -> None:
            try:
                blocks = self.screen_text_scanner.scan_image(
                    captured_img,
                    target_lang=use_target,
                    ocr_preset=use_preset,
                )
                if not blocks:
                    self._ui_queue.put(lambda: self._finish_screen_translate([]))
                    return
                count = len(blocks)
                self._ui_queue.put(
                    lambda n=count: self._set_translate_progress(f"⚡ Đang dịch {n} cụm chữ (RAG / AI)...")
                )
                bubbles: list[TranslatedBubble] = self.translator_engine.translate_blocks(
                    blocks, target_lang=use_target
                )
                self._ui_queue.put(lambda b=bubbles: self._finish_screen_translate(b))
            except Exception as exc:
                self._ui_queue.put(lambda e=str(exc): self._fail_screen_translate(e))

        threading.Thread(target=_worker, name="asia-screen-translate", daemon=True).start()

    def _finish_screen_translate(self, bubbles: list[TranslatedBubble], restore_drawer: bool = False) -> None:
        self._translate_busy = False
        if self._destroyed:
            return
        if bubbles:
            self.spatial_bubbles.show_bubbles(bubbles)
            self.translator_view.record_screen_bubbles(bubbles)
            rag_hits = sum(1 for b in bubbles if b.result.provider in ("rag-instant", "cache"))
            ai_hits = sum(1 for b in bubbles if b.result.provider == "gemini")
            parts = [f"{len(bubbles)} ô dịch"]
            if rag_hits:
                parts.append(f"{rag_hits} tức thì")
            if ai_hits:
                parts.append(f"{ai_hits} AI")
            self._set_translate_progress(f"✓ Đã hiện {' · '.join(parts)} ({HOTKEY_TRANSLATE_LABEL} để xóa).")
            self._start_topmost_guard()
        else:
            self._set_translate_progress("ℹ Không phát hiện chữ nước ngoài nào khác ngôn ngữ đích.")
        if restore_drawer and self._state != "drawer":
            self.show_drawer()
        else:
            self._sync_zorder_registrations()
            self._zorder.sync_now(force=True)

    def _fail_screen_translate(self, error_msg: str, restore_drawer: bool = False) -> None:
        self._translate_busy = False
        if self._destroyed:
            return
        self._set_translate_progress(f"⚠ Lỗi quét dịch màn hình: {error_msg}")
        if restore_drawer and self._state != "drawer":
            self.show_drawer()

    def trigger_quick_scan(self) -> None:
        if self._active_tab == "flowers":
            self.start_grid_scan(self.flower_view._species_key, self.flower_view._grid_size, self.flower_view._grid_size)
        else:
            self.run_ocr_scan()

    def quit_app(self) -> None:
        """Fully shut down the Guide Overlay (and exit standalone process if bound)."""
        if self._destroyed:
            return
        self.destroy()
        if self._on_exit is not None:
            try:
                self._on_exit()
            except tk.TclError:
                pass

    def set_theme(self, theme: str) -> None:
        if self._destroyed:
            return
        self.theme = str(theme or "dark")
        p = resolve_guide_palette(self.theme)
        self.palette = p
        self._outer.configure(bg=p.window_bg, highlightbackground=p.accent)
        self._titlebar.configure(bg=p.header_bg)
        self._title_lbl.configure(bg=p.header_bg, fg=p.accent)
        self._btn_quit.configure(bg=p.header_bg, fg=p.danger, activebackground=p.danger, activeforeground="#ffffff")
        self._btn_hide.configure(bg=p.header_bg, fg=p.muted, activebackground=p.surface_alt, activeforeground=p.fg)
        self._btn_pin.configure(bg=p.header_bg, fg=p.fg, activebackground=p.surface_alt, activeforeground=p.fg)
        self._btn_scan.configure(bg=p.header_bg, fg=p.fg, activebackground=p.surface_alt, activeforeground=p.fg)
        self._tab_bar.configure(bg=p.header_bg)
        self._fullscreen_hint_lbl.configure(bg=p.warn_bg, fg=p.warn_fg)
        self._tab_host.configure(bg=p.window_bg)
        self._status_lbl.configure(bg=p.header_bg, fg=p.muted)
        self.flower_view.apply_theme(p)
        self.recipe_view.apply_theme(p)
        self.crop_view.apply_theme(p)
        self.creature_view.apply_theme(p)
        self.community_view.apply_theme(p)
        self.translator_view.apply_theme(p)
        self.pin_card.set_theme(self.theme)
        self.reticle.set_theme(self.theme)
        self.spatial_bubbles.set_theme(self.theme)
        self.switch_tab(self._active_tab)

    def destroy(self) -> None:
        if self._destroyed:
            return
        self._destroyed = True
        self._state = "hidden"
        self._stop_topmost_guard()
        for k in ("reticle", "drawer", "spatial_bubbles", "pin_card"):
            self._zorder.unregister(k)
        if self._pump_job is not None:
            try:
                self.master.after_cancel(self._pump_job)
            except tk.TclError:
                pass
            self._pump_job = None
        if self.hotkeys is not None:
            self.hotkeys.stop()
            self.hotkeys = None
        self.screen_text_scanner.release()
        self.icons.clear()
        for win in (self.pin_card, self.reticle, self.spatial_bubbles):
            win.destroy()
        try:
            self.window.destroy()
        except tk.TclError:
            pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pep-hud-guide",
        description="PEP-HUD Read-Only Floating Guide Overlay (Flowers, Recipes, Special Crops & Screen Scan)",
    )
    parser.add_argument("--theme", choices=("dark", "light"), default="dark", help="overlay color theme")
    parser.add_argument(
        "--tab",
        choices=("flowers", "recipes", "crops", "creatures", "community", "translate"),
        default="flowers",
        help="initial tab",
    )
    parser.add_argument("--smoke-seconds", type=float, default=0.0, help="auto-exit after N seconds (for tests)")
    parser.add_argument(
        "--no-hotkeys",
        action="store_true",
        help=f"disable global {HOTKEY_DRAWER_LABEL}/{HOTKEY_PIN_LABEL}/{HOTKEY_SCAN_LABEL}/{HOTKEY_TRANSLATE_LABEL} hotkeys",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(list(sys.argv[1:] if argv is None else argv))
    root = tk.Tk()
    root.withdraw()
    ctrl = GuideOverlayController(
        root,
        theme=args.theme,
        enable_hotkeys=not args.no_hotkeys,
        on_exit=root.quit,
    )
    ctrl.switch_tab(args.tab)
    ctrl.show_drawer()

    if args.smoke_seconds > 0:
        ms = max(200, int(args.smoke_seconds * 1000))
        # Cycle through all 6 tabs and pin card to smoke-check all views before exiting.
        root.after(max(100, ms // 7), lambda: ctrl.switch_tab("recipes"))
        root.after(max(140, (ms * 2) // 7), lambda: ctrl.switch_tab("crops"))
        root.after(max(180, (ms * 3) // 7), lambda: ctrl.switch_tab("creatures"))
        root.after(max(220, (ms * 4) // 7), lambda: ctrl.switch_tab("community"))
        root.after(max(260, (ms * 5) // 7), lambda: ctrl.switch_tab("translate"))
        root.after(max(300, (ms * 6) // 7), lambda: ctrl.toggle_pin())
        root.after(ms, lambda: (ctrl.destroy(), root.quit()))
    try:
        root.mainloop()
    finally:
        ctrl.destroy()
        try:
            root.destroy()
        except tk.TclError:
            pass
    return 0


__all__ = ["GuideOverlayController", "build_parser", "main"]


if __name__ == "__main__":
    raise SystemExit(main())
