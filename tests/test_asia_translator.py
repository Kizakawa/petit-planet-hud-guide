# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""100% offline/mocked unit tests for the Asia Spatial AI Translator."""

from __future__ import annotations

import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from fishing_intelligence.guide_overlay import (
    AsiaTranslationEngine,
    GuideOverlayController,
    GuideRepository,
    get_default_repository,
)
from fishing_intelligence.guide_overlay.hotkeys import HOTKEY_TRANSLATE_LABEL
from fishing_intelligence.guide_overlay.models import DetectedTextBlock, TranslatedBubble, TranslationResult
from fishing_intelligence.guide_overlay.screen_text_scanner import cluster_ocr_boxes
from fishing_intelligence.guide_overlay.translator_engine import detect_text_language, should_skip_for_target
from fishing_intelligence.guide_overlay.views.spatial_bubbles import compute_bubble_layout
from fishing_intelligence.guide_overlay.views.window import resolve_guide_palette


class AsiaTranslatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo: GuideRepository = get_default_repository()

    def test_gameta_8lang_glossary_and_new_gift_code(self) -> None:
        self.assertGreaterEqual(len(self.repo.glossary_terms), 2200)
        neighbors = [t for t in self.repo.glossary_terms if t.category == "neighbors"]
        self.assertEqual(len(neighbors), 16)
        # Ensure localized official names exist for CJK/JA/KO/TH
        for nb in neighbors:
            for code in ("vi", "en", "zh-CN", "zh-TW", "ja", "ko", "th", "id"):
                self.assertIn(code, nb.names, f"Missing {code} for neighbor {nb.term_id}")

        self.assertGreaterEqual(len(self.repo.slang_entries), 120)
        self.assertGreaterEqual(len(self.repo.quick_phrases), 25)
        self.assertTrue(any(c.code == "QB6TGE3Q4R4V" for c in self.repo.active_codes))
        self.assertEqual(HOTKEY_TRANSLATE_LABEL, "Ctrl+F9")

    def test_language_detection_and_target_skip_filter(self) -> None:
        self.assertEqual(detect_text_language("你好呀，互浇花吧"), "zh-CN")
        self.assertEqual(detect_text_language("謝謝你的禮物"), "zh-TW")
        self.assertEqual(detect_text_language("こんにちは、水やりお願いします"), "ja")
        self.assertEqual(detect_text_language("안녕하세요 물주기 ㄱㅅ"), "ko")
        self.assertEqual(detect_text_language("สวัสดี ช่วยรดน้ำหน่อย 555"), "th")
        self.assertEqual(detect_text_language("Yuk mabar siram bunga wkwk"), "id")
        self.assertEqual(detect_text_language("Could you water my flowers tysm"), "en")
        self.assertEqual(detect_text_language("Chào bạn, tưới hoa giúp mình nhé!"), "vi")

        # Skip Vietnamese and pure numbers/UI when target is Vietnamese
        self.assertTrue(should_skip_for_target("Chào bạn nhé!", "vi"))
        self.assertTrue(should_skip_for_target("12345", "vi"))
        self.assertTrue(should_skip_for_target("Lv.6", "vi"))
        self.assertTrue(should_skip_for_target("A", "vi"))
        # Preserve foreign chat and famous numeric gaming slang
        self.assertFalse(should_skip_for_target("666", "vi"))
        self.assertFalse(should_skip_for_target("555", "vi"))
        self.assertFalse(should_skip_for_target("互浇一下吧", "vi"))
        self.assertFalse(should_skip_for_target("ㅋㅋㅋ ㄱㅅ", "vi"))

    def test_slang_and_glossary_matching(self) -> None:
        eng = AsiaTranslationEngine(self.repo)
        zh_slang = eng.extract_slang("666 yyds 互浇", lang_hint="zh-CN")
        terms_found = {s.term for s in zh_slang}
        self.assertIn("yyds", terms_found)
        self.assertIn("互浇", terms_found)
        self.assertIn("666", terms_found)

        ko_slang = eng.extract_slang("ㅋㅋㅋ ㄱㅅ", lang_hint="ko")
        self.assertTrue(any(s.term == "ㅋㅋㅋ" for s in ko_slang))
        self.assertTrue(any(s.term == "ㄱㅅ" for s in ko_slang))

        # Official Gameta neighbor lookup across scripts
        hits = eng.search_glossary("多杰朗")
        self.assertTrue(any(h.names.get("vi") == "Dorjelang" for h in hits))

    def test_hybrid_gemini_primary_gtx_fallback_and_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / "cache.json"
            calls = {"gemini": 0, "gtx": 0}

            def fake_gemini(texts, **kwargs):
                calls["gemini"] += 1
                return [(f"AI:{t}", "zh-CN", "yyds = mãi đỉnh") for t in texts]

            def fake_gtx(text, target, source):
                calls["gtx"] += 1
                return f"GTX:{text}", "zh-CN"

            eng = AsiaTranslationEngine(
                self.repo,
                cache_path=cache_file,
                enable_rag=False,
                gemini_fn=fake_gemini,
                gtx_fn=fake_gtx,
            )
            # Without API key -> uses GTX
            r1 = eng.translate_batch(["互浇花"], target_lang="vi")[0]
            self.assertEqual(r1.provider, "google-gtx")
            self.assertEqual(calls["gtx"], 1)
            self.assertEqual(calls["gemini"], 0)

            # Second identical lookup -> instant cache hit
            r2 = eng.translate_batch(["互浇花"], target_lang="vi")[0]
            self.assertEqual(r2.provider, "cache")
            self.assertEqual(calls["gtx"], 1)

            # With API key -> prefers Gemini batch
            eng.update_settings(gemini_api_key="DUMMY_TEST_KEY")
            r3 = eng.translate_batch(["yyds 666"], target_lang="vi")[0]
            self.assertEqual(r3.provider, "gemini")
            self.assertEqual(calls["gemini"], 1)
            self.assertIn("mãi đỉnh", r3.ai_note)

            # Reply with automatic back-translation
            rep = eng.translate_reply_with_backcheck("Cảm ơn bạn", source_lang="vi", reply_lang="ja")
            self.assertTrue(rep.translated_text.startswith("AI:"))
            self.assertTrue(rep.back_translation.startswith("AI:"))

    def test_rag_instant_slot_few_shot_and_self_learning_memory(self) -> None:
        import time

        with tempfile.TemporaryDirectory() as tmp:
            mem_file = Path(tmp) / "rag-memory.json"
            captured_rag_examples: list[list[tuple[str, str]]] = []
            net_calls = {"gemini": 0, "gtx": 0}

            def fake_gemini(texts, **kwargs):
                net_calls["gemini"] += 1
                captured_rag_examples.append(list(kwargs.get("rag_examples") or ()))
                return [(f"AI:{t}", "zh-CN", "") for t in texts]

            def fake_gtx(text, target, source):
                net_calls["gtx"] += 1
                return f"GTX:{text}", "zh-CN"

            eng = AsiaTranslationEngine(
                self.repo,
                rag_memory_path=mem_file,
                gemini_fn=fake_gemini,
                gtx_fn=fake_gtx,
            )
            self.assertGreaterEqual(eng.rag.corpus_size, 150)

            # 1. Exact/near-match instant RAG fast-path (< 20ms, zero network calls)
            t0 = time.perf_counter()
            r_fast = eng.translate_batch(["可以帮我浇一下花吗？谢谢~"], target_lang="vi")[0]
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self.assertEqual(r_fast.provider, "rag-instant")
            self.assertIn("tưới hoa", r_fast.translated_text.casefold())
            self.assertEqual(net_calls["gtx"], 0)
            self.assertEqual(net_calls["gemini"], 0)
            self.assertLess(elapsed_ms, 50.0)

            # 2. <ITEM> slot template binds official Gameta 8-language neighbor/item terms
            r_slot = eng.translate_batch(["请问你有多余的多杰朗吗？急需~"], target_lang="vi")[0]
            self.assertEqual(r_slot.provider, "rag-instant")
            self.assertIn("Dorjelang", r_slot.translated_text)

            # 3. Novel phrase augments Gemini with retrieved RAG few-shot examples & learns locally
            eng.update_settings(gemini_api_key="DUMMY_RAG_KEY")
            novel = "你好呀今天我的岛上突然多了一只特别奇怪的大企鹅呢"
            r_ai = eng.translate_batch([novel], target_lang="vi")[0]
            self.assertEqual(r_ai.provider, "gemini")
            self.assertEqual(net_calls["gemini"], 1)
            self.assertTrue(len(captured_rag_examples) == 1)
            self.assertTrue(mem_file.is_file())

            # Reloading engine with saved memory resolves the learned sentence via RAG fast-path
            eng2 = AsiaTranslationEngine(
                self.repo,
                rag_memory_path=mem_file,
                gemini_fn=fake_gemini,
                gtx_fn=fake_gtx,
            )
            r_mem = eng2.translate_batch([novel], target_lang="vi")[0]
            self.assertEqual(r_mem.provider, "rag-instant")
            self.assertEqual(r_mem.translated_text, f"AI:{novel}")
            self.assertEqual(net_calls["gemini"], 1)

            # Featured pre-translated everyday sentences ready for 1-tap copy
            featured = eng.list_featured_phrases(limit=6)
            self.assertGreaterEqual(len(featured), 5)

    def test_blink_free_translate_and_zorder_coordinator(self) -> None:
        from unittest.mock import patch
        from PIL import Image
        from fishing_intelligence.guide_overlay.views.window import ZOrderCoordinator

        coord = ZOrderCoordinator()
        root = tk.Tk()
        root.withdraw()
        try:
            w_mgr = tk.Toplevel(root); w_mgr.withdraw()
            w_drw = tk.Toplevel(root); w_drw.withdraw()
            coord.register("manager", w_mgr, 50)
            coord.register("drawer", w_drw, 20)
            self.assertEqual(coord.registered_keys(), ["drawer", "manager"])

            ctrl = GuideOverlayController(root, theme="dark", enable_hotkeys=False, repo=self.repo)
            try:
                ctrl.show_drawer()
                self.assertEqual(ctrl.state, "drawer")
                dummy_img = Image.new("RGB", (320, 180), (40, 40, 40))
                with patch("fishing_intelligence.guide_overlay.controller.capture_screen_region", return_value=dummy_img):
                    with patch.object(ctrl.screen_text_scanner, "scan_image", return_value=[]):
                        ctrl.trigger_screen_translate(target_lang="vi", ocr_preset="cjk")
                        # Immediately after trigger returns, drawer MUST already be restored (not hidden during OCR!)
                        self.assertEqual(ctrl.state, "drawer")
                        self.assertNotEqual(ctrl.window.state(), "withdrawn")
                ctrl.hide()
            finally:
                ctrl.destroy()
        finally:
            root.destroy()

    def test_gemini_failure_falls_back_to_gtx_and_offline_glossary(self) -> None:
        def boom_gemini(*args, **kwargs):
            raise RuntimeError("quota exceeded")

        def fake_gtx(text, target, source):
            return f"FREE:{text}", "zh-CN"

        eng = AsiaTranslationEngine(self.repo, gemini_fn=boom_gemini, gtx_fn=fake_gtx)
        eng.update_settings(gemini_api_key="DUMMY_KEY")
        res = eng.translate_batch(["多杰朗 666"], target_lang="vi")[0]
        self.assertEqual(res.provider, "google-gtx")
        self.assertIn("Dorjelang", res.translated_text)

        def boom_gtx(*args, **kwargs):
            raise OSError("offline")

        def boom_mm(*args, **kwargs):
            raise OSError("offline")

        off_eng = AsiaTranslationEngine(self.repo, gemini_fn=boom_gemini, gtx_fn=boom_gtx, mymemory_fn=boom_mm)
        off_res = off_eng.translate_batch(["多杰朗 666"], target_lang="vi")[0]
        self.assertEqual(off_res.provider, "offline-glossary")
        self.assertIn("Dorjelang", off_res.translated_text)

    def test_ocr_clustering_and_bubble_layout_no_overlap(self) -> None:
        raw = [
            ("你好呀", 0.95, (40, 200, 160, 222)),
            ("可以互浇花吗", 0.93, (42, 226, 190, 248)),
            ("안녕하세요", 0.91, (1180, 210, 1340, 232)),  # near right edge -> flips left
        ]
        blocks = cluster_ocr_boxes(raw)
        self.assertEqual(len(blocks), 2)
        self.assertIn("你好呀", blocks[0].text)
        self.assertIn("可以互浇花吗", blocks[0].text)

        bubbles = [
            TranslatedBubble(
                block=blocks[0],
                result=TranslationResult(blocks[0].text, "Chào bạn, tưới chéo nha?", "zh-CN", "vi", "google-gtx"),
            ),
            TranslatedBubble(
                block=blocks[1],
                result=TranslationResult(blocks[1].text, "Xin chào bạn!", "ko", "vi", "google-gtx"),
            ),
        ]
        placed = compute_bubble_layout(bubbles, screen_rect=(0, 0, 1366, 768))
        self.assertEqual(len(placed), 2)
        self.assertEqual(placed[0].anchor_side, "right")
        self.assertEqual(placed[1].anchor_side, "left")
        # Both placed completely inside screen bounds
        for pl in placed:
            x0, y0, x1, y1 = pl.rect
            self.assertGreaterEqual(x0, 0)
            self.assertGreaterEqual(y0, 0)
            self.assertLessEqual(x1, 1366)
            self.assertLessEqual(y1, 768)

    def test_six_tabs_fit_and_theme_sync_with_spatial_bubbles(self) -> None:
        dark = resolve_guide_palette("dark")
        light = resolve_guide_palette("light")
        dark_only = {dark.window_bg.lower(), dark.header_bg.lower(), dark.surface.lower(), dark.surface_alt.lower()} - {
            light.window_bg.lower(), light.header_bg.lower(), light.surface.lower(), light.surface_alt.lower()
        }

        def _find_stale(widget: tk.Misc, banned: set[str], out: list[str]) -> None:
            try:
                if str(widget.cget("bg")).lower() in banned:
                    out.append(f"{widget.winfo_class()}:{widget}")
            except tk.TclError:
                pass
            if isinstance(widget, tk.OptionMenu):
                try:
                    if str(widget["menu"].cget("bg")).lower() in banned:
                        out.append(f"OptionMenu.menu:{widget}")
                except tk.TclError:
                    pass
            for ch in widget.winfo_children():
                _find_stale(ch, banned, out)

        root = tk.Tk()
        root.withdraw()
        try:
            ctrl = GuideOverlayController(root, theme="dark", enable_hotkeys=False, repo=self.repo)
            try:
                ctrl.show_drawer()
                ctrl.window.update_idletasks()
                tab_w = ctrl._tab_bar.winfo_reqwidth()
                self.assertLessEqual(tab_w, 460, f"6-tab bar too wide ({tab_w}px) for 464px drawer")

                # Exercise all 3 subtabs + spatial bubbles theme sync
                ctrl.switch_tab("translate")
                ctrl.translator_view._switch_subtab("phrases")
                ctrl.translator_view._switch_subtab("glossary")
                ctrl.translator_view._switch_subtab("translate")
                ctrl.set_theme("light")
                stale: list[str] = []
                _find_stale(ctrl.translator_view, dark_only, stale)
                self.assertEqual(stale, [], f"Stale dark widgets in light/translate: {stale}")

                sample_blk = DetectedTextBlock("你好", (20, 20, 80, 42), 0.95, "zh-CN")
                sample_bub = TranslatedBubble(sample_blk, TranslationResult("你好", "Xin chào", "zh-CN", "vi", "google-gtx"))
                ctrl.spatial_bubbles.show_bubbles([sample_bub], screen_rect=(0, 0, 1366, 768))
                self.assertTrue(ctrl.spatial_bubbles.visible)
                self.assertEqual(ctrl.spatial_bubbles.bubble_count, 1)
                ctrl.spatial_bubbles.set_theme("light")
                ctrl.clear_translation_bubbles()
                self.assertFalse(ctrl.spatial_bubbles.visible)
            finally:
                ctrl.destroy()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
