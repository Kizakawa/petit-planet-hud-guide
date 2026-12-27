# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Single-shot PP-OCRv5 screen text scanner returning bounding-boxed foreign text blocks.

Safety & hardware guarantees:
- 100% read-only; zero polling loops; runs only on explicit user hotkey/button.
- Keeps at most 1 ONNX recognizer loaded in RAM at any time (Eco-friendly for i5-7200U).
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Callable, Sequence

from .models import DetectedTextBlock
from .scanner import capture_screen_region
from .translator_engine import detect_text_language, should_skip_for_target

if TYPE_CHECKING:
    from PIL import Image


OCR_PRESET_TO_LANG: dict[str, str] = {
    "cjk": "zh-CN",  # PP-OCRv5 ch model reads zh-CN, zh-TW, ja, and Latin/EN cleanly
    "ko": "ko",
    "th": "th",
    "latin": "en",
}

OCR_PRESET_LABELS: tuple[tuple[str, str], ...] = (
    ("cjk", "🇨🇳🇯🇵 Trung/Nhật/EN"),
    ("ko", "🇰🇷 Hàn"),
    ("th", "🇹🇭 Thái"),
    ("latin", "🇬🇧🇮🇩 Anh/Indo"),
)


def _polygon_to_bbox(poly: object) -> tuple[int, int, int, int] | None:
    try:
        pts = list(poly)  # type: ignore[arg-type]
        if not pts:
            return None
        xs = [float(p[0]) for p in pts]
        ys = [float(p[1]) for p in pts]
        return int(round(min(xs))), int(round(min(ys))), int(round(max(xs))), int(round(max(ys)))
    except Exception:
        return None


def cluster_ocr_boxes(
    raw_items: Sequence[tuple[str, float, tuple[int, int, int, int]]],
    *,
    min_confidence: float = 0.50,
    max_line_gap_factor: float = 1.45,
) -> list[DetectedTextBlock]:
    """Merge vertically adjacent OCR lines in the same column into coherent speech bubbles."""
    filtered = [
        (txt.strip(), float(score), bbox)
        for txt, score, bbox in raw_items
        if txt and txt.strip() and float(score) >= min_confidence and bbox[2] > bbox[0] and bbox[3] > bbox[1]
    ]
    if not filtered:
        return []

    # Sort top-to-bottom, then left-to-right
    filtered.sort(key=lambda item: (item[2][1], item[2][0]))

    groups: list[dict[str, object]] = []
    for txt, score, (x0, y0, x1, y1) in filtered:
        line_h = max(8, y1 - y0)
        lang = detect_text_language(txt)
        placed = False
        for grp in groups:
            gx0, gy0, gx1, gy1 = grp["bbox"]  # type: ignore[misc]
            last_h = int(grp["last_h"])  # type: ignore[arg-type]
            grp_lang = str(grp["lang"])
            v_gap = y0 - gy1
            avg_h = (line_h + last_h) / 2.0
            # Horizontal alignment: either left edges close or significant overlap
            x_overlap = min(x1, gx1) - max(x0, gx0)
            left_diff = abs(x0 - gx0)
            same_col = left_diff <= max(40, int(avg_h * 2.2)) or x_overlap >= min(x1 - x0, gx1 - gx0) * 0.45
            similar_size = 0.55 <= (line_h / max(1, last_h)) <= 1.8
            compatible_lang = (grp_lang == lang) or ("unknown" in (grp_lang, lang)) or (
                {grp_lang, lang}.issubset({"zh-CN", "zh-TW", "ja"})
            )
            if (-avg_h * 0.25 <= v_gap <= avg_h * max_line_gap_factor) and same_col and similar_size and compatible_lang:
                sep = " " if lang in ("en", "id", "vi", "ko") else ""
                grp["texts"].append(txt)  # type: ignore[attr-defined]
                grp["scores"].append(score)  # type: ignore[attr-defined]
                grp["bbox"] = (min(gx0, x0), min(gy0, y0), max(gx1, x1), max(gy1, y1))
                grp["last_h"] = line_h
                grp["sep"] = sep
                if grp_lang == "unknown" and lang != "unknown":
                    grp["lang"] = lang
                placed = True
                break
        if not placed:
            groups.append({
                "texts": [txt],
                "scores": [score],
                "bbox": (x0, y0, x1, y1),
                "last_h": line_h,
                "lang": lang,
                "sep": " " if lang in ("en", "id", "vi", "ko") else "",
            })

    blocks: list[DetectedTextBlock] = []
    for grp in groups:
        sep = str(grp["sep"])
        joined = sep.join(grp["texts"]).strip()  # type: ignore[arg-type]
        if not joined:
            continue
        scores_list: list[float] = grp["scores"]  # type: ignore[assignment]
        avg_conf = sum(scores_list) / max(1, len(scores_list))
        blocks.append(
            DetectedTextBlock(
                text=joined,
                bbox=grp["bbox"],  # type: ignore[arg-type]
                confidence=round(avg_conf, 3),
                detected_lang=detect_text_language(joined),
            )
        )
    return blocks


class ScreenTextScanner:
    """Lazy single-recognizer PP-OCRv5 screen text extractor for side-by-side translation."""

    def __init__(
        self,
        *,
        ocr_boxes_fn: Callable[[Image.Image, str], list[tuple[str, float, tuple[int, int, int, int]]]] | None = None,
    ) -> None:
        self._ocr_boxes_fn = ocr_boxes_fn
        self._active_preset: str | None = None
        self._provider = None
        self._lock = threading.Lock()

    def _ensure_provider(self, preset: str):
        preset_key = preset if preset in OCR_PRESET_TO_LANG else "cjk"
        with self._lock:
            if self._provider is not None and self._active_preset == preset_key:
                return self._provider
            # Swap out old provider so only 1 ONNX recognizer lives in RAM at once
            self._provider = None
            self._active_preset = None
            from ..ocr import OnnxOcrProvider, _resolve_model_dir

            lang = OCR_PRESET_TO_LANG[preset_key]
            self._provider = OnnxOcrProvider(language=lang, model_dir=_resolve_model_dir())
            self._active_preset = preset_key
            return self._provider

    def prewarm(self, ocr_preset: str = "cjk") -> bool:
        """Lazily load the single active PP-OCRv5 recognizer in a background thread."""
        if self._ocr_boxes_fn is not None:
            return True
        try:
            self._ensure_provider(ocr_preset)
            return True
        except Exception:
            return False

    def _read_boxes(self, image: Image.Image, preset: str) -> list[tuple[str, float, tuple[int, int, int, int]]]:
        if self._ocr_boxes_fn is not None:
            return list(self._ocr_boxes_fn(image, preset))
        import numpy as np

        provider = self._ensure_provider(preset)
        arr = np.asarray(image.convert("RGB"), dtype=np.uint8)
        result = provider._engine(arr)
        txts = getattr(result, "txts", None) or ()
        scores = getattr(result, "scores", None) or ()
        boxes = getattr(result, "boxes", None)
        out: list[tuple[str, float, tuple[int, int, int, int]]] = []
        if boxes is None:
            return out
        for idx, (raw_t, raw_s) in enumerate(zip(txts, scores)):
            if idx >= len(boxes):
                break
            bbox = _polygon_to_bbox(boxes[idx])
            if bbox is None:
                continue
            out.append((str(raw_t or "").strip(), float(raw_s), bbox))
        return out

    def scan_image(
        self,
        image: Image.Image,
        *,
        target_lang: str = "vi",
        ocr_preset: str = "cjk",
        origin_offset: tuple[int, int] = (0, 0),
        exclude_rect: tuple[int, int, int, int] | None = None,
        max_blocks: int = 12,
    ) -> list[DetectedTextBlock]:
        raw_items = self._read_boxes(image, ocr_preset)
        clustered = cluster_ocr_boxes(raw_items)
        ox, oy = origin_offset
        out: list[DetectedTextBlock] = []
        for blk in clustered:
            if should_skip_for_target(blk.text, target_lang):
                continue
            x0, y0, x1, y1 = blk.bbox
            sx0, sy0, sx1, sy1 = x0 + ox, y0 + oy, x1 + ox, y1 + oy
            if exclude_rect is not None:
                ex0, ey0, ex1, ey1 = exclude_rect
                cx = (sx0 + sx1) / 2.0
                cy = (sy0 + sy1) / 2.0
                if ex0 <= cx <= ex1 and ey0 <= cy <= ey1:
                    continue
            out.append(
                DetectedTextBlock(
                    text=blk.text,
                    bbox=(sx0, sy0, sx1, sy1),
                    confidence=blk.confidence,
                    detected_lang=blk.detected_lang,
                )
            )
            if len(out) >= max_blocks:
                break
        return out

    def scan_screen(
        self,
        *,
        target_lang: str = "vi",
        ocr_preset: str = "cjk",
        bbox: tuple[int, int, int, int] | None = None,
        exclude_rect: tuple[int, int, int, int] | None = None,
        max_blocks: int = 12,
    ) -> list[DetectedTextBlock]:
        img = capture_screen_region(bbox=bbox, prefer_game_wgc=False)
        offset = (int(bbox[0]), int(bbox[1])) if bbox is not None else (0, 0)
        return self.scan_image(
            img,
            target_lang=target_lang,
            ocr_preset=ocr_preset,
            origin_offset=offset,
            exclude_rect=exclude_rect,
            max_blocks=max_blocks,
        )

    def release(self) -> None:
        self._provider = None
        self._active_preset = None
