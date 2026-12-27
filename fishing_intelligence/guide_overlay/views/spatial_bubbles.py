# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Side-by-side click-through spatial translation bubbles anchored next to foreign game text."""

from __future__ import annotations

import math
import tkinter as tk
from typing import Sequence

from ..models import BubblePlacement, TranslatedBubble
from ..translator_engine import LANG_FLAGS
from .window import (
    GuidePalette,
    apply_overlay_window_styles,
    get_work_area,
    raise_window_topmost,
    resolve_guide_palette,
)


def _rects_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int], pad: int = 4) -> bool:
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


def _estimate_bubble_size(bubble: TranslatedBubble) -> tuple[int, int]:
    """Estimate compact readable pixel dimensions for a translated bubble card (9.5-10pt)."""
    text = bubble.result.translated_text or bubble.block.text
    note_extra = 1 if (bubble.result.ai_note or bubble.result.slang_notes or bubble.result.matched_terms) else 0
    char_len = max(8, len(text))
    est_w = min(312, max(156, char_len * 8 + 42))
    chars_per_line = max(14, int((est_w - 22) / 7.5))
    lines = max(1, min(6, math.ceil(char_len / chars_per_line)))
    est_h = 22 + lines * 19 + (20 if note_extra else 0)
    return int(est_w), int(est_h)


def compute_bubble_layout(
    bubbles: Sequence[TranslatedBubble],
    screen_rect: tuple[int, int, int, int] = (0, 0, 1366, 768),
    *,
    gap: int = 8,
) -> list[BubblePlacement]:
    """Place each translation bubble cleanly next to its source box without overlap.

    Priority: right -> left -> below -> above, then vertical nudge against placed bubbles.
    """
    sx0, sy0, sx1, sy1 = (int(v) for v in screen_rect)
    margin = 6
    placed_rects: list[tuple[int, int, int, int]] = []
    source_rects = [b.block.bbox for b in bubbles]
    placements: list[BubblePlacement] = []

    for bubble in bubbles:
        bx0, by0, bx1, by1 = bubble.block.bbox
        bw, bh = _estimate_bubble_size(bubble)
        bw = min(bw, max(120, sx1 - sx0 - 2 * margin))
        bh = min(bh, max(40, sy1 - sy0 - 2 * margin))

        candidates: list[tuple[str, int, int]] = []
        # 1. Right side
        if bx1 + gap + bw <= sx1 - margin:
            candidates.append(("right", bx1 + gap, max(sy0 + margin, min(by0, sy1 - bh - margin))))
        # 2. Left side
        if bx0 - gap - bw >= sx0 + margin:
            candidates.append(("left", bx0 - gap - bw, max(sy0 + margin, min(by0, sy1 - bh - margin))))
        # 3. Below source
        if by1 + gap + bh <= sy1 - margin:
            candidates.append(("below", max(sx0 + margin, min(bx0, sx1 - bw - margin)), by1 + gap))
        # 4. Above source
        if by0 - gap - bh >= sy0 + margin:
            candidates.append(("above", max(sx0 + margin, min(bx0, sx1 - bw - margin)), by0 - gap - bh))
        # Fallback clamped beside right or bottom edge
        if not candidates:
            fx = max(sx0 + margin, min(bx1 + gap, sx1 - bw - margin))
            fy = max(sy0 + margin, min(by0, sy1 - bh - margin))
            candidates.append(("right", fx, fy))

        chosen_side, cx, cy = candidates[0]
        rect = (cx, cy, cx + bw, cy + bh)
        # Prefer first candidate that collides with neither placed bubbles nor other source boxes
        for side, tx, ty in candidates:
            cand_rect = (tx, ty, tx + bw, ty + bh)
            if not any(_rects_overlap(cand_rect, p) for p in placed_rects) and not any(
                _rects_overlap(cand_rect, s, pad=2) for s in source_rects
            ):
                chosen_side, cx, cy = side, tx, ty
                rect = cand_rect
                break
        else:
            # Vertical nudge to avoid overlapping previously placed bubbles
            for _ in range(12):
                if not any(_rects_overlap(rect, p) for p in placed_rects):
                    break
                ny = rect[1] + bh + 6
                if ny + bh > sy1 - margin:
                    break
                rect = (rect[0], ny, rect[0] + bw, ny + bh)

        rx0, ry0, rx1, ry1 = rect
        if chosen_side == "right":
            conn = (bx1, (by0 + by1) // 2, rx0, min(ry1 - 8, max(ry0 + 8, (by0 + by1) // 2)))
        elif chosen_side == "left":
            conn = (bx0, (by0 + by1) // 2, rx1, min(ry1 - 8, max(ry0 + 8, (by0 + by1) // 2)))
        elif chosen_side == "below":
            conn = ((bx0 + bx1) // 2, by1, min(rx1 - 12, max(rx0 + 12, (bx0 + bx1) // 2)), ry0)
        else:
            conn = ((bx0 + bx1) // 2, by0, min(rx1 - 12, max(rx0 + 12, (bx0 + bx1) // 2)), ry1)

        placed_rects.append(rect)
        placements.append(BubblePlacement(bubble=bubble, rect=rect, anchor_side=chosen_side, connector=conn))

    return placements


class SpatialBubbleOverlay:
    """Single transparent click-through topmost canvas rendering all side-by-side bubbles."""

    def __init__(self, master: tk.Misc, *, theme: str = "dark") -> None:
        self.master = master
        self.palette: GuidePalette = resolve_guide_palette(theme)
        self._destroyed = False
        self._visible = False
        self._auto_hide_job: str | None = None
        self._placements: list[BubblePlacement] = []
        self._last_bubbles: list[TranslatedBubble] = []
        self._screen_rect: tuple[int, int, int, int] = get_work_area()

        self._chroma = "#010203"
        self.window = tk.Toplevel(master)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        try:
            self.window.wm_attributes("-transparentcolor", self._chroma)
        except tk.TclError:
            self.window.attributes("-alpha", 0.85)

        self._canvas = tk.Canvas(self.window, bg=self._chroma, highlightthickness=0, bd=0)
        self._canvas.pack(fill="both", expand=True)

    @property
    def visible(self) -> bool:
        return self._visible

    @property
    def bubble_count(self) -> int:
        return len(self._placements)

    def _cancel_auto_hide(self) -> None:
        if self._auto_hide_job is not None:
            try:
                self.master.after_cancel(self._auto_hide_job)
            except tk.TclError:
                pass
            self._auto_hide_job = None

    def set_theme(self, theme: str) -> None:
        if self._destroyed:
            return
        self.palette = resolve_guide_palette(theme)
        if self._visible and self._last_bubbles:
            self._redraw()

    def show_bubbles(
        self,
        bubbles: Sequence[TranslatedBubble],
        *,
        screen_rect: tuple[int, int, int, int] | None = None,
        auto_hide_s: int = 0,
    ) -> None:
        if self._destroyed:
            return
        self._cancel_auto_hide()
        self._last_bubbles = list(bubbles)
        if not self._last_bubbles:
            self.clear()
            return
        if screen_rect is not None:
            self._screen_rect = screen_rect
        else:
            self._screen_rect = (0, 0, self.window.winfo_screenwidth(), self.window.winfo_screenheight())
        sx0, sy0, sx1, sy1 = self._screen_rect
        self.window.geometry(f"{max(1, sx1 - sx0)}x{max(1, sy1 - sy0)}+{sx0}+{sy0}")
        self._placements = compute_bubble_layout(self._last_bubbles, self._screen_rect)
        self._redraw()
        self.window.deiconify()
        self.window.lift()
        # Omit WS_EX_TRANSPARENT so Win11/Intel DWM doesn't defer or flicker the bubble surface;
        # the -transparentcolor chroma background already passes clicks through transparent areas.
        apply_overlay_window_styles(self.window, click_through=True, no_activate=True, tool_window=True)
        self._visible = True
        if auto_hide_s and auto_hide_s > 0:
            try:
                self._auto_hide_job = self.master.after(int(auto_hide_s * 1000), self.clear)
            except tk.TclError:
                self._auto_hide_job = None

    def _redraw(self) -> None:
        c = self._canvas
        c.delete("all")
        p = self.palette
        sx0, sy0, _sx1, _sy1 = self._screen_rect

        for pl in self._placements:
            b = pl.bubble
            bx0, by0, bx1, by1 = b.block.bbox
            rx0, ry0, rx1, ry1 = pl.rect
            csx, csy, ctx, cty = pl.connector
            # Translate screen coords to canvas-local coords
            bx0 -= sx0; by0 -= sy0; bx1 -= sx0; by1 -= sy0
            rx0 -= sx0; ry0 -= sy0; rx1 -= sx0; ry1 -= sy0
            csx -= sx0; csy -= sy0; ctx -= sx0; cty -= sy0

            # Subtle dashed highlight around original foreign text box
            c.create_rectangle(bx0 - 1, by0 - 1, bx1 + 1, by1 + 1, outline=p.accent, width=1, dash=(3, 2))
            # Thin connector pointer line
            c.create_line(csx, csy, ctx, cty, fill=p.accent, width=1)
            # Translation card background
            c.create_rectangle(rx0, ry0, rx1, ry1, fill=p.surface, outline=p.accent, width=1)

            flag = LANG_FLAGS.get(b.result.source_lang, "🌐")
            if b.result.provider == "rag-instant":
                provider_tag = "⚡RAG"
            elif b.result.provider == "gemini":
                provider_tag = "AI"
            elif b.result.provider == "cache":
                provider_tag = "⚡"
            else:
                provider_tag = ""
            head = f"{flag} {b.result.translated_text}"
            if provider_tag:
                head = f"{flag} [{provider_tag}] {b.result.translated_text}"
            text_w = max(90, (rx1 - rx0) - 16)
            t_id = c.create_text(
                rx0 + 8,
                ry0 + 7,
                text=head,
                fill=p.fg,
                font=(p.font_family, 10, "bold"),
                anchor="nw",
                width=text_w,
            )
            tb = c.bbox(t_id)
            next_y = (tb[3] + 3) if tb else (ry0 + 28)

            notes: list[str] = []
            if b.result.ai_note:
                notes.append(f"💡 {b.result.ai_note}")
            elif b.result.slang_notes:
                sn = b.result.slang_notes[0]
                notes.append(f"💡 {sn.term}={sn.meaning_vi if b.result.target_lang == 'vi' else sn.meaning_en}")
            if b.result.matched_terms:
                tm = b.result.matched_terms[0]
                tlabel = tm.names.get(b.result.target_lang) or tm.names.get("vi") or ""
                if tlabel:
                    notes.append(f"✨ {tlabel}")
            if notes:
                note_txt = "  ".join(notes)[:64]
                n_id = c.create_text(
                    rx0 + 8,
                    next_y,
                    text=note_txt,
                    fill=p.accent,
                    font=(p.font_family, 9),
                    anchor="nw",
                    width=text_w,
                )
                nb = c.bbox(n_id)
                if nb and nb[3] + 6 > ry1:
                    c.delete(n_id)
                    c.create_rectangle(rx0, ry0, rx1, nb[3] + 6, fill=p.surface, outline=p.accent, width=1)
                    c.create_text(
                        rx0 + 8, ry0 + 7, text=head, fill=p.fg,
                        font=(p.font_family, 10, "bold"), anchor="nw", width=text_w,
                    )
                    c.create_text(
                        rx0 + 8, next_y, text=note_txt, fill=p.accent,
                        font=(p.font_family, 9), anchor="nw", width=text_w,
                    )
            elif tb and tb[3] + 6 > ry1:
                c.create_rectangle(rx0, ry0, rx1, tb[3] + 6, fill=p.surface, outline=p.accent, width=1)
                c.create_text(
                    rx0 + 8, ry0 + 7, text=head, fill=p.fg,
                    font=(p.font_family, 10, "bold"), anchor="nw", width=text_w,
                )

    def raise_topmost(self) -> None:
        if self._visible and not self._destroyed:
            raise_window_topmost(self.window)

    def clear(self) -> None:
        self._cancel_auto_hide()
        self._placements.clear()
        self._last_bubbles.clear()
        if self._destroyed:
            return
        try:
            self._canvas.delete("all")
            self.window.withdraw()
        except tk.TclError:
            pass
        self._visible = False

    def destroy(self) -> None:
        if self._destroyed:
            return
        self._destroyed = True
        self._cancel_auto_hide()
        try:
            self.window.destroy()
        except tk.TclError:
            pass
