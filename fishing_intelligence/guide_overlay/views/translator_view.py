# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tab 6: Asia Spatial AI Translator — RAG instant phrases, live scan progress & 9–11pt UI."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from typing import Any, Callable

from ..models import GlossaryTermEntry, TranslatedBubble, TranslationResult
from ..screen_text_scanner import OCR_PRESET_LABELS
from ..translator_engine import AsiaTranslationEngine, LANG_FLAGS, LANG_LABELS
from .window import (
    GuidePalette,
    bind_canvas_mousewheel,
    cancel_debounced,
    schedule_debounced,
    style_option_menu,
)


_REPLY_LANGS: tuple[tuple[str, str], ...] = (
    ("zh-CN", "🇨🇳 简"),
    ("zh-TW", "🇹🇼 繁"),
    ("ja", "🇯🇵 日"),
    ("ko", "🇰🇷 한"),
    ("th", "🇹🇭 ไทย"),
    ("id", "🇮🇩 ID"),
    ("en", "🇬🇧 EN"),
)


class TranslatorGuideView(tk.Frame):
    """Readable Asia Translator tab with RAG fast-path, pre-translated phrases & 8-lang glossary."""

    def __init__(
        self,
        parent: tk.Misc,
        engine: AsiaTranslationEngine,
        palette: GuidePalette,
        *,
        on_pin_payload: Callable[[dict[str, Any]], None],
        on_request_screen_translate: Callable[[str, str], None],
        on_clear_bubbles: Callable[[], None],
    ) -> None:
        super().__init__(parent, bg=palette.window_bg, bd=0, highlightthickness=0)
        self.engine = engine
        self.palette = palette
        self._on_pin = on_pin_payload
        self._on_scan = on_request_screen_translate
        self._on_clear = on_clear_bubbles

        self._subtab = "translate"  # "translate" | "phrases" | "glossary"
        self._show_key_box = False
        self._translating = False
        self._reply_queue: queue.Queue[TranslationResult] = queue.Queue()
        self._poll_job: str | None = None
        self._phrase_job: str | None = None
        self._glossary_job: str | None = None

        langs = self.engine.list_languages()
        self._lang_label_to_code = {f"{r['flag']} {r['label']}": r["code"] for r in langs}
        self._lang_code_to_label = {r["code"]: f"{r['flag']} {r['label']}" for r in langs}
        cur_target = str(engine.settings.get("target_lang") or "vi")
        self._target_var = tk.StringVar(value=self._lang_code_to_label.get(cur_target, "🇻🇳 Tiếng Việt"))

        self._preset_label_to_key = {lbl: k for k, lbl in OCR_PRESET_LABELS}
        self._preset_key_to_label = {k: lbl for k, lbl in OCR_PRESET_LABELS}
        cur_preset = str(engine.settings.get("ocr_preset") or "cjk")
        self._preset_var = tk.StringVar(value=self._preset_key_to_label.get(cur_preset, OCR_PRESET_LABELS[0][1]))

        self._reply_lang = str(engine.settings.get("reply_lang") or "zh-CN")
        self._tone_var = tk.StringVar(value=str(engine.settings.get("tone") or "cozy"))
        self._reply_input_var = tk.StringVar(value="")
        self._api_key_var = tk.StringVar(value=str(engine.settings.get("gemini_api_key") or ""))
        self._status_var = tk.StringVar(value=self._default_status())
        self._last_reply: TranslationResult | None = None
        self._history: list[TranslatedBubble] = []

        self._phrase_cat_var = tk.StringVar(value="Tất cả")
        self._phrase_lang_var = tk.StringVar(value=self._reply_lang)
        self._phrase_query_var = tk.StringVar(value="")
        self._show_all_phrases = False

        self._glossary_query_var = tk.StringVar(value="")
        self._selected_term: GlossaryTermEntry | None = None

        self._build_shell()
        self._phrase_query_var.trace_add("write", self._on_phrase_query_changed)
        self._glossary_query_var.trace_add("write", self._on_glossary_query_changed)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self._render_subtab()

    def _on_phrase_query_changed(self, *_args: Any) -> None:
        if self._subtab == "phrases":
            self._show_all_phrases = False
            schedule_debounced(self, "_phrase_job", 150, self._render_subtab)

    def _on_glossary_query_changed(self, *_args: Any) -> None:
        if self._subtab == "glossary":
            self._selected_term = None
            schedule_debounced(self, "_glossary_job", 150, self._render_subtab)

    def _default_status(self) -> str:
        corpus_n = self.engine.rag.corpus_size
        if self.engine.has_gemini_key:
            return f"🤖 AI Gemini + ⚡ RAG ({corpus_n} mẫu sẵn) · phản hồi tức thì"
        return f"⚡ Google + RAG ({corpus_n} mẫu sẵn) · thêm AI Key nếu cần"

    def set_scan_status(self, message: str) -> None:
        """Live progress feedback updated by GuideOverlayController during blink-free scan."""
        self._status_var.set(str(message or ""))

    @property
    def target_lang(self) -> str:
        return self._lang_label_to_code.get(self._target_var.get(), "vi")

    @property
    def ocr_preset(self) -> str:
        return self._preset_label_to_key.get(self._preset_var.get(), "cjk")

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        cancel_debounced(self, "_phrase_job")
        cancel_debounced(self, "_glossary_job")
        if self._poll_job is not None:
            try:
                self.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None

    def _build_shell(self) -> None:
        p = self.palette
        self._nav_bar = tk.Frame(self, bg=p.window_bg, padx=8, pady=5)
        self._nav_bar.pack(fill="x")
        self._nav_btns: dict[str, tk.Button] = {}
        for key, label in (("translate", "💬 Phiên dịch"), ("phrases", "⚡ Câu nhanh"), ("glossary", "📖 Thuật ngữ")):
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

    def record_screen_bubbles(self, bubbles: list[TranslatedBubble]) -> None:
        if not bubbles:
            return
        self._history = (list(bubbles) + self._history)[:12]
        if self._subtab == "translate":
            self._render_subtab()

    def get_pin_payload(self) -> dict[str, Any]:
        if self._last_reply is not None and self._last_reply.translated_text:
            fl = LANG_FLAGS.get(self._last_reply.target_lang, "🌐")
            lines = [f"{fl} {self._last_reply.translated_text}"]
            if self._last_reply.back_translation:
                lines.append(f"🔁 {self._last_reply.back_translation}")
            return {"title": "🌐 Bản dịch trả lời", "subtitle": "Ctrl+F9 quét dịch màn hình", "lines": tuple(lines)}
        if self._history:
            lines = tuple(
                f"{LANG_FLAGS.get(b.result.source_lang, '🌐')} {b.result.translated_text[:52]}"
                for b in self._history[:4]
            )
            return {"title": "🌐 Lịch sử dịch Asia", "subtitle": "Ctrl+F9 quét · F9 mở khóa", "lines": lines}
        return {
            "title": "🌐 Dịch Asia (AI + RAG)",
            "subtitle": "Bấm Ctrl+F9 để quét chữ nước ngoài",
            "lines": (f"• {self.engine.rag.corpus_size} mẫu câu RAG dịch sẵn", "• 2,400+ thuật ngữ Gameta"),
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
        if self._subtab == "translate":
            self._render_translate_tab()
        elif self._subtab == "phrases":
            self._render_phrases_tab()
        else:
            self._render_glossary_tab()

    def _render_translate_tab(self) -> None:
        p = self.palette
        # 1. Screen scan controls card
        sc = tk.Frame(self._body, bg=p.surface, padx=10, pady=8, highlightbackground=p.border, highlightthickness=1)
        sc.pack(fill="x", pady=(0, 6))

        row1 = tk.Frame(sc, bg=p.surface)
        row1.pack(fill="x", pady=(0, 6))
        tk.Label(row1, text="Đích:", bg=p.surface, fg=p.muted, font=(p.font_family, 9)).pack(side="left")
        t_opt = tk.OptionMenu(
            row1,
            self._target_var,
            *self._lang_label_to_code.keys(),
            command=lambda _v: self.engine.update_settings(target_lang=self.target_lang),
        )
        style_option_menu(t_opt, p, font_size=9, width=12)
        t_opt.pack(side="left", padx=(3, 8))

        tk.Label(row1, text="OCR:", bg=p.surface, fg=p.muted, font=(p.font_family, 9)).pack(side="left")
        p_opt = tk.OptionMenu(
            row1,
            self._preset_var,
            *(lbl for _k, lbl in OCR_PRESET_LABELS),
            command=lambda _v: self.engine.update_settings(ocr_preset=self.ocr_preset),
        )
        style_option_menu(p_opt, p, font_size=9, width=13)
        p_opt.pack(side="left", padx=(3, 0))

        row2 = tk.Frame(sc, bg=p.surface)
        row2.pack(fill="x")
        tk.Button(
            row2,
            text="📷 Quét Dịch (Ctrl+F9)",
            command=lambda: self._on_scan(self.target_lang, self.ocr_preset),
            bg=p.accent,
            fg=p.accent_fg,
            bd=0,
            padx=12,
            pady=6,
            font=(p.font_family, 10, "bold"),
            cursor="hand2",
        ).pack(side="left", padx=(0, 5))
        tk.Button(
            row2,
            text="🧹 Xóa",
            command=self._on_clear,
            bg=p.surface_alt,
            fg=p.fg,
            bd=0,
            padx=8,
            pady=6,
            font=(p.font_family, 9, "bold"),
            cursor="hand2",
        ).pack(side="left", padx=(0, 5))
        tk.Button(
            row2,
            text="⚙ AI Key",
            command=self._toggle_key_box,
            bg=p.ok_bg if self.engine.has_gemini_key else p.surface_alt,
            fg=p.ok_fg if self.engine.has_gemini_key else p.fg,
            bd=0,
            padx=8,
            pady=6,
            font=(p.font_family, 9, "bold"),
            cursor="hand2",
        ).pack(side="right")

        if self._show_key_box:
            kf = tk.Frame(sc, bg=p.surface_alt, padx=8, pady=6)
            kf.pack(fill="x", pady=(6, 0))
            tk.Label(
                kf,
                text="Gemini API Key (lưu cục bộ ./data/, hiểu slang/Gen Z cực chuẩn):",
                bg=p.surface_alt, fg=p.muted, font=(p.font_family, 9), anchor="w", wraplength=380,
            ).pack(fill="x", pady=(0, 3))
            ke = tk.Entry(
                kf, textvariable=self._api_key_var, show="•", bg=p.surface, fg=p.fg,
                insertbackground=p.fg, relief="flat", highlightbackground=p.border, highlightthickness=1,
                font=(p.font_family, 9),
            )
            ke.pack(side="left", fill="x", expand=True, ipady=3, padx=(0, 4))
            tk.Button(
                kf, text="Lưu", command=self._save_api_key, bg=p.accent, fg=p.accent_fg,
                bd=0, padx=9, pady=4, font=(p.font_family, 9, "bold"), cursor="hand2",
            ).pack(side="left", padx=(0, 3))
            tk.Button(
                kf, text="Xóa", command=self._clear_api_key, bg=p.surface, fg=p.danger,
                bd=0, padx=8, pady=4, font=(p.font_family, 9), cursor="hand2",
            ).pack(side="left")

        tk.Label(
            sc, textvariable=self._status_var, bg=p.surface, fg=p.accent,
            font=(p.font_family, 9, "bold"), anchor="w", wraplength=395, justify="left",
        ).pack(fill="x", pady=(6, 0))

        # 2. Reply composer (2-way + back-translation)
        rc = tk.Frame(self._body, bg=p.surface, padx=10, pady=8, highlightbackground=p.border, highlightthickness=1)
        rc.pack(fill="x", pady=(0, 6))
        tk.Label(
            rc, text="Soạn câu trả lời (Việt → Asia + Kiểm nghĩa):",
            bg=p.surface, fg=p.accent, font=(p.font_family, 9, "bold"), anchor="w", wraplength=395,
        ).pack(fill="x", pady=(0, 4))

        chips = tk.Frame(rc, bg=p.surface)
        chips.pack(fill="x", pady=(0, 5))
        for code, lbl in _REPLY_LANGS:
            active = code == self._reply_lang
            tk.Button(
                chips, text=lbl,
                command=lambda c=code: self._set_reply_lang(c),
                bg=p.accent if active else p.surface_alt,
                fg=p.accent_fg if active else p.fg,
                bd=0, padx=5, pady=3, font=(p.font_family, 9, "bold" if active else "normal"), cursor="hand2",
            ).pack(side="left", padx=(0, 2))

        in_row = tk.Frame(rc, bg=p.surface)
        in_row.pack(fill="x", pady=(0, 4))
        re_entry = tk.Entry(
            in_row, textvariable=self._reply_input_var, bg=p.surface_alt, fg=p.fg,
            insertbackground=p.fg, relief="flat", highlightbackground=p.border,
            highlightcolor=p.accent, highlightthickness=1, font=(p.font_family, 10),
        )
        re_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 5))
        re_entry.bind("<Return>", lambda _e: self._start_reply_translate())
        tk.Button(
            in_row, text="Dịch", command=self._start_reply_translate,
            bg=p.accent, fg=p.accent_fg, bd=0, padx=12, pady=5,
            font=(p.font_family, 10, "bold"), cursor="hand2",
        ).pack(side="left")

        if self._last_reply is not None and self._last_reply.translated_text:
            res = self._last_reply
            out_box = tk.Frame(rc, bg=p.surface_alt, padx=8, pady=6)
            out_box.pack(fill="x", pady=(3, 0))
            fl = LANG_FLAGS.get(res.target_lang, "🌐")
            tag = " [⚡RAG]" if res.provider == "rag-instant" else ""
            tk.Label(
                out_box, text=f"{fl}{tag} {res.translated_text}", bg=p.surface_alt, fg=p.fg,
                font=(p.font_family, 10, "bold"), anchor="w", wraplength=300, justify="left",
            ).pack(side="left", fill="x", expand=True)
            tk.Button(
                out_box, text="📋 Copy", command=lambda t=res.translated_text: self._copy_text(t),
                bg=p.accent, fg=p.accent_fg, bd=0, padx=9, pady=4,
                font=(p.font_family, 9, "bold"), cursor="hand2",
            ).pack(side="right", padx=(5, 0))
            if res.back_translation:
                tk.Label(
                    rc, text=f"🔁 Kiểm nghĩa: {res.back_translation}",
                    bg=p.ok_bg, fg=p.ok_fg, font=(p.font_family, 9), padx=6, pady=3,
                    anchor="w", wraplength=385, justify="left",
                ).pack(fill="x", pady=(4, 0))

        # 3. Featured pre-translated everyday sentences (1-tap copy, 0ms latency)
        feat = self.engine.list_featured_phrases(limit=5)
        if feat:
            fc = tk.Frame(self._body, bg=p.surface, padx=10, pady=8, highlightbackground=p.border, highlightthickness=1)
            fc.pack(fill="x", pady=(0, 6))
            hdr = tk.Frame(fc, bg=p.surface)
            hdr.pack(fill="x", pady=(0, 4))
            tk.Label(
                hdr, text=f"⚡ Câu thông dụng dịch sẵn ({LANG_FLAGS.get(self._reply_lang, '🌐')}):",
                bg=p.surface, fg=p.accent, font=(p.font_family, 9, "bold"), anchor="w",
            ).pack(side="left")
            tk.Button(
                hdr, text="Xem tất cả →", command=lambda: self._switch_subtab("phrases"),
                bg=p.surface_alt, fg=p.fg, bd=0, padx=6, pady=2,
                font=(p.font_family, 9), cursor="hand2",
            ).pack(side="right")
            for qp in feat:
                vi_txt = qp.texts.get("vi", "")
                tr_txt = qp.texts.get(self._reply_lang, vi_txt)
                row = tk.Frame(fc, bg=p.surface_alt, padx=7, pady=5)
                row.pack(fill="x", pady=2)
                left = tk.Frame(row, bg=p.surface_alt)
                left.pack(side="left", fill="x", expand=True)
                tk.Label(
                    left, text=vi_txt, bg=p.surface_alt, fg=p.fg,
                    font=(p.font_family, 9, "bold"), anchor="w", wraplength=295, justify="left",
                ).pack(fill="x")
                tk.Label(
                    left, text=tr_txt, bg=p.surface_alt, fg=p.muted,
                    font=(p.font_family, 9), anchor="w", wraplength=295, justify="left",
                ).pack(fill="x")
                tk.Button(
                    row, text="📋", command=lambda t=tr_txt: self._copy_text(t),
                    bg=p.accent, fg=p.accent_fg, bd=0, padx=8, pady=4,
                    font=(p.font_family, 9, "bold"), cursor="hand2",
                ).pack(side="right", padx=(5, 0))

        # 4. Latest 3 screen translations
        if self._history:
            hc = tk.Frame(self._body, bg=p.surface, padx=10, pady=8, highlightbackground=p.border, highlightthickness=1)
            hc.pack(fill="x")
            tk.Label(
                hc, text=f"Vừa quét gần đây ({min(3, len(self._history))}/{len(self._history)}):",
                bg=p.surface, fg=p.accent, font=(p.font_family, 9, "bold"), anchor="w",
            ).pack(fill="x", pady=(0, 3))
            for b in self._history[:3]:
                item = tk.Frame(hc, bg=p.surface_alt, padx=7, pady=5)
                item.pack(fill="x", pady=2)
                fl = LANG_FLAGS.get(b.result.source_lang, "🌐")
                ptag = " [⚡RAG]" if b.result.provider == "rag-instant" else (" [AI]" if b.result.provider == "gemini" else "")
                tk.Label(
                    item, text=f"{fl}{ptag} {b.result.source_text}", bg=p.surface_alt, fg=p.muted,
                    font=(p.font_family, 9), anchor="w", wraplength=375, justify="left",
                ).pack(fill="x")
                tk.Label(
                    item, text=f"→ {b.result.translated_text}", bg=p.surface_alt, fg=p.fg,
                    font=(p.font_family, 10, "bold"), anchor="w", wraplength=375, justify="left",
                ).pack(fill="x")

    def _toggle_key_box(self) -> None:
        self._show_key_box = not self._show_key_box
        self._render_subtab()

    def _save_api_key(self) -> None:
        key = self._api_key_var.get().strip()
        self.engine.update_settings(gemini_api_key=key)
        self._show_key_box = False
        self._status_var.set(self._default_status())
        self._render_subtab()

    def _clear_api_key(self) -> None:
        self._api_key_var.set("")
        self.engine.update_settings(gemini_api_key="")
        self._status_var.set(self._default_status())
        self._render_subtab()

    def _set_reply_lang(self, code: str) -> None:
        self._reply_lang = code
        self._phrase_lang_var.set(code)
        self.engine.update_settings(reply_lang=code)
        self._render_subtab()

    def _start_reply_translate(self) -> None:
        txt = self._reply_input_var.get().strip()
        if not txt or self._translating:
            return
        self._translating = True
        self._status_var.set(f"⏳ Đang dịch sang {LANG_LABELS.get(self._reply_lang, self._reply_lang)} (RAG/AI)...")
        reply_lang = self._reply_lang
        tone = self._tone_var.get()

        def _worker() -> None:
            res = self.engine.translate_reply_with_backcheck(txt, source_lang="vi", reply_lang=reply_lang, tone=tone)
            self._reply_queue.put(res)

        threading.Thread(target=_worker, name="asia-reply-translate", daemon=True).start()
        try:
            self._poll_job = self.after(120, self._poll_reply_queue)
        except tk.TclError:
            self._poll_job = None
            self._translating = False

    def _poll_reply_queue(self) -> None:
        self._poll_job = None
        if not self.winfo_exists():
            self._translating = False
            return
        try:
            res = self._reply_queue.get_nowait()
        except queue.Empty:
            try:
                self._poll_job = self.after(140, self._poll_reply_queue)
            except tk.TclError:
                self._poll_job = None
                self._translating = False
            return
        self._translating = False
        self._last_reply = res
        lbl = "RAG tức thì (<5ms)" if res.provider == "rag-instant" else res.provider
        self._status_var.set(f"✓ Đã dịch qua {lbl} — bấm Copy để dán vào game!")
        if self._subtab == "translate":
            self._render_subtab()

    def _render_phrases_tab(self) -> None:
        p = self.palette
        sbar = tk.Frame(self._body, bg=p.window_bg, pady=2)
        sbar.pack(fill="x", pady=(0, 4))
        pe = tk.Entry(
            sbar, textvariable=self._phrase_query_var, bg=p.surface, fg=p.fg,
            insertbackground=p.fg, relief="flat", highlightbackground=p.border,
            highlightcolor=p.accent, highlightthickness=1, font=(p.font_family, 10),
        )
        pe.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))
        cats = self.engine.list_quick_phrase_categories()
        c_opt = tk.OptionMenu(
            sbar, self._phrase_cat_var, *cats,
            command=lambda _v: (setattr(self, "_show_all_phrases", False), self._render_subtab()),
        )
        style_option_menu(c_opt, p, font_size=9, width=13)
        c_opt.pack(side="right")

        lrow = tk.Frame(self._body, bg=p.window_bg, pady=2)
        lrow.pack(fill="x", pady=(0, 5))
        cur_pl = self._phrase_lang_var.get()
        for code, lbl in _REPLY_LANGS:
            active = code == cur_pl
            tk.Button(
                lrow, text=lbl,
                command=lambda c=code: (self._phrase_lang_var.set(c), self._render_subtab()),
                bg=p.accent if active else p.surface_alt,
                fg=p.accent_fg if active else p.fg,
                bd=0, padx=5, pady=3, font=(p.font_family, 9, "bold" if active else "normal"), cursor="hand2",
            ).pack(side="left", padx=(0, 2))

        query = self._phrase_query_var.get().strip()
        all_items = self.engine.search_quick_phrases(query, category=self._phrase_cat_var.get(), limit=180)
        cap = len(all_items) if self._show_all_phrases else (12 if query else 6)
        shown = all_items[:cap]
        hint = (
            f"Tìm thấy {len(all_items)} mẫu câu:"
            if query
            else f"Mẫu câu tiêu biểu ({len(shown)}/{len(all_items)}) · gõ từ khóa để tìm trong kho dịch sẵn"
        )
        tk.Label(
            self._body, text=hint, bg=p.window_bg, fg=p.muted,
            font=(p.font_family, 9), anchor="w", wraplength=405,
        ).pack(fill="x", pady=(0, 4))

        target_code = self._phrase_lang_var.get()
        for qp in shown:
            vi_txt = qp.texts.get("vi", "")
            tr_txt = qp.texts.get(target_code, vi_txt)
            card = tk.Frame(self._body, bg=p.surface, padx=10, pady=6, highlightbackground=p.border, highlightthickness=1)
            card.pack(fill="x", pady=(0, 4))
            left = tk.Frame(card, bg=p.surface)
            left.pack(side="left", fill="x", expand=True)
            tk.Label(
                left, text=vi_txt, bg=p.surface, fg=p.muted,
                font=(p.font_family, 9), anchor="w", wraplength=295, justify="left",
            ).pack(fill="x")
            tk.Label(
                left, text=tr_txt, bg=p.surface, fg=p.fg,
                font=(p.font_family, 10, "bold"), anchor="w", wraplength=295, justify="left",
            ).pack(fill="x")
            tk.Button(
                card, text="📋 Copy", command=lambda t=tr_txt: self._copy_text(t),
                bg=p.surface_alt, fg=p.fg, bd=0, padx=8, pady=5,
                font=(p.font_family, 9, "bold"), cursor="hand2",
            ).pack(side="right", padx=(5, 0))

        if len(all_items) > len(shown):
            tk.Button(
                self._body,
                text=f"▾ Xem thêm ({len(all_items) - len(shown)} câu nữa)",
                command=lambda: (setattr(self, "_show_all_phrases", True), self._render_subtab()),
                bg=p.surface_alt, fg=p.fg, bd=0, padx=10, pady=6,
                font=(p.font_family, 9, "bold"), cursor="hand2",
            ).pack(fill="x", pady=(2, 4))

    def _render_glossary_tab(self) -> None:
        p = self.palette
        bar = tk.Frame(self._body, bg=p.window_bg, pady=2)
        bar.pack(fill="x", pady=(0, 5))
        e = tk.Entry(
            bar, textvariable=self._glossary_query_var, bg=p.surface, fg=p.fg,
            insertbackground=p.fg, relief="flat", highlightbackground=p.border,
            highlightcolor=p.accent, highlightthickness=1, font=(p.font_family, 10),
        )
        e.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 5))
        e.bind("<Return>", lambda _e: self._render_subtab())
        tk.Button(
            bar, text="Tìm", command=self._render_subtab, bg=p.accent, fg=p.accent_fg,
            bd=0, padx=10, pady=5, font=(p.font_family, 9, "bold"), cursor="hand2",
        ).pack(side="left")

        if self._selected_term is not None:
            self._render_glossary_detail(self._selected_term)
            return

        query = self._glossary_query_var.get().strip()
        limit = 10 if query else 5
        hits = self.engine.search_glossary(query, limit=limit)
        hint = (
            f"Tìm thấy {len(hits)} thuật ngữ khớp (bấm để xem đủ 8 ngôn ngữ):"
            if query
            else f"Gợi ý nhanh (5/{len(self.engine.repo.glossary_terms)} thuật ngữ Gameta) · gõ từ khóa để tra cứu"
        )
        tk.Label(
            self._body, text=hint, bg=p.window_bg, fg=p.muted,
            font=(p.font_family, 9), anchor="w", wraplength=405,
        ).pack(fill="x", pady=(0, 5))

        preview_lang = self._reply_lang if self._reply_lang != "vi" else "zh-CN"
        for entry in hits:
            card = tk.Frame(
                self._body, bg=p.surface, padx=10, pady=7,
                highlightbackground=p.border, highlightthickness=1, cursor="hand2",
            )
            card.pack(fill="x", pady=(0, 4))
            info = tk.Frame(card, bg=p.surface, cursor="hand2")
            info.pack(side="left", fill="x", expand=True)
            vi_lbl = tk.Label(
                info, text=f"🇻🇳 {entry.names.get('vi', '')}", bg=p.surface, fg=p.fg,
                font=(p.font_family, 10, "bold"), anchor="w", cursor="hand2",
            )
            vi_lbl.pack(fill="x")
            alt_val = entry.names.get(preview_lang) or entry.names.get("en") or ""
            alt_lbl = tk.Label(
                info, text=f"{LANG_FLAGS.get(preview_lang, '🌐')} {alt_val}",
                bg=p.surface, fg=p.muted, font=(p.font_family, 9), anchor="w", cursor="hand2",
            )
            alt_lbl.pack(fill="x")
            arr = tk.Label(card, text="8 ngôn ngữ →", bg=p.surface, fg=p.accent, font=(p.font_family, 9, "bold"), cursor="hand2")
            arr.pack(side="right", padx=(4, 0))
            for w in (card, info, vi_lbl, alt_lbl, arr):
                w.bind("<Button-1>", lambda _e, ent=entry: self._open_term(ent))

    def _open_term(self, entry: GlossaryTermEntry) -> None:
        self._selected_term = entry
        self._render_subtab()

    def _render_glossary_detail(self, entry: GlossaryTermEntry) -> None:
        p = self.palette
        tk.Button(
            self._body, text="← Quay lại danh sách",
            command=lambda: (setattr(self, "_selected_term", None), self._render_subtab()),
            bg=p.surface_alt, fg=p.fg, bd=0, padx=10, pady=5,
            font=(p.font_family, 9, "bold"), anchor="w", cursor="hand2",
        ).pack(fill="x", pady=(0, 6))

        card = tk.Frame(self._body, bg=p.surface, padx=12, pady=10, highlightbackground=p.accent, highlightthickness=1)
        card.pack(fill="x", pady=(0, 6))
        tk.Label(
            card, text=f"🇻🇳 {entry.names.get('vi', '')}", bg=p.surface, fg=p.accent,
            font=(p.font_family, 11, "bold"), anchor="w",
        ).pack(fill="x", pady=(0, 6))
        for code in ("zh-CN", "zh-TW", "ja", "ko", "th", "id", "en"):
            val = entry.names.get(code)
            if not val:
                continue
            row = tk.Frame(card, bg=p.surface_alt, padx=8, pady=5)
            row.pack(fill="x", pady=2)
            tk.Label(
                row, text=f"{LANG_FLAGS.get(code, '')} {val}", bg=p.surface_alt, fg=p.fg,
                font=(p.font_family, 10), anchor="w", wraplength=295, justify="left",
            ).pack(side="left", fill="x", expand=True)
            tk.Button(
                row, text="Copy", command=lambda t=val: self._copy_text(t),
                bg=p.accent, fg=p.accent_fg, bd=0, padx=8, pady=3,
                font=(p.font_family, 9, "bold"), cursor="hand2",
            ).pack(side="right")

    def _copy_text(self, text: str) -> None:
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self._status_var.set(f"✓ Đã copy: {text[:36]}")
        except tk.TclError:
            self._status_var.set("⚠ Không thể truy cập clipboard")

    def apply_theme(self, palette: GuidePalette) -> None:
        self.palette = palette
        self.configure(bg=palette.window_bg)
        self._nav_bar.configure(bg=palette.window_bg)
        self._wrap.configure(bg=palette.window_bg)
        self._canvas.configure(bg=palette.window_bg)
        self._body.configure(bg=palette.window_bg)
        self._render_subtab()
