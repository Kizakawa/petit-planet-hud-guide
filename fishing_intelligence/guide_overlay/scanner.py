# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""100% read-only on-demand screen scanners (single-shot OCR + flower grid color matcher).

Safety guarantees:
- Zero background polling loops; scans only run on explicit user command.
- Zero game input injection, zero memory access, zero file modification.
"""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Callable, Sequence

from .crop_tree_engine import CropTreeGuideEngine
from .flower_engine import FlowerBreedingEngine
from .models import GridScanCell, GridScanResult, OcrMatchResult
from .recipe_engine import RecipeLookupEngine
from .repository import GuideRepository, normalize_search_text

if TYPE_CHECKING:
    from PIL import Image


def capture_screen_region(
    bbox: tuple[int, int, int, int] | None = None,
    *,
    prefer_game_wgc: bool = True,
) -> Image.Image:
    """Capture a single read-only screenshot via WGC (when full game) or PIL ImageGrab."""
    import numpy as np
    from PIL import Image, ImageGrab

    if bbox is None and prefer_game_wgc:
        try:
            from ..live import WindowsWindowCaptureProvider

            provider = WindowsWindowCaptureProvider(title_contains="PetitPlanet")
            frame = provider.capture()
            if frame is not None and frame.pixels is not None and frame.width > 0 and frame.height > 0:
                arr = np.frombuffer(frame.pixels, dtype=np.uint8).reshape((frame.height, frame.width, 4))
                # WGC frames are BGRA.
                rgb = arr[:, :, [2, 1, 0]]
                return Image.fromarray(rgb, mode="RGB")
        except Exception:
            pass
    if bbox is not None:
        left, top, right, bottom = (int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3]))
        return ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True).convert("RGB")
    return ImageGrab.grab(all_screens=True).convert("RGB")


class TooltipOcrScanner:
    """Single-shot RapidOCR scanner matching recipes, flowers, crops, and trees."""

    def __init__(
        self,
        repo: GuideRepository,
        recipe_engine: RecipeLookupEngine,
        flower_engine: FlowerBreedingEngine,
        crop_engine: CropTreeGuideEngine,
        *,
        ocr_lines_fn: Callable[[Image.Image], list[str]] | None = None,
    ) -> None:
        self.repo = repo
        self.recipe_engine = recipe_engine
        self.flower_engine = flower_engine
        self.crop_engine = crop_engine
        self._ocr_lines_fn = ocr_lines_fn
        self._provider = None

    def _read_lines(self, image: Image.Image) -> list[str]:
        if self._ocr_lines_fn is not None:
            return list(self._ocr_lines_fn(image))
        if self._provider is None:
            from ..ocr import OnnxOcrProvider, _resolve_model_dir

            self._provider = OnnxOcrProvider(language="vi-VN", model_dir=_resolve_model_dir())
        raw = self._provider._read_lines(image)
        return [text.strip() for text, score in raw if text and text.strip() and float(score) >= 0.45]

    def match_lines(self, lines: Sequence[str], *, min_confidence: float = 0.68) -> OcrMatchResult | None:
        best = self.recipe_engine.match_ocr_lines(lines, min_confidence=min_confidence)

        def _try_match(domain: str, item_id: object, name_vi: str, name_en: str, raw: str, norm: str) -> None:
            nonlocal best
            for target in (normalize_search_text(name_vi), normalize_search_text(name_en)):
                if not target:
                    continue
                if norm == target:
                    score = 1.0
                elif len(target) >= 5 and target in norm:
                    score = 0.93
                elif len(norm) >= 5 and norm in target:
                    score = 0.78 * (len(norm) / len(target)) + 0.14
                else:
                    score = SequenceMatcher(None, norm, target).ratio()
                if score >= min_confidence and (best is None or score > best.confidence):
                    best = OcrMatchResult(
                        domain=domain,
                        item_id=item_id,
                        name_vi=name_vi,
                        name_en=name_en,
                        confidence=round(score, 3),
                        raw_text=raw.strip(),
                    )

        for raw in lines:
            norm = normalize_search_text(raw)
            if len(norm) < 3:
                continue
            for fl in self.repo.flowers_by_id.values():
                _try_match("flower", fl.entity_id, fl.name_vi, fl.name_en, raw, norm)
            for fam in self.repo.crop_families:
                _try_match("crop", fam.family_key, fam.name_vi, fam.name_en, raw, norm)
            for cr in self.repo.creatures:
                _try_match("creature", cr.entity_id, cr.name_vi, cr.name_en, raw, norm)
        return best

    def scan_image(self, image: Image.Image) -> OcrMatchResult | None:
        lines = self._read_lines(image)
        if not lines:
            return None
        return self.match_lines(lines)

    def scan_screen(self, bbox: tuple[int, int, int, int] | None = None) -> OcrMatchResult | None:
        img = capture_screen_region(bbox=bbox, prefer_game_wgc=(bbox is None))
        return self.scan_image(img)


class FlowerGridVisionScanner:
    """CIE-Lab / HSV illumination-compensated flower plot grid classifier."""

    def __init__(self, repo: GuideRepository) -> None:
        self.repo = repo

    def classify_grid_image(
        self,
        image: Image.Image,
        species_key: str,
        rows: int = 3,
        cols: int = 3,
        *,
        empty_petal_ratio: float = 0.06,
        uncertain_threshold: float = 0.70,
    ) -> GridScanResult:
        """Classify every cell of an aligned top-down garden screenshot."""
        import cv2
        import numpy as np

        rgb = np.asarray(image.convert("RGB"), dtype=np.uint8)
        h, w, _ = rgb.shape
        if h < 18 or w < 18 or rows <= 0 or cols <= 0:
            empty_row = tuple(
                GridScanCell(r, c, None, None, 0.0, True, 0.0, None) for c in range(cols)
            )
            return GridScanResult(
                species_key=species_key,
                rows=rows,
                cols=cols,
                cells=tuple(empty_row for _ in range(rows)),
                warnings=("Ảnh chụp quá nhỏ để phân tích lưới hoa.",),
                background_rgb=(90, 75, 60),
            )

        candidates = list(self.repo.flowers_by_species.get(species_key, ()))
        signatures: list[tuple[int, str, np.ndarray, np.ndarray]] = []
        allow_green_species = False
        for fl in candidates:
            lab_sig, hsv_sig = self.repo.get_flower_color_signature(fl.entity_id)
            if lab_sig is not None and hsv_sig is not None:
                signatures.append(
                    (
                        fl.entity_id,
                        fl.name_vi,
                        np.asarray(lab_sig, dtype=np.float32),
                        np.asarray(hsv_sig, dtype=np.float32),
                    )
                )
                norm = normalize_search_text(fl.name_vi)
                if any(tok in norm for tok in ("luc", "xanh la", "he xanh")):
                    allow_green_species = True

        # Estimate soil/grass baseline from the outer 6% frame rim (resilient to day/dusk/night).
        rim_y = max(2, int(h * 0.06))
        rim_x = max(2, int(w * 0.06))
        rim_pixels = np.concatenate(
            [
                rgb[:rim_y, :, :].reshape(-1, 3),
                rgb[-rim_y:, :, :].reshape(-1, 3),
                rgb[:, :rim_x, :].reshape(-1, 3),
                rgb[:, -rim_x:, :].reshape(-1, 3),
            ],
            axis=0,
        )
        bg_rgb = np.median(rim_pixels, axis=0).astype(np.float32)
        bg_lab = cv2.cvtColor(bg_rgb.reshape(1, 1, 3).astype(np.uint8), cv2.COLOR_RGB2LAB).reshape(3).astype(np.float32)
        bg_l = max(18.0, float(bg_lab[0]))

        # Check illumination shift: if background looks very dark (dusk/night), gently lift L channel.
        l_scale = float(np.clip(115.0 / bg_l, 0.72, 2.10)) if bg_l < 95.0 else 1.0

        cell_h = h / rows
        cell_w = w / cols
        result_rows: list[tuple[GridScanCell, ...]] = []
        uncertain_count = 0
        warnings: list[str] = []

        for r in range(rows):
            row_cells: list[GridScanCell] = []
            for c in range(cols):
                y0 = int(round((r + 0.18) * cell_h))
                y1 = int(round((r + 0.82) * cell_h))
                x0 = int(round((c + 0.18) * cell_w))
                x1 = int(round((c + 0.82) * cell_w))
                patch = rgb[max(0, y0) : min(h, y1), max(0, x0) : min(w, x1)]
                if patch.size == 0:
                    row_cells.append(GridScanCell(r, c, None, None, 0.0, True, 0.0, None))
                    continue

                patch_lab = cv2.cvtColor(patch, cv2.COLOR_RGB2LAB).astype(np.float32)
                patch_hsv = cv2.cvtColor(patch, cv2.COLOR_RGB2HSV)

                # Separate foreground flower petals from soil/grass background.
                delta_bg = np.linalg.norm(patch_lab - bg_lab, axis=2)
                is_fg = delta_bg >= 22.0
                if not allow_green_species:
                    is_grass = (
                        (patch_hsv[:, :, 0] >= 36)
                        & (patch_hsv[:, :, 0] <= 84)
                        & (patch_hsv[:, :, 1] >= 55)
                        & (patch_hsv[:, :, 2] < 195)
                    )
                    is_fg = is_fg & (~is_grass)
                petal_ratio = float(is_fg.mean())

                if petal_ratio < empty_petal_ratio or not signatures:
                    conf = round(max(0.55, min(0.98, 1.0 - (petal_ratio / max(0.01, empty_petal_ratio)) * 0.35)), 3)
                    row_cells.append(
                        GridScanCell(
                            row=r,
                            col=c,
                            flower_id=None,
                            flower_name_vi=None,
                            confidence=conf,
                            uncertain=(conf < uncertain_threshold),
                            petal_ratio=round(petal_ratio, 3),
                            sampled_rgb=None,
                        )
                    )
                    continue

                fg_rgb = patch[is_fg]
                fg_lab = patch_lab[is_fg].copy()
                fg_hsv = patch_hsv[is_fg]
                # Compensate mild ambient luminance shifts.
                fg_lab[:, 0] = np.clip(fg_lab[:, 0] * l_scale, 0.0, 255.0)

                # Favor saturated pixels unless the dominant flower is near-white/pastel/black.
                sat_fg = fg_hsv[:, 1] >= 50
                if int(sat_fg.sum()) >= max(8, int(len(fg_hsv) * 0.30)):
                    med_lab = np.median(fg_lab[sat_fg], axis=0)
                    med_rgb = np.median(fg_rgb[sat_fg], axis=0)
                else:
                    med_lab = np.median(fg_lab, axis=0)
                    med_rgb = np.median(fg_rgb, axis=0)

                # Rank candidate colors using weighted CIE-Lab distance (emphasize chroma a/b over brightness L).
                dists: list[tuple[float, int, str]] = []
                for fid, fname, sig_lab, _sig_hsv in signatures:
                    dl = (float(med_lab[0]) - float(sig_lab[0])) * 0.55
                    da = (float(med_lab[1]) - float(sig_lab[1])) * 1.20
                    db = (float(med_lab[2]) - float(sig_lab[2])) * 1.20
                    d = float((dl * dl + da * da + db * db) ** 0.5)
                    dists.append((d, fid, fname))
                dists.sort(key=lambda item: item[0])

                best_d, best_id, best_name = dists[0]
                second_d = dists[1][0] if len(dists) > 1 else best_d + 40.0
                margin = max(0.0, second_d - best_d)
                # Convert absolute fit + separation margin to confidence [0..1].
                fit_score = max(0.0, 1.0 - best_d / 95.0)
                sep_score = min(1.0, margin / 22.0)
                conf = round(max(0.20, min(0.99, 0.62 * fit_score + 0.38 * sep_score)), 3)
                uncertain = conf < uncertain_threshold
                if uncertain:
                    uncertain_count += 1

                row_cells.append(
                    GridScanCell(
                        row=r,
                        col=c,
                        flower_id=best_id,
                        flower_name_vi=best_name,
                        confidence=conf,
                        uncertain=uncertain,
                        petal_ratio=round(petal_ratio, 3),
                        sampled_rgb=(int(med_rgb[0]), int(med_rgb[1]), int(med_rgb[2])),
                    )
                )
            result_rows.append(tuple(row_cells))

        if bg_l < 80.0:
            warnings.append("ℹ Ánh sáng nền hơi tối (hoàng hôn/đêm) — đã tự bù sáng CIE-Lab; nên kiểm tra các ô viền vàng.")
        if uncertain_count > 0:
            warnings.append(f"⚠ Có {uncertain_count} ô độ tin cậy thấp (viền vàng) — bấm vào ô đó để chỉnh màu nếu cần.")

        return GridScanResult(
            species_key=species_key,
            rows=rows,
            cols=cols,
            cells=tuple(result_rows),
            warnings=tuple(warnings),
            background_rgb=(int(bg_rgb[0]), int(bg_rgb[1]), int(bg_rgb[2])),
        )

    def scan_grid_bbox(
        self,
        bbox: tuple[int, int, int, int],
        species_key: str,
        rows: int = 3,
        cols: int = 3,
    ) -> GridScanResult:
        img = capture_screen_region(bbox=bbox, prefer_game_wgc=False)
        return self.classify_grid_image(img, species_key, rows=rows, cols=cols)
